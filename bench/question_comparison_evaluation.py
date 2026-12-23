"""Freeze anonymous question evidence, reviewer packets, and comparator results."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Literal

from app.dsl.ast import Claim, Expr
from app.translation.decision import PublicInput
from app.translation.formula_models import Record
from app.verifier.agreement import compare_claims
from app.verifier.question_comparison import Context, Direction, comparison_module

from bench.formula_semantics import check_semantics
from bench.fresh_grounded_campaign import _canonical, _decode, _sha
from bench.initial_comparison import _write
from bench.question_bindings import Evidence, Mapping, SavedTarget, SourceReview, reviewed_program
from bench.question_comparison import SOLVER_BUDGET, pinned_json, raw_file
from bench.question_comparison_replay import _read_rows

PACKET_SCHEMA = "policyproof-question-judgment-packet-v1"
REPLY_SCHEMA = "policyproof-question-judgment-reply-v1"
CHANGED = "changed_meaning"
type Label = Literal[
    "faithful", "changed_meaning", "rule_or_premise_problem", "ambiguous", "insufficient_evidence"
]


class ReviewPacket(Record):
    schema_version: Literal["policyproof-question-judgment-packet-v1"]
    case_id: str
    public: PublicInput
    source_review: SourceReview | None
    submitted_target: SavedTarget | None
    mapper_proposals: dict[str, Mapping]


class Judgment(Record):
    schema_version: Literal["policyproof-question-judgment-reply-v1"]
    case_id: str
    packet_sha256: str
    outcome: Label
    directions: tuple[Direction, ...]
    scenario_relevance: Literal["yes", "no", "unclear"]
    evidence: Evidence
    reason: str


def _seal(path: Path, document: dict) -> str:
    _write(path, document)
    path.chmod(0o400)
    return _sha(_canonical(document))


def freeze_inputs(
    binding_dir: Path,
    binding_sha: str,
    comparison_dir: Path,
    comparison_sha: str,
    replay_dirs: tuple[Path, Path],
    replay_sha: str,
    output: Path,
) -> dict[str, str]:
    binding = pinned_json(binding_dir / "binding-freeze.json", binding_sha)
    comparison = pinned_json(comparison_dir / "manifest.json", comparison_sha)
    replays = [pinned_json(path / "manifest.json", replay_sha) for path in replay_dirs]
    if (
        comparison["binding_freeze_sha256"] != binding_sha
        or comparison["readings_sha256"] != binding["readings_sha256"]
        or len(set(replay_dirs)) != 2
        or any(entry["comparison_manifest_sha256"] != comparison_sha for entry in replays)
        or any(entry["summary"] != comparison["summary"] for entry in replays)
    ):
        raise ValueError("Comparison and replays must bind the same frozen study")
    readings = _read_rows(binding_dir / "readings.jsonl", binding["readings_sha256"])
    checks, witnesses = (
        _read_rows(comparison_dir / name, comparison["files_sha256"][name])
        for name in ("checks.jsonl", "witnesses.jsonl")
    )
    replay_rows = []
    for path, manifest in zip(replay_dirs, replays, strict=True):
        for name, pin in manifest["files_sha256"].items():
            if _sha(raw_file(path / name)) != pin:
                raise ValueError("Replay artifact differs from its receipt")
        replay_rows.append(
            _read_rows(path / "replay.jsonl", manifest["files_sha256"]["replay.jsonl"])
        )
    if replay_rows[0] != replay_rows[1]:
        raise ValueError("Independent replays disagree")
    ids = {row["case_id"] for row in readings}
    if (
        len(readings) != len(ids)
        or len(ids) != 15
        or {row["case_id"] for row in checks} != ids
        or {row["case_id"] for row in replay_rows[0]} != ids
        or sum(row.get("replayed_witnesses", 0) for row in replay_rows[0]) != len(witnesses)
    ):
        raise ValueError("Frozen evaluation inventory does not match the pilot")

    candidate, packets = {}, {}
    for row in readings:
        cid = row["case_id"]
        packet = ReviewPacket(
            schema_version=PACKET_SCHEMA,
            case_id=cid,
            public=PublicInput.model_validate(row["public"]),
            source_review=SourceReview.model_validate(row["readings"])
            if "readings" in row
            else None,
            submitted_target=SavedTarget.model_validate(row["submitted_target"])
            if "submitted_target" in row
            else None,
            mapper_proposals={
                key: cell["proposal"] for key, cell in row.get("mappings", {}).items()
            },
        )
        packets[cid] = _seal(
            output / "review" / "packets" / f"{cid}.json", packet.model_dump(mode="json")
        )
        candidate[cid] = {
            "checks": [check for check in checks if check["case_id"] == cid],
            "witnesses": [
                {
                    "context": w["context"],
                    "reading_id": w["reading_id"],
                    "direction": w["direction"],
                }
                for w in witnesses
                if w["case_id"] == cid
            ],
            "source_review_note": packet.source_review.unresolved if packet.source_review else None,
        }
    prefix = {
        "binding_sha256": binding_sha,
        "comparison_sha256": comparison_sha,
        "replay_sha256": replay_sha,
        "review_sha256": comparison["review_sha256"],
    }
    return {
        "review": _seal(
            output / "review" / "manifest.json", {"schema": PACKET_SCHEMA, "packets": packets}
        ),
        "candidate": _seal(output / "candidate.json", {"inputs": prefix, "cases": candidate}),
    }


def _structural(row: dict) -> dict:
    if row["status"] != "recorded":
        return {"flag": None, "reason": row["reason"], "readings": {}}
    public = PublicInput.model_validate(row["public"])
    review = SourceReview.model_validate(row["readings"])
    result = {}
    for reading in review.readings:
        cell = row["mappings"][reading.reading_id]
        if cell["status"] != "bound":
            result[reading.reading_id] = {"flag": None, "reason": cell["result"]["reason"]}
            continue
        program = reviewed_program(public, reading)
        saved = Expr.model_validate(cell["result"])
        timeout = SOLVER_BUDGET["solver_call_ms"]
        semantics = check_semantics(
            public,
            program.model_copy(update={"query": saved}),
            reading.contract,
            timeout_ms=timeout,
        )
        issues = [issue.code for issue in semantics.issues if issue.code.startswith("query_")]
        unknown = any(
            issue.code == "comparison_inconclusive" and issue.subject == "query"
            for issue in semantics.issues
        )
        agreement = {}
        for context in Context:
            premise = program.premise if context == Context.SCENARIO else Expr.boolean(True)
            compared = compare_claims(
                comparison_module(program),
                Claim(
                    claim_id="submitted",
                    premise=premise,
                    conclusion=saved,
                    source_text=public.question,
                ),
                Claim(
                    claim_id="reviewed",
                    premise=premise,
                    conclusion=program.query,
                    source_text=public.question,
                ),
                timeout_ms=timeout,
            )
            agreement[context.value] = compared.status.value
        result[reading.reading_id] = {
            "flag": None
            if unknown
            else any(
                code in {"query_target_mismatch", "query_polarity_mismatch"} for code in issues
            ),
            "query_issues": issues,
            "claim_agreement": agreement,
        }
    flags = {item["flag"] for item in result.values()}
    return {"flag": next(iter(flags)) if len(flags) == 1 else None, "readings": result}


def freeze_comparators(binding_dir: Path, binding_sha: str, output: Path) -> str:
    binding = pinned_json(binding_dir / "binding-freeze.json", binding_sha)
    rows = _read_rows(binding_dir / "readings.jsonl", binding["readings_sha256"])
    return _seal(
        output,
        {
            "binding_sha256": binding_sha,
            "cases": {row["case_id"]: _structural(row) for row in rows},
        },
    )


def freeze_judgments(
    review: Path,
    review_sha: str,
    replies: Path,
    output: Path,
    *,
    reviewer: str,
    case_ids: set[str] | None = None,
) -> str:
    manifest = pinned_json(review / "manifest.json", review_sha)
    expected = set(manifest["packets"]) if case_ids is None else case_ids
    if (
        manifest["schema"] != PACKET_SCHEMA
        or not expected <= manifest["packets"].keys()
        or {path.name for path in replies.iterdir()} != {f"{cid}.json" for cid in expected}
    ):
        raise ValueError("Judgment replies differ from the assigned packet inventory")
    records = {}
    for cid in sorted(expected):
        packet_sha = manifest["packets"][cid]
        packet = ReviewPacket.model_validate(
            pinned_json(review / "packets" / f"{cid}.json", packet_sha)
        )
        raw = raw_file(replies / f"{cid}.json")
        judgment = Judgment.model_validate(_decode(raw))
        if (
            packet.case_id != cid
            or judgment.case_id != cid
            or judgment.packet_sha256 != packet_sha
            or not judgment.reason.strip()
            or len(set(judgment.directions)) != len(judgment.directions)
            or bool(judgment.directions) != (judgment.outcome == CHANGED)
            or (judgment.outcome != CHANGED and judgment.scenario_relevance != "unclear")
        ):
            raise ValueError("Invalid or mismatched blinded judgment")
        for citation in judgment.evidence:
            citation.check(getattr(packet.public, citation.source))
        records[cid] = {"reply_sha256": _sha(raw), **judgment.model_dump(mode="json")}
    return _seal(
        output,
        {
            "review_sha256": review_sha,
            "reviewer": reviewer,
            "model": "gpt-6-luna",
            "cases": records,
        },
    )


def agreement_key(row: dict) -> tuple:
    return row["outcome"], frozenset(row["directions"]), row["scenario_relevance"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--bindings-sha256", required=True)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--comparison-sha256", required=True)
    parser.add_argument("--replays", type=Path, nargs=2, required=True)
    parser.add_argument("--replay-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(
        freeze_inputs(
            args.bindings,
            args.bindings_sha256,
            args.comparison,
            args.comparison_sha256,
            tuple(args.replays),
            args.replay_sha256,
            args.output,
        )
    )


if __name__ == "__main__":
    main()
