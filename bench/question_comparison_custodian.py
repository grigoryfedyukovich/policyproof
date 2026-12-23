"""Select the archived pilot cohort and export only blinded text to source readers."""

from __future__ import annotations

import argparse
import re
import secrets
import subprocess
import sys
import tempfile
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from bench.answer_specific_experiment_io import blind_public_cases
from bench.fresh_grounded_campaign import _canonical, _decode, _no_symlinks, _path, _sha
from bench.initial_comparison import _write
from bench.question_comparison import (
    RUN_ID_PATTERN,
    SCHEMA,
    SELECTION,
    SOLVER_BUDGET,
    SOURCE_FIELDS,
    pinned_json,
    raw_file,
    source_packet,
    verify_source_packets,
)

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_COUNTS = {"astra": 36, "sol": 33, "luna": 24}
TIERS = ("author_and_polarity", "polarity", "author")
MATCHES = {(True, True): 0, (False, True): 1, (True, False): 2}
type Position = tuple[str, str]


def _order(position: Position) -> str:
    case, author = position
    return _sha(f"{SELECTION}|{case}|{author}".encode())


def select_positions(
    votes: dict[Position, str], disagreements: set[Position]
) -> tuple[list[Position], dict[Position, list[tuple[Position, str]]]]:
    if not disagreements <= votes.keys():
        raise ValueError("A disagreement does not have a frozen binary vote")
    excluded = {case for case, _ in disagreements}
    primary, matches = [], {}
    used = set(excluded)
    for case in sorted(excluded):
        position = min((row for row in disagreements if row[0] == case), key=_order)
        primary.append(position)
        matches[position] = []
        for _ in range(2):
            eligible = []
            for candidate, vote in votes.items():
                if candidate[0] in used:
                    continue
                same_author = candidate[1] == position[1]
                same_vote = vote == votes[position]
                tier = MATCHES.get((same_author, same_vote))
                if tier is not None:
                    eligible.append((tier, _order(candidate), candidate))
            if not eligible:
                raise ValueError("Cannot select two disjoint matched controls per primary")
            tier, _, winner = min(eligible)
            matches[position].append((winner, TIERS[tier]))
            used.add(winner[0])
    return primary, matches


def _public_case(root: Path, case: str, entry: dict) -> dict[str, str]:
    author = min(entry["author_inputs"])
    link = entry["author_inputs"][author]
    data = pinned_json(_path(root, link["path"]), link["sha256"])
    public = data["payload"]
    if (
        set(public) != set(SOURCE_FIELDS)
        or any(not isinstance(value, str) for value in public.values())
        or {field: _sha(public[field].encode("utf-8")) for field in SOURCE_FIELDS}
        != entry["text_sha256"]
    ):
        raise ValueError("An archived public payload differs from the M0 manifest")
    return {"id": case, **public}


def _archived_votes(
    root: Path, manifest: dict, scores: dict, manifest_sha: str
) -> dict[Position, str]:
    if (
        manifest["schema"] != "question-comparison-m0-inputs-v1"
        or scores["schema"] != "question-comparison-m0-custodian-score-v1"
        or scores["input_manifest_sha256"] != manifest_sha
        or len(manifest["public_cases"]) != 106
        or not manifest["proofs"].keys() <= manifest["public_cases"].keys()
    ):
        raise ValueError(
            "The private score receipt and public M0 inputs must belong to the same run"
        )
    votes = {}
    for case, proofs in manifest["proofs"].items():
        for author, proof in proofs.items():
            if proof["vote"] not in ("yes", "no"):
                raise ValueError("Expected only binary archived proofs")
            reply = _path(root, f"{proof['slot']}/response.json")
            if _sha(raw_file(reply)) != proof["response_sha256"]:
                raise ValueError("An archived formula reply differs from its pinned M0 bytes")
            votes[case, author] = proof["vote"]
    if Counter(author for _, author in votes) != EXPECTED_COUNTS:
        raise ValueError("Expected 36 Astra, 33 Sol and 24 Luna votes")
    return votes


def prepare(
    root: Path,
    manifest_path: Path,
    input_sha: str,
    score_path: Path,
    score_sha: str,
    run_dir: Path,
    *,
    run_id: str,
    private_seed: str,
) -> str:
    if not re.fullmatch(RUN_ID_PATTERN, run_id):
        raise ValueError("Expected a lowercase study run identifier")
    run_dir = run_dir.absolute()
    _no_symlinks(run_dir)
    if run_dir.exists():
        raise FileExistsError("Use a new run directory")
    manifest = pinned_json(manifest_path, input_sha)
    scores = pinned_json(score_path, score_sha)
    votes = _archived_votes(root, manifest, scores, input_sha)
    disagreements = {tuple(row) for row in scores["disagreements"]}
    if (
        len(scores["disagreements"]) != 8
        or len(disagreements) != 8
        or len({case for case, _ in disagreements}) != 5
        or scores["totals"]["baseline"] != {"correct": 85, "wrong": 8}
    ):
        raise ValueError(
            "The custodian receipt must identify eight disagreements on five questions"
        )
    primary, matches = select_positions(votes, disagreements)
    selected_cases = {position[0] for position in primary}
    selected_cases.update(position[0] for controls in matches.values() for position, _ in controls)
    public, aliases = blind_public_cases(
        [
            _public_case(root, case, manifest["public_cases"][case])
            for case in sorted(selected_cases)
        ],
        private_seed=private_seed,
    )
    alias_for = {row["original_id"]: row["model_id"] for row in aliases}
    packets = {item["id"]: source_packet(item) for item in public}
    packet_pins = {case_id: _sha(_canonical(packet)) for case_id, packet in packets.items()}
    base_commit = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    driver_pins = {
        path.name: _sha(raw_file(path))
        for path in (Path(__file__), Path(__file__).with_name("question_comparison.py"))
    }
    study = {
        "schema": SCHEMA,
        "run_id": run_id,
        "base_source_commit": base_commit,
        "environment": {"python": sys.version, "z3-solver": version("z3-solver")},
        "input_manifest_sha256": input_sha,
        "driver_sha256": driver_pins,
        "selection_algorithm": SELECTION,
        "solver_budget": SOLVER_BUDGET,
        "source_packets": packet_pins,
    }
    public_sha = _sha(_canonical(study))
    selection = {
        "schema": SCHEMA,
        "run_id": run_id,
        "input_manifest_sha256": input_sha,
        "score_receipt_sha256": score_sha,
        "review_manifest_sha256": public_sha,
        "private_seed": private_seed,
        "case_aliases": aliases,
        "primary_positions": [
            {
                "alias": alias_for[case],
                "case": case,
                "author": author,
                "vote": votes[case, author],
                "controls": [
                    {
                        "alias": alias_for[control],
                        "case": control,
                        "author": matched_author,
                        "vote": votes[control, matched_author],
                        "matching_tier": tier,
                    }
                    for (control, matched_author), tier in matches[case, author]
                ],
            }
            for case, author in primary
        ],
        "appendix_positions": [
            {"alias": alias_for[case], "case": case, "author": author, "vote": votes[case, author]}
            for case, author in sorted(disagreements)
        ],
    }
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=run_dir.parent, prefix=".question-comparison-") as temp:
        stage = Path(temp) / "run"
        review = stage / "review"
        custodian = stage / "custodian"
        custodian.mkdir(parents=True, mode=0o700)
        _write(custodian / "selection.json", selection)
        _write(review / "manifest.json", study)
        for case_id, packet in packets.items():
            _write(review / "source" / f"{case_id}.json", packet)
        verify_source_packets(review, public_sha)
        for path in stage.rglob("*.json"):
            path.chmod(0o400)
        stage.rename(run_dir)
    return public_sha


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--score-receipt", required=True, type=Path)
    parser.add_argument("--score-sha256", required=True)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--seed-record", type=Path, help="A previous private selection.json")
    args = parser.parse_args()
    seed = (
        secrets.token_hex(32)
        if args.seed_record is None
        else _decode(raw_file(args.seed_record))["private_seed"]
    )
    digest = prepare(
        ROOT,
        args.inputs,
        args.inputs_sha256,
        args.score_receipt,
        args.score_sha256,
        args.run_dir,
        run_id=args.run_id,
        private_seed=seed,
    )
    print(f"Frozen 15 blinded source packets. Review manifest SHA-256 {digest}")


if __name__ == "__main__":
    main()
