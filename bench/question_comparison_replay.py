"""Independently replay a frozen directional comparison and its stored witnesses."""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from fractions import Fraction
from importlib.metadata import version
from math import floor
from pathlib import Path
from time import monotonic

import z3
from app.dsl.ast import Expr
from app.dsl.typecheck import DSLComplexityError, validate_claim_expressions, validate_module
from app.translation.decision import PublicInput
from app.translation.formula_models import FormulaReply
from app.translation.route_compiler import negate
from app.translation.sat_diagnostics import Logic
from app.verifier import question_comparison as cmp

from bench.fresh_grounded_campaign import _canonical, _decode, _no_symlinks, _sha
from bench.initial_comparison import _put, _write
from bench.question_binding_study import SCHEMA as BINDING_SCHEMA
from bench.question_bindings import SourceReview, Unbound, reviewed_program
from bench.question_comparison import SOLVER_BUDGET, pinned_json, raw_file, verify_source_packets
from bench.question_comparison_run import ROOT
from bench.question_comparison_run import SCHEMA as RUN_SCHEMA

SCHEMA = "policyproof-question-comparison-replay-v1"
ROW_KEY = ("case_id", "reading_id", "context")
CONTEXT_FIELDS = {"context", "consistency", "relation", "submitted", "reading", "directions"}
type Solve = Callable[..., str]


def _index(rows: list[dict], fields: tuple[str, ...]) -> dict:
    result = {}
    for row in rows:
        key = tuple(row[field] for field in fields)
        if key in result:
            raise ValueError(f"Duplicate replay record for {key}")
        result[key] = row
    return result


def _read_rows(path: Path, digest: str) -> list[dict]:
    data = raw_file(path)
    if _sha(data) != digest:
        raise ValueError(f"Frozen artifact hash differs: {path.name}")
    rows = [_decode(line) for line in data.splitlines()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected JSON objects in {path.name}")
    return rows


def _check_code(pins: dict[str, str], expected: set[str]) -> None:
    if pins.keys() != expected or any(
        _sha(raw_file(ROOT / name)) != pin for name, pin in pins.items()
    ):
        raise ValueError("Current code differs from the frozen study")


def _solver(logic: Logic, deadline: float) -> Solve:
    def check(*terms: z3.BoolRef) -> str:
        remaining = floor((deadline - monotonic()) * 1000)
        if remaining < 1:
            return "skipped"
        logic.timeout_ms = min(remaining, SOLVER_BUDGET["solver_call_ms"])
        result = logic.check(*terms)
        return "unknown" if monotonic() >= deadline else result["status"]

    return check


def _expect(actual: str, expected: str, description: str) -> None:
    if actual != expected:
        raise ValueError(f"{description} changed on replay: expected {expected}, got {actual}")


def _witness(
    program: FormulaReply,
    submitted: Expr,
    context: cmp.Context,
    direction: cmp.Direction,
    archived: dict,
    metadata: dict,
    checks: dict[str, cmp.Check] | None,
    logic: Logic,
    solve: Solve,
    active: tuple[z3.BoolRef, ...],
) -> str:
    affirmative = direction == cmp.Direction.SUBMITTED_YES
    signed = (
        (submitted, negate(program.query)) if affirmative else (negate(submitted), program.query)
    )
    signed_data = [term.model_dump(mode="json", exclude_none=True) for term in signed]
    if checks is None or set(checks) != {"consistent", "opposite_submitted", "opposite_reading"}:
        raise ValueError("Verified witness lacks the three primitive checks")
    expected = {
        **metadata,
        "direction": direction.value,
        "signed_conditions": signed_data,
        "primitive_checks": {
            key: check.model_dump(exclude_none=True) for key, check in checks.items()
        },
    }
    if {key: value for key, value in archived.items() if key != "witness"} != expected:
        raise ValueError("Witness provenance or signed conditions differ from the frozen check")
    witness = cmp.Witness.model_validate(archived["witness"])
    premise = program.premise if context == cmp.Context.SCENARIO else Expr.boolean(True)
    decoded = cmp.check_assignment(
        program, premise, submitted, program.query, direction, witness.assignment
    )
    primitive = {symbol.symbol_id for symbol in program.declarations if symbol.role == "fact"}
    primitive.difference_update(program.outputs)
    stated = cmp._stated_refs(premise) & primitive
    if (
        witness.scenario_stated != {name: witness.assignment[name] for name in stated}
        or witness.other_primitives
        != {name: witness.assignment[name] for name in primitive - stated}
        or witness.evaluated_rule_ids != tuple(rule.rule_id for rule in program.rules)
        or witness.submitted_value is not affirmative
        or witness.reading_value is not (not affirmative)
    ):
        raise ValueError("Stored witness values, rule inventory, or primitive partition differ")
    pins = []
    for name in sorted(primitive):
        value = decoded[name]
        literal = z3.Q(value.numerator, value.denominator) if isinstance(value, Fraction) else value
        pins.append(logic.symbols[name] == literal)
    terms = tuple(logic.term(term.model_dump(mode="json")) for term in signed)
    _expect(checks["consistent"].status, "sat", "stored primitive check consistent")
    _expect(solve(*active, *pins), "sat", "primitive check consistent")
    for key, term in zip(("opposite_submitted", "opposite_reading"), terms, strict=True):
        _expect(checks[key].status, "unsat", f"stored primitive check {key}")
        _expect(solve(*active, *pins, z3.Not(term)), "unsat", f"primitive check {key}")
    wording = (
        "The submitted question holds and the reviewed reading fails"
        if affirmative
        else "The submitted question fails and the reviewed reading holds"
    )
    properties = {symbol.symbol_id: symbol.description for symbol in program.declarations}
    explanation = f"{wording} in the {context.value} context."
    for heading, values in (
        ("Scenario values", witness.scenario_stated),
        ("Other primitive values", witness.other_primitives),
    ):
        if values:
            rendered = ", ".join(
                f"{properties[name]} = `{values[name]}`" for name in sorted(values)
            )
            explanation += f" {heading} were {rendered}."
    return f"{explanation} The fixed primitive values forced both displayed answers."


def _context(
    frozen: dict,
    metadata: dict,
    program: FormulaReply,
    submitted: Expr,
    logic: Logic,
    solve: Solve,
    witnesses: dict,
) -> tuple[dict, list[str]]:
    context = cmp.Context(metadata["context"])
    parsed = cmp.ContextComparison.model_validate(
        {key: value for key, value in frozen.items() if key in CONTEXT_FIELDS}
    )
    archived_meta = {key: value for key, value in frozen.items() if key not in CONTEXT_FIELDS}
    expected_meta = {key: value for key, value in metadata.items() if key != "context"}
    active = (logic.observed,) if context == cmp.Context.SCENARIO else ()
    consistency = solve(*active)
    _expect(consistency, parsed.consistency.status, "context consistency")
    if consistency == "unsat":
        expected_meta["reason"] = "reviewed context is inconsistent"
    if archived_meta != expected_meta:
        raise ValueError("Frozen context metadata differs from the reviewed reading")
    trace = {
        **metadata,
        "consistency": consistency,
        "relation": parsed.relation,
        "replayed_witnesses": 0,
    }
    if consistency != "sat":
        relation = "inconsistent" if consistency == "unsat" else "inconclusive"
        _expect(relation, parsed.relation, "context relation")
        if any(item is not None for item in (parsed.submitted, parsed.reading, parsed.directions)):
            raise ValueError("Unconfirmed context carries a solver finding")
        return trace, []
    s, r = logic.term(submitted.model_dump(mode="json")), logic.query
    for key, term, polarity in (("submitted", s, parsed.submitted), ("reading", r, parsed.reading)):
        if polarity is None:
            raise ValueError(f"Missing {key} signed checks")
        yes, no = solve(*active, term), solve(*active, z3.Not(term))
        _expect(yes, polarity.yes.status, f"{key} yes")
        _expect(no, polarity.no.status, f"{key} no")
        finding = {
            ("sat", "unsat"): "entailed",
            ("unsat", "sat"): "refuted",
            ("sat", "sat"): "open",
        }
        _expect(finding.get((yes, no), "inconclusive"), polarity.finding, f"{key} finding")
    if parsed.directions is None or set(parsed.directions) != set(cmp.Direction):
        raise ValueError("Frozen context lacks both directional checks")
    statuses, explanations = set(), []
    for direction, side in parsed.directions.items():
        terms = (s, z3.Not(r)) if direction == cmp.Direction.SUBMITTED_YES else (z3.Not(s), r)
        status = solve(*active, *terms)
        _expect(status, side.check.status, "directional check")
        statuses.add(status)
        if side.witness is not None:
            raise ValueError("Frozen checks must store assignments separately")
        if side.witness_status == "verified" and status == "sat":
            key = tuple(metadata[field] for field in ROW_KEY) + (direction.value,)
            archived = witnesses.pop(key, None)
            if archived is None:
                raise ValueError("Expected stored directional witness is missing")
            explanation = _witness(
                program,
                submitted,
                context,
                direction,
                archived,
                metadata,
                side.primitive_checks,
                logic,
                solve,
                active,
            )
            explanations.append(explanation)
        elif side.witness_status != ("not_applicable" if status == "unsat" else "inconclusive"):
            raise ValueError("Directional witness status does not match the logical result")
    relation = (
        "different"
        if "sat" in statuses
        else "equivalent"
        if statuses == {"unsat"}
        else "inconclusive"
    )
    _expect(relation, parsed.relation, "context relation")
    trace["replayed_witnesses"] = len(explanations)
    return trace, explanations


def replay_records(
    readings: list[dict], checks: list[dict], witnesses: list[dict]
) -> tuple[list[dict], list[str]]:
    """Replay stored decisions and validate each assignment under the fixed domain."""
    by_context = _index(checks, ROW_KEY)
    by_direction = _index(witnesses, (*ROW_KEY, "direction"))
    traces, explanations = [], []
    for row in _index(readings, ("case_id",)).values():
        public = PublicInput.model_validate(row["public"])
        if {field: _sha(text.encode()) for field, text in public.model_dump().items()} != row[
            "text_sha256"
        ]:
            raise ValueError("Source text digest differs")
        base = {"case_id": row["case_id"], "source_status": row["status"]}
        review = (
            None if row["status"] == "unavailable" else SourceReview.model_validate(row["readings"])
        )
        readings_to_check = review.readings if review is not None else (None,)
        if review is not None and (
            {reading.reading_id for reading in review.readings} != row["mappings"].keys()
            or len(review.readings) != len(row["mappings"])
        ):
            raise ValueError("Reading and mapping inventories differ")
        for reading in readings_to_check:
            reading_id = reading.reading_id if reading is not None else None
            mapping = row["mappings"][reading_id] if reading is not None else None
            status = mapping["status"] if mapping is not None else "unavailable"
            record = {**base, "reading_id": reading_id, "binding_status": status}
            if review is not None:
                record["source_review_note"] = review.unresolved
            reason, logic = None, None
            if status == "unavailable" and mapping is None:
                reason = row["reason"]
            elif status == "unbound":
                reason = Unbound.model_validate(mapping["result"]).reason
            elif status == "bound":
                deadline = monotonic() + SOLVER_BUDGET["reading_ms"] / 1000
                program = reviewed_program(public, reading)
                submitted = Expr.model_validate(mapping["result"])
                try:
                    env = validate_module(cmp.comparison_module(program))
                    validate_claim_expressions(program.premise, program.query, env)
                    validate_claim_expressions(program.premise, submitted, env)
                except DSLComplexityError as error:
                    reason = str(error)
                else:
                    raw = program.model_dump(mode="json", exclude_none=True)
                    record["program_sha256"] = _sha(_canonical(raw))
                    record["target_sha256"] = _sha(
                        _canonical(
                            {
                                "submitted": submitted.model_dump(mode="json", exclude_none=True),
                                "reading": raw["query"],
                            }
                        )
                    )
                    logic = Logic(program.model_dump(mode="json"))
                    solve = _solver(logic, deadline)
            else:
                raise ValueError("Unexpected binding status in the archived readings")
            for context in cmp.Context:
                metadata = {**record, "context": context.value}
                frozen = by_context.pop((row["case_id"], reading_id, context.value), None)
                if frozen is None:
                    raise ValueError("Missing frozen context check")
                if logic is None:
                    expected = {**metadata, "reason": reason}
                    if status == "bound":
                        expected["relation"] = "inconclusive"
                    if frozen != expected:
                        raise ValueError("Withheld context differs from its frozen reading")
                    traces.append(expected)
                else:
                    trace, notes = _context(
                        frozen, metadata, program, submitted, logic, solve, by_direction
                    )
                    traces.append(trace)
                    explanations.extend(notes)
    if by_context or by_direction:
        raise ValueError("Unexpected context or witness records remain")
    return traces, explanations


def replay(run: Path, run_sha: str, bindings: Path, review: Path, output: Path) -> dict:
    output = output.absolute()
    _no_symlinks(output)
    if output.exists():
        raise FileExistsError("Use a new replay directory")
    manifest = pinned_json(run / "manifest.json", run_sha)
    if (
        manifest["schema"] != RUN_SCHEMA
        or _canonical(manifest["solver_budget"]) != _canonical(SOLVER_BUDGET)
        or manifest["runtime"] != {"python": sys.version, "z3-solver": version("z3-solver")}
        or set(manifest["files_sha256"]) != {"checks.jsonl", "witnesses.jsonl"}
    ):
        raise ValueError("Replay requires the frozen run protocol and solver environment")
    _check_code(
        manifest["code_sha256"],
        {
            "backend/app/verifier/question_comparison.py",
            "bench/question_comparison_run.py",
        },
    )
    review_pins = verify_source_packets(review, manifest["review_sha256"])
    binding = pinned_json(bindings / "binding-freeze.json", manifest["binding_freeze_sha256"])
    if (
        binding["schema"] != BINDING_SCHEMA
        or binding["readings_sha256"] != manifest["readings_sha256"]
    ):
        raise ValueError("Binding receipt differs from the directional run")
    _check_code(
        {f"bench/{name}": pin for name, pin in binding["code_sha256"].items()},
        {"bench/question_binding_study.py", "bench/question_bindings.py"},
    )
    readings = _read_rows(bindings / "readings.jsonl", manifest["readings_sha256"])
    if (
        len(readings) != len(review_pins)
        or {row["case_id"] for row in readings} != review_pins.keys()
    ):
        raise ValueError("Review inventory differs from frozen readings")
    for row in readings:
        cid = row["case_id"]
        packet = pinned_json(review / "source" / f"{cid}.json", review_pins[cid])
        public = PublicInput.model_validate(row["public"]).model_dump()
        if any(packet[key] != value for key, value in public.items()):
            raise ValueError("Readings and review packet contain different public texts")
    checks, witnesses = (
        _read_rows(run / name, manifest["files_sha256"][name])
        for name in ("checks.jsonl", "witnesses.jsonl")
    )
    traces, explanations = replay_records(readings, checks, witnesses)
    summary = {
        "case_count": len(readings),
        "context_binding_counts": dict(Counter(row["binding_status"] for row in traces)),
        "context_relations": {
            context.value: dict(
                Counter(
                    row["relation"]
                    for row in traces
                    if row["context"] == context and "relation" in row
                )
            )
            for context in cmp.Context
        },
        "verified_witnesses": len(explanations),
    }
    if summary != manifest["summary"]:
        raise ValueError("Replayed summary differs from the frozen run")
    withheld = sum("relation" not in row for row in traces)
    lines = [
        "# Question comparison replay",
        "",
        f"Replayed {len(traces)} context records for {len(readings)} questions. "
        f"{withheld} context records retained their original missing-binding reasons.",
        "",
    ]
    for context, relations in summary["context_relations"].items():
        counts = ", ".join(f"{count} {relation}" for relation, count in sorted(relations.items()))
        lines.append(f"- In the {context} context, {counts or 'no bindings were available'}.")
    lines.extend(
        [
            "",
            "Equivalence requires a satisfiable context and two unsatisfiable disagreement tests.",
            "",
        ]
    )
    if explanations:
        lines.extend(f"- {explanation}" for explanation in explanations)
    else:
        lines.append("The frozen run contains no directional witness assignments.")
    files = {
        "replay.jsonl": b"".join(_canonical(row) + b"\n" for row in traces),
        "EXPLANATION.md": ("\n".join(lines) + "\n").encode(),
    }
    receipt = {
        "schema": SCHEMA,
        "comparison_manifest_sha256": run_sha,
        "binding_freeze_sha256": manifest["binding_freeze_sha256"],
        "review_sha256": manifest["review_sha256"],
        "replay_code_sha256": _sha(raw_file(Path(__file__))),
        "files_sha256": {name: _sha(raw) for name, raw in files.items()},
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".comparison-replay-") as temp:
        stage = Path(temp) / "replay"
        for name, raw in files.items():
            _put(stage / name, raw)
        _write(stage / "manifest.json", receipt)
        for path in stage.iterdir():
            path.chmod(0o400)
        stage.rename(output)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--run-sha256", required=True)
    parser.add_argument("--bindings", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = replay(args.run, args.run_sha256, args.bindings, args.review, args.output)
    print(_canonical(result["summary"]).decode())


if __name__ == "__main__":
    main()
