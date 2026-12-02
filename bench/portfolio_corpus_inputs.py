"""Freeze the legacy portfolio replay into runtime and evaluator-only inputs.

This adapter deliberately reads the saved November captures through
``portfolio_aggregate_replay.replay``.  It never manufactures missing candidate
surfaces: historical outcome-only rows stay explicit in the exported ledger.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from bench.portfolio_aggregate_replay import Files, checked_sources, replay
from bench.portfolio_compact import CandidateReply
from bench.portfolio_polarity_check import request as polarity_request
from bench.portfolio_corpus_checks import packet_for
from bench.portfolio_source_check import request as source_request
from bench.roadmap_full_inputs import canonical, digest, load_corpus
from bench.conditionalqa_contract import track, unconditional_binary_label

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = ROOT.parent / "ConditionalQA" / "v1_0"
DEFAULT_NOV25 = ROOT / "evidence/research-full-corpus-2026-11-25"
DEFAULT_NOV26 = ROOT / "evidence/research-full-portfolio-2026-11-26"
DEFAULT_OUT = ROOT / "evidence/full-corpus-checked-2026-12-02"
LABELS = ("registration-draft.json", "source-manifest.json", "corpus-manifest.jsonl",
          "baseline-results.jsonl", "compact-reference.jsonl", "routing-summary.json",
          "evaluator/evaluator-only-labels.json")


def _dependency_blocked_draft(corpus: Path, nov25: Path, nov26: Path, out: Path,
                              error: Exception) -> dict[str, Any]:
    """Save deterministic enrollment and labels without substituting an old P0 ledger."""
    cases, policies, projected_labels, pins = load_corpus(corpus)
    public_ids = {case_id: row for case_id, row in cases.items()}
    evaluator_rows: list[dict[str, Any]] = []
    corpus_rows: list[dict[str, Any]] = []
    runtime_rows: list[dict[str, Any]] = []
    with (corpus / "dev.json").open(encoding="utf-8") as f:
        dev = json.load(f)
    with (corpus / "test_no_answer.json").open(encoding="utf-8") as f:
        test = json.load(f)
    original_by_index = {row["id"]: row for row in (*dev, *test)}
    for case_id, public in public_ids.items():
        meta = projected_labels[case_id]
        original = original_by_index[meta["index_id"]]
        case_track = track(original) if meta["split"] == "dev" else "unlabeled_test"
        published = unconditional_binary_label(original) if case_track == "unconditional_binary" else (
            "hold" if case_track == "unanswerable" else "unadjudicated"
        )
        policy = policies[public["url"]]
        inputs = {"question": public["question"], "scenario": public["scenario"],
                  "policy": policy, "supplemental_evidence": None}
        packet_hash = digest(canonical(inputs))
        corpus_rows.append({
            "case_id": case_id, "index_id": meta["index_id"], "split": meta["split"],
            "track": case_track, "packet_sha256": packet_hash,
            "policy_sha256": digest(policy.encode()),
            "candidate_pool_lineage": "not_reconstructed_dependency_blocker",
            "selected_evidence": "not_reconstructed_dependency_blocker",
            "historical_exposure": "evaluator_only; historical details pending replay",
        })
        runtime_rows.append({
            "case_id": case_id, "inputs": inputs, "response": None, "candidate": None,
            "status": "not_processed_replay_dependency_blocker",
            "eligibility": {
                "source": {"eligible": None, "reason": "baseline_unavailable"},
                "polarity": {"eligible": None, "reason": "baseline_unavailable"},
            },
        })
        evaluator_rows.append({"case_id": case_id, "index_id": meta["index_id"],
                               "split": meta["split"], "track": case_track,
                               "published": published})
    archive_files = {}
    needed = {
        "november25": ("registration.json", "public-cases.json", "historical-comparison.json",
                       "matched-public-packets.json", "01-original/collection.json",
                       "04-final/collection.json"),
        "november26": ("registration.json", "public-cases.json", "historical-replay.json",
                       "economy-replay.json", "01-anchor/collection-citations-v2.json",
                       "02-exact-repeat/collection.json", "04-matched-repeat/collection.json"),
    }
    for name, base in (("november25", nov25), ("november26", nov26)):
        paths = [base / item for item in needed[name]]
        # Exact-review provenance is checked transitively by the replay itself;
        # pin every small request/reply/terminal artifact in the paired archive.
        if name == "november26":
            paths.extend(p for p in (base / "paired-evidence-archive-v1").rglob("*")
                         if p.is_file() and p.suffix in {".json", ".txt"})
        archive_files[name] = {str(path.relative_to(base)): _sha(path) for path in paths}
    sources = {
        "head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                               capture_output=True, text=True).stdout.strip(),
        "working_tree": subprocess.run(["git", "status", "--short"], cwd=ROOT, check=True,
                                       capture_output=True, text=True).stdout.splitlines(),
        "adapter_sha256": _sha(Path(__file__)), "replay_source_sha256": _tracked_sources(),
        "dataset_root": str(corpus.resolve()), "dataset_file_sha256": pins,
        "archive_files": archive_files, "replay_model_sessions": 0,
    }
    counts = Counter(row["track"] for row in corpus_rows)
    summary = {
        "status": "access_incomplete", "enrollment": len(runtime_rows),
        "fixed_published_binary": sum(row["published"] in {"yes", "no"} for row in evaluator_rows),
        "tracks": dict(counts), "eligible_counts": None,
        "eligible_count_reason": "P0 unavailable until replay dependency is installed",
        "c0_status": "not_replayed", "p0_statuses": {"not_processed_replay_dependency_blocker": len(runtime_rows)},
        "replay_error": f"{type(error).__name__}: {error}", "replay_model_sessions": 0,
    }
    registration = {
        "protocol": "portfolio-corpus-inputs-draft-v1", "status": "access_incomplete",
        "required_p0": "current integrated portfolio replay from saved November captures",
        "required_c0": "saved compact-first historical replay", "enrollment": 1089,
        "published_binary_count": 106, "corpus_sha256": pins,
        "source_manifest": "source-manifest.json", "runtime_rows": "baseline-results.jsonl",
        "evaluator_only_labels": "evaluator-only-labels.json",
        "no_live_generation_or_api_calls": True,
        "blocker": summary["replay_error"],
        "resume": "install declared dev dependency jsonschema>=4.25,<5 into the Python 3.13 project environment, then rerun this adapter",
        "old_saved_integrated_ledger_used_as_p0": False,
    }
    from bench.roadmap_full_inputs import seal
    seal(out / "registration-draft.json", registration)
    seal(out / "source-manifest.json", sources)
    _jsonl(out / "corpus-manifest.jsonl", corpus_rows)
    _jsonl(out / "baseline-results.jsonl", runtime_rows)
    _jsonl(out / "compact-reference.jsonl", [
        {"case_id": row["case_id"], "status": "not_replayed_dependency_blocker"}
        for row in corpus_rows
    ])
    seal(out / "routing-summary.json", summary)
    seal(out / "evaluator/evaluator-only-labels.json", evaluator_rows)
    return summary


def _jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))


def _sha(path: Path) -> str:
    return digest(path.read_bytes())


def _tracked_sources() -> dict[str, str]:
    paths = (
        "bench/portfolio_aggregate_replay.py", "bench/portfolio_aggregate.py",
        "bench/portfolio_source_check.py", "bench/portfolio_polarity_check.py",
        "bench/portfolio_revision.py", "bench/portfolio_runtime.py",
        "bench/portfolio_compact.py", "bench/roadmap_full_inputs.py",
        "bench/conditionalqa_contract.py",
    )
    return {name: _sha(ROOT / name) for name in paths}


def _track_index(corpus: Path) -> dict[tuple[str, str], str]:
    result: dict[tuple[str, str], str] = {}
    for split, filename in (("dev", "dev.json"), ("test_no_answer", "test_no_answer.json")):
        for row in json.loads((corpus / filename).read_bytes()):
            result[(split, row["id"])] = track(row) if split == "dev" else "unlabeled_test"
    return result


def export(corpus: Path, nov25: Path, nov26: Path, out: Path) -> dict[str, Any]:
    existing = [name for name in LABELS if (out / name).exists()]
    if existing:
        raise ValueError(f"adapter artifacts already exist: {', '.join(existing)}")
    out.mkdir(parents=True, exist_ok=True)
    try:
        replayed = replay(corpus, Files(nov26), Files(nov25))
    except Exception as error:
        if "jsonschema" not in str(error).lower():
            raise
        return _dependency_blocked_draft(corpus, nov25, nov26, out, error)
    cases, policies, labels, corpus_pins = load_corpus(corpus)
    tracks = _track_index(corpus)
    ledger = replayed.pop("rows")
    if len(ledger) != 1089 or len(cases) != 1089:
        raise ValueError("expected exact 1,089-position enrollment")

    # Full selected source text remains available for either saved evidence view.
    views = Files(nov25).read("matched-public-packets.json")
    supplemental = {
        "B": checked_sources(cases, policies, views, "B"),
        "C": checked_sources(cases, policies, views, "C_and_D"),
    }
    source_rows, baseline_rows, compact_rows, evaluator_rows = [], [], [], []
    eligibility = Counter()
    eligible_ids: dict[str, list[str]] = {"source": [], "polarity": []}
    budget_lower_bound = Counter()
    distinct_wires: dict[str, set[str]] = {"source": set(), "polarity": set()}
    track_counts = Counter()
    status_counts = Counter()
    for case_id, public in cases.items():
        saved = ledger[case_id]
        lane = saved["integrated"].get("selected_capture_lane")
        capture = saved["candidates"].get(lane) if lane else None
        response = capture.get("result") if capture else None
        answer_status = "archived_surface_missing"
        candidate = None
        if isinstance(response, dict):
            answer_status = "selected_saved_candidate"
            answer = response.get("answer")
            rationale = response.get("rationale")
            if answer in {"yes", "no", "abstain"} and isinstance(rationale, str) and rationale.strip():
                candidate = CandidateReply(
                    answer=answer,
                    rationale=rationale,
                    uncertain=bool(response.get("uncertain", False)),
                    criteria=response.get("criteria"),
                    conditions=response.get("conditions", []),
                )
        if capture and capture.get("status") != "completed":
            answer_status = "archived_candidate_failure"
        elif saved["integrated"].get("answer") == "failure":
            answer_status = "archived_portfolio_failure"

        extra = supplemental.get(lane, {}).get(case_id, {}) if lane in supplemental else {}
        evidence_items = []
        view_name = {"B": "B", "C": "C_and_D"}.get(lane)
        if view_name:
            packet_row = views[view_name].get(case_id)
            if packet_row:
                evidence_items = [dict(item) for item in packet_row["evidence"]]
        # reviewed_rule evidence is recovered from a replay-pinned publisher
        # review rather than the November 25 packet views. Keep its cited span
        # beside the selected response so downstream checkers receive it too.
        if lane == "reviewed_rule" and isinstance(response, dict):
            citation = response.get("evidence")
            if isinstance(citation, dict):
                source_id, quote = citation.get("source"), citation.get("quote")
                if isinstance(source_id, str) and isinstance(quote, str):
                    evidence_items.append({
                        "candidate_id": source_id, "source_url": "replay-pinned-reviewed-rule",
                        "text": quote, "source_sha256": digest(quote.encode()),
                        "evidence_identity": (saved["reviewed_rule_recovery"] or {}).get("evidence_identity"),
                        "request_sha256": capture.get("capture"),
                    })
        input_row = {
            "question": public["question"], "scenario": public["scenario"],
            "policy": policies[public["url"]],
            "supplemental_evidence": evidence_items,
        }
        full_response = {
            "selected_response": response,
            "aggregate_decision": saved["integrated"],
            "qualified_or_criteria": saved["integrated"].get("qualified_or_criteria", []),
        }
        packet = packet_for(input_row, full_response)
        source_wire = source_request(packet, candidate) if candidate else None
        polarity_wire = polarity_request(packet, candidate) if candidate else None
        for name, wire in (("source", source_wire), ("polarity", polarity_wire)):
            reason = "eligible" if wire is not None else ("no_candidate_projection" if candidate is None else "predicate_or_packet_limit")
            eligibility[f"{name}:{reason}"] += 1
            if wire is not None:
                eligible_ids[name].append(case_id)
                budget_lower_bound[name] += 2  # Two independent reader outputs are required.
                budget_lower_bound[f"{name}_request_bytes"] += 2 * len(wire)
                distinct_wires[name].add(digest(wire))

        stable = {
            "case_id": case_id, "index_id": saved["index_id"], "split": saved["split"],
            "packet_sha256": digest(canonical(input_row)),
            "policy_sha256": digest(input_row["policy"].encode()),
            "track": tracks[(labels[case_id]["split"], labels[case_id]["index_id"])],
        }
        track_counts[stable["track"]] += 1
        source_rows.append(stable | {
            "selected_lane": lane, "capture_id": (capture or {}).get("capture"),
            "capture_status": (capture or {}).get("status", "outcome_only_or_missing"),
            "selected_response_sha256": digest(canonical(response)) if response is not None else None,
            "selected_evidence": saved["candidate_evidence"].get(lane) if lane else None,
            "lineage_status": "verified_saved_lane_replay" if capture else "saved_outcome_only_no_surface",
            "supplemental_source_hashes": sorted({item["source_sha256"] for item in evidence_items}),
            "historical_exposure": {"published_evaluation": labels[case_id]["published"] in {"yes", "no"},
                                    "source_assessment": saved["saved_original_source_reference"] is not None},
        })
        baseline_rows.append({
            "case_id": case_id, "inputs": input_row,
            # Retain the exact chosen capture and the aggregate's decision
            # metadata independently; candidate is only a checker projection.
            "response": full_response,
            "candidate": candidate.model_dump() if candidate else None,
            "status": answer_status,
            "eligibility": {
                "source": {"eligible": source_wire is not None, "reason": "eligible" if source_wire is not None else ("no_candidate_projection" if candidate is None else "predicate_or_packet_limit")},
                "polarity": {"eligible": polarity_wire is not None, "reason": "eligible" if polarity_wire is not None else ("no_candidate_projection" if candidate is None else "predicate_or_packet_limit")},
            },
            "provenance": {"lane": lane, "capture": (capture or {}).get("capture"),
                           "capture_status": (capture or {}).get("status", "outcome_only_or_missing"),
                           "response_sha256": digest(canonical(response)) if response is not None else None},
        })
        compact_answer = saved["answers"]["compact_first"]
        compact_capture = saved["candidates"].get(saved["compact_capture_lane"])
        compact_rows.append({
            "case_id": case_id, "answer": compact_answer,
            "status": (compact_capture or {}).get("status", "missing"),
            "lane": saved["compact_capture_lane"],
            "capture": (compact_capture or {}).get("capture"),
            "response": (compact_capture or {}).get("result"),
            "response_sha256": digest(canonical((compact_capture or {}).get("result")))
                               if (compact_capture or {}).get("result") is not None else None,
        })
        evaluator_rows.append({
            "case_id": case_id, "index_id": saved["index_id"], "split": saved["split"],
            "track": stable["track"], "published": labels[case_id]["published"],
            "policy_family": public["url"],
            "saved_source_reference": saved["saved_original_source_reference"],
        })
        status_counts[answer_status] += 1

    source_manifest = {
        "head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip(),
        "working_tree": subprocess.run(["git", "status", "--short"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.splitlines(),
        "adapter_sha256": _sha(Path(__file__)), "replay_source_sha256": _tracked_sources(),
        "dataset_root": str(corpus.resolve()), "dataset_file_sha256": corpus_pins,
        "november25_archive_file_sha256": replayed["archive_sha256"]["november25"],
        "november26_archive_file_sha256": replayed["archive_sha256"]["november26"],
        "replay_model_sessions": 0,
    }
    summary = {
        "enrollment": len(baseline_rows), "fixed_published_binary": sum(row["published"] in {"yes", "no"} for row in evaluator_rows),
        "tracks": dict(track_counts), "p0_statuses": dict(status_counts),
        "eligibility": dict(eligibility), "distinct_eligible_positions": {key: len(value) for key, value in eligible_ids.items()},
        "distinct_eligible_union": len(set().union(*(set(x) for x in eligible_ids.values()))),
        "reader_output_count_lower_bound": dict(budget_lower_bound),
        "reader_output_count_total_lower_bound": sum(budget_lower_bound[name] for name in ("source", "polarity")),
        "distinct_request_bodies": {key: len(value) for key, value in distinct_wires.items()},
        "historical_published_scores": replayed["published_fixed_106"],
        "c0_reference_status": "replayed_from_saved_compact_capture",
        "missing_selected_surface_rows": status_counts["archived_surface_missing"],
        "full_replay_model_sessions": 0,
    }
    registration = {
        "protocol": "portfolio-corpus-inputs-draft-v1", "status": "offline_input_freeze_draft",
        "p0": "current integrated portfolio replay from saved November captures; no new generation",
        "c0": "saved compact-first historical replay; descriptive only",
        "enrollment": 1089, "published_binary_count": 106,
        "corpus_sha256": corpus_pins,
        "archive_sha256": {"november25": replayed["archive_sha256"]["november25"],
                            "november26": replayed["archive_sha256"]["november26"]},
        "source_manifest": "source-manifest.json", "runtime_rows": "baseline-results.jsonl",
        "evaluator_only_labels": "evaluator/evaluator-only-labels.json",
        "no_live_generation_or_api_calls": True,
        "known_surface_gaps": summary["missing_selected_surface_rows"],
    }
    from bench.roadmap_full_inputs import seal
    seal(out / "registration-draft.json", registration)
    seal(out / "source-manifest.json", source_manifest)
    _jsonl(out / "corpus-manifest.jsonl", source_rows)
    _jsonl(out / "baseline-results.jsonl", baseline_rows)
    _jsonl(out / "compact-reference.jsonl", compact_rows)
    seal(out / "routing-summary.json", summary)
    seal(out / "evaluator/evaluator-only-labels.json", evaluator_rows)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--november25", type=Path, default=DEFAULT_NOV25)
    parser.add_argument("--november26", type=Path, default=DEFAULT_NOV26)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    print(json.dumps(export(args.corpus, args.november25, args.november26, args.out), indent=2))


if __name__ == "__main__":
    main()
