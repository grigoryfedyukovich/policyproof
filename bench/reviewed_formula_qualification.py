"""Seal covered archived selections before loading the benchmark labels."""

import csv
from collections import Counter
from io import StringIO
from pathlib import Path

from pydantic import TypeAdapter
from pydantic_core import to_jsonable_python

from bench.initial_comparison import _decode, _no_symlinks, _pin, _sha, _write
from bench.reviewed_formula_replay import ArchivedPair, BoundReview, replay_reviewed_pairs

PAIRS = TypeAdapter(dict[str, ArchivedPair])
REVIEWS = TypeAdapter(dict[str, BoundReview])


def _artifact(path):
    _no_symlinks(path)
    raw = path.read_bytes()
    return _decode(raw), _sha(raw)


def freeze_qualification(
    directory: Path,
    *,
    pairs_sha256: str,
    reference_path: Path,
    provenance: dict | None = None,
) -> dict:
    """Seal decisions if every eligible case has an independent, bound review."""
    reference, reference_sha256 = _artifact(reference_path)
    pair_file, pair_hash = _artifact(directory / "pairs.json")
    review_file, review_hash = _artifact(directory / "reviews.json")
    registration, registration_hash = _artifact(directory / "registration.json")
    replay, replay_hash = _artifact(directory / "replay.json")
    if (
        pair_hash != pairs_sha256
        or registration["pairs_sha256"] != pair_hash
        or registration["reviews_sha256"] != review_hash
        or replay["registration_sha256"] != registration_hash
        or pair_file["sources"]["prior_registration"] != reference_sha256
        or replay["benchmark_labels_read"] is not False
        or replay["review_origin"] != review_file["origin"]
    ):
        raise ValueError("Qualification inputs do not match the frozen cohort or registration")

    pairs = PAIRS.validate_python(pair_file["cases"])
    reviews = REVIEWS.validate_python(review_file["cases"])
    if pairs.keys() != replay["cases"].keys() or len(pairs) != registration["cases"]:
        raise ValueError("Replay does not cover the frozen cohort")
    replayed = replay_reviewed_pairs(pairs, reviews, timeout_ms=registration["timeout_ms"])
    if to_jsonable_python(replayed) != replay["cases"]:
        raise ValueError("Recomputed decisions differ from the frozen replay")

    missing = [case for case, row in replayed.items() if row.reason == "missing_review"]
    invalid = [case for case, row in replayed.items() if row.reason == "invalid_review"]
    independent = (
        review_file["origin"] == "provided_reviews"
        and provenance is not None
        and provenance.get("prepared_without_outcomes") is True
        and provenance.get("reviews_sha256") == review_hash
        and isinstance(provenance.get("source"), str)
        and bool(provenance["source"].strip())
    )
    eligibility = {
        "status": "ready" if independent and not (missing or invalid) else "blocked",
        "review_origin": replay["review_origin"],
        "independent_provenance_attested": independent,
        "total_cases": len(pairs),
        "missing_review_cases": missing,
        "missing_review_arms": sum(len(row.missing_review_arms) for row in replayed.values()),
        "invalid_review_cases": invalid,
        "benchmark_labels_read": False,
    }
    if eligibility["status"] == "ready":
        _write(
            directory / "qualification.json",
            {
                "reference_sha256": reference_sha256,
                "pairs_sha256": pair_hash,
                "reviews_sha256": review_hash,
                "registration_sha256": registration_hash,
                "replay_sha256": replay_hash,
                "implementation_sha256": _pin(Path(__file__)),
                "provenance": provenance,
                "gate": reference["gate"],
                "labels_sha256": reference["labels_sha256"],
            },
        )
        eligibility["qualification_sha256"] = _pin(directory / "qualification.json")
    return eligibility


def score_qualification(directory: Path, qualification_sha256: str, labels_path: Path) -> dict:
    """Compare the sealed answers with the registered labels and report the adoption decision."""
    try:
        qualification, seal_hash = _artifact(directory / "qualification.json")
    except FileNotFoundError:
        raise ValueError("Prepare must seal a qualification before scoring") from None
    if (
        seal_hash != qualification_sha256
        or _pin(Path(__file__)) != qualification["implementation_sha256"]
    ):
        raise ValueError("Qualification seal or implementation changed")
    pairs, pairs_hash = _artifact(directory / "pairs.json")
    replay, replay_hash = _artifact(directory / "replay.json")
    if (
        pairs_hash != qualification["pairs_sha256"]
        or replay_hash != qualification["replay_sha256"]
        or _pin(directory / "reviews.json") != qualification["reviews_sha256"]
        or _pin(directory / "registration.json") != qualification["registration_sha256"]
    ):
        raise ValueError("Frozen qualification input changed")

    _no_symlinks(labels_path)
    raw = labels_path.read_bytes()
    if _sha(raw) != qualification["labels_sha256"]:
        raise ValueError("Benchmark labels differ from the registered file")
    rows = list(csv.DictReader(StringIO(raw.decode("utf-8"), newline="")))
    labels = {row["case_id"]: row["benchmark_label"] for row in rows}
    if (
        len(rows) != len(labels)
        or labels.keys() != replay["cases"].keys()
        or not set(labels.values()) <= {"yes", "no"}
    ):
        raise ValueError("Expected one binary benchmark label per frozen case")

    counts = {method: Counter() for method in ("november", "v5", "reviewed")}
    cases = {}
    for case, expected in sorted(labels.items()):
        pair = pairs["cases"][case]
        replayed = replay["cases"][case]
        answers = {method: pair["arms"][method]["answer"] for method in ("november", "v5")}
        answers["reviewed"] = replayed["answer"]
        outcomes = {
            method: "withheld" if answer is None else "correct" if answer == expected else "wrong"
            for method, answer in answers.items()
        }
        for method, outcome in outcomes.items():
            counts[method][outcome] += 1
        cases[case] = {"outcomes": outcomes, "reviewed_reason": replayed["reason"]}
    gate = qualification["gate"]
    reviewed = counts["reviewed"]
    summary = {
        "qualification_sha256": qualification_sha256,
        "gate": gate,
        "adoption_passed": reviewed["correct"] >= gate["correct_at_least"]
        and reviewed["wrong"] <= gate["wrong_at_most"],
        "counts": {
            method: {outcome: tally[outcome] for outcome in ("correct", "wrong", "withheld")}
            for method, tally in counts.items()
        },
        "cases": cases,
    }
    _write(directory / "qualification-score.json", summary)
    return summary
