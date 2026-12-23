"""Run the frozen pilot's directional checks without labels or saved votes."""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from app.dsl.ast import Expr
from app.dsl.typecheck import DSLComplexityError
from app.translation.decision import PublicInput
from app.translation.route_compiler import negate
from app.verifier import question_comparison as comparator

from bench.fresh_grounded_campaign import _canonical, _decode, _no_symlinks, _sha
from bench.initial_comparison import _put, _write
from bench.question_binding_study import SCHEMA as BINDING_SCHEMA
from bench.question_bindings import SourceReview, Unbound, reviewed_program
from bench.question_comparison import (
    SOLVER_BUDGET,
    pinned_json,
    raw_file,
    verify_source_packets,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "policyproof-question-directional-checks-v1"


def _comparisons(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    checks, witnesses = [], []
    for row in rows:
        public = PublicInput.model_validate(row["public"])
        text_pins = {field: _sha(text.encode()) for field, text in public.model_dump().items()}
        if text_pins != row["text_sha256"]:
            raise ValueError("Public texts differ from their frozen bindings")
        identity = {"case_id": row["case_id"], "source_status": row["status"]}
        if row["status"] == "unavailable":
            checks.extend(
                {
                    **identity,
                    "reading_id": None,
                    "context": context.value,
                    "binding_status": "unavailable",
                    "reason": row["reason"],
                }
                for context in comparator.Context
            )
            continue
        review = SourceReview.model_validate(row["readings"])
        mapping = row["mappings"]
        reading_ids = {r.reading_id for r in review.readings}
        if mapping.keys() != reading_ids or len(reading_ids) != len(review.readings):
            raise ValueError("Frozen mappings must cover every distinct reading")
        for reading in review.readings:
            target = mapping[reading.reading_id]
            record = {
                **identity,
                "reading_id": reading.reading_id,
                "source_review_note": review.unresolved,
                "binding_status": target["status"],
            }
            if target["status"] == "unbound":
                reason = Unbound.model_validate(target["result"]).reason
                checks.extend(
                    {**record, "context": context.value, "reason": reason}
                    for context in comparator.Context
                )
                continue
            if target["status"] != "bound":
                raise ValueError("Unknown frozen binding status")
            program = reviewed_program(public, reading)
            submitted = Expr.model_validate(target["result"])
            targets = {
                "submitted": submitted.model_dump(mode="json", exclude_none=True),
                "reading": program.query.model_dump(mode="json", exclude_none=True),
            }
            program_sha = _sha(_canonical(program.model_dump(mode="json", exclude_none=True)))
            try:
                results = comparator.compare_questions(
                    program,
                    submitted,
                    call_ms=SOLVER_BUDGET["solver_call_ms"],
                    reading_ms=SOLVER_BUDGET["reading_ms"],
                )
            except DSLComplexityError as error:
                checks.extend(
                    {
                        **record,
                        "context": context.value,
                        "relation": "inconclusive",
                        "reason": str(error),
                    }
                    for context in comparator.Context
                )
                continue
            for result in results:
                context_data = result.model_dump(mode="json", exclude_none=True)
                metadata = {
                    **record,
                    "context": result.context.value,
                    "program_sha256": program_sha,
                    "target_sha256": _sha(_canonical(targets)),
                }
                if result.relation == "inconsistent":
                    metadata["reason"] = "reviewed context is inconsistent"
                for direction, side in context_data.get("directions", {}).items():
                    witness = side.pop("witness", None)
                    if witness is not None:
                        signed = (
                            (submitted, negate(program.query))
                            if direction == comparator.Direction.SUBMITTED_YES
                            else (negate(submitted), program.query)
                        )
                        witnesses.append(
                            {
                                **metadata,
                                "direction": direction,
                                "signed_conditions": [
                                    term.model_dump(mode="json", exclude_none=True)
                                    for term in signed
                                ],
                                "primitive_checks": side["primitive_checks"],
                                "witness": witness,
                            }
                        )
                checks.append({**metadata, **context_data})
    return checks, witnesses


def _jsonl(rows: list[dict]) -> bytes:
    return b"".join(_canonical(row) + b"\n" for row in rows)


def run(
    bindings: Path,
    bindings_sha: str,
    review: Path,
    review_sha: str,
    output: Path,
) -> dict:
    output = output.absolute()
    _no_symlinks(output)
    if output.exists():
        raise FileExistsError("Use a new comparison run directory")
    packet_pins = verify_source_packets(review, review_sha)
    receipt = pinned_json(bindings / "binding-freeze.json", bindings_sha)
    data = raw_file(bindings / "readings.jsonl")
    if receipt["schema"] != BINDING_SCHEMA or receipt["readings_sha256"] != _sha(data):
        raise ValueError("Readings differ from the frozen binding receipt")
    expected_modules = {"question_binding_study.py", "question_bindings.py"}
    if receipt["code_sha256"].keys() != expected_modules or any(
        _sha(raw_file(ROOT / "bench" / module)) != expected
        for module, expected in receipt["code_sha256"].items()
    ):
        raise ValueError("Current binding code differs from the frozen binding receipt")
    rows = [_decode(line) for line in data.splitlines()]
    if len(rows) != len(packet_pins) or {row["case_id"] for row in rows} != packet_pins.keys():
        raise ValueError("Review inventory differs from the frozen bindings")
    for row in rows:
        case = row["case_id"]
        source = pinned_json(review / "source" / f"{case}.json", packet_pins[case])
        if any(source[field] != text for field, text in row["public"].items()):
            raise ValueError("Frozen reading has different public study text")

    checks, witnesses = _comparisons(rows)
    summary = {
        "case_count": len(rows),
        "context_binding_counts": dict(Counter(row["binding_status"] for row in checks)),
        "context_relations": {
            context.value: dict(
                Counter(
                    row["relation"]
                    for row in checks
                    if row["context"] == context and "relation" in row
                )
            )
            for context in comparator.Context
        },
        "verified_witnesses": len(witnesses),
    }
    files = {"checks.jsonl": _jsonl(checks), "witnesses.jsonl": _jsonl(witnesses)}
    manifest = {
        "schema": SCHEMA,
        "run_id": output.name,
        "source_commit": subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
        ).strip(),
        "code_sha256": {
            str(path.relative_to(ROOT)): _sha(raw_file(path))
            for path in (Path(__file__), Path(comparator.__file__))
        },
        "runtime": {"python": sys.version, "z3-solver": version("z3-solver")},
        "review_sha256": review_sha,
        "binding_freeze_sha256": bindings_sha,
        "readings_sha256": receipt["readings_sha256"],
        "solver_budget": SOLVER_BUDGET,
        "files_sha256": {name: _sha(raw) for name, raw in files.items()},
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".directional-checks-") as temp:
        stage = Path(temp) / "run"
        for name, raw in files.items():
            _put(stage / name, raw)
        _write(stage / "manifest.json", manifest)
        for path in stage.iterdir():
            path.chmod(0o400)
        stage.rename(output)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--bindings-sha256", required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--review-sha256", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    manifest = run(
        args.bindings, args.bindings_sha256, args.review, args.review_sha256, args.run_dir
    )
    print(_canonical(manifest["summary"]).decode())


if __name__ == "__main__":
    main()
