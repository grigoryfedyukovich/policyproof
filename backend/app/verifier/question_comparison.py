"""Compare the signed meanings of two typed questions under a shared theory."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from math import floor
from time import monotonic
from typing import Literal

import z3
from pydantic import StrictBool, StrictInt, StrictStr

from app.compiler.evaluator import evaluate
from app.compiler.z3_compiler import CompiledPolicy, compile_expr, compile_policy, decode_model
from app.dsl.ast import Expr, ExprOp, PolicyModule, Rule, Sort, SortKind, SymbolDecl
from app.dsl.typecheck import validate_claim_expressions
from app.translation.formula_models import FormulaReply, Record


class Context(StrEnum):
    POLICY = "policy"
    SCENARIO = "scenario"


class Direction(StrEnum):
    SUBMITTED_YES = "submitted_yes_reading_no"
    SUBMITTED_NO = "submitted_no_reading_yes"


type Value = StrictBool | StrictInt | StrictStr


class Check(Record):
    status: Literal["sat", "unsat", "unknown", "skipped"]
    elapsed_ms: float = 0
    reason: str | None = None


class Polarity(Record):
    yes: Check
    no: Check
    finding: Literal["entailed", "refuted", "open", "inconclusive"]


class Witness(Record):
    assignment: dict[str, Value]
    scenario_stated: dict[str, Value]
    other_primitives: dict[str, Value]
    evaluated_rule_ids: tuple[str, ...]
    submitted_value: bool
    reading_value: bool


class DirectionCheck(Record):
    check: Check
    witness_status: Literal["verified", "inconclusive", "not_applicable"]
    witness: Witness | None = None
    primitive_checks: dict[str, Check] | None = None
    reason: str | None = None


class ContextComparison(Record):
    context: Context
    consistency: Check
    relation: Literal["equivalent", "different", "inconsistent", "inconclusive"]
    submitted: Polarity | None = None
    reading: Polarity | None = None
    directions: dict[Direction, DirectionCheck] | None = None


def comparison_module(program: FormulaReply) -> PolicyModule:
    """Use the reviewed formula's exact constraints in the native compiler."""
    return PolicyModule(
        module_id="reviewed_question_comparison",
        declarations=tuple(
            SymbolDecl(
                symbol_id=symbol.symbol_id,
                name=symbol.symbol_id,
                description=symbol.description,
                sort=Sort(kind=SortKind(symbol.sort)),
            )
            for symbol in program.declarations
        ),
        rules=tuple(
            Rule(rule_id=rule.rule_id, name=rule.rule_id, assertion=rule.assertion)
            for rule in program.rules
        ),
    )


def check_assignment(
    program: FormulaReply,
    premise: Expr,
    submitted: Expr,
    reading: Expr,
    direction: Direction,
    assignment: Mapping[str, Value],
) -> dict[str, bool | int | Fraction]:
    """Independently check rule satisfaction and both signed targets."""
    symbols = program.declarations
    if set(assignment) != {symbol.symbol_id for symbol in symbols}:
        raise ValueError("Witness must assign exactly the reviewed declarations")
    decoded: dict[str, bool | int | Fraction] = {}
    for symbol in symbols:
        sid, kind = symbol.symbol_id, symbol.sort
        value = assignment[sid]
        if kind == SortKind.BOOL and type(value) is bool:
            decoded[sid] = value
        elif kind == SortKind.INT and type(value) is int:
            decoded[sid] = value
        elif kind == SortKind.REAL and type(value) is str:
            decoded[sid] = Fraction(value)
            if str(decoded[sid]) != value:
                raise ValueError(f"Witness must use a canonical rational for {sid}")
        else:
            raise ValueError(f"Witness value has the wrong sort for {sid}")
    for rule in program.rules:
        if evaluate(rule.assertion, decoded) is not True:
            raise ValueError(f"Witness violates reviewed rule {rule.rule_id}")
    if evaluate(premise, decoded) is not True:
        raise ValueError("Witness violates the active facts")
    affirmative = direction == Direction.SUBMITTED_YES
    if evaluate(submitted, decoded) is not affirmative or evaluate(reading, decoded) is not (
        not affirmative
    ):
        raise ValueError("Witness does not satisfy both signed questions")
    return decoded


def _stated_refs(expression: Expr) -> set[str]:
    """Collect primitive values stated as literals or literal equalities in the facts."""
    if expression.op == ExprOp.AND:
        return set().union(*(_stated_refs(item) for item in expression.args))
    if expression.op == ExprOp.REF:
        return {expression.symbol_id}
    if expression.op == ExprOp.NOT and expression.arg.op == ExprOp.REF:
        return {expression.arg.symbol_id}
    if expression.op == ExprOp.EQ:
        for ref, literal in (
            (expression.left, expression.right),
            (expression.right, expression.left),
        ):
            if ref.op == ExprOp.REF and literal.op in {ExprOp.BOOL, ExprOp.INT, ExprOp.REAL}:
                return {ref.symbol_id}
    return set()


@dataclass(frozen=True)
class _Budget:
    call_ms: int
    deadline: float

    def run(
        self, solver: z3.Solver, *terms: z3.BoolRef, model: bool = False
    ) -> tuple[Check, z3.ModelRef | None]:
        start = monotonic()
        remaining = floor((self.deadline - start) * 1000)
        if remaining < 1:
            return Check(status="skipped", reason="reading budget exhausted"), None
        solver.set(timeout=min(self.call_ms, remaining))
        solver.push()
        try:
            solver.add(*terms)
            result = solver.check()
            ended = monotonic()
            elapsed = round((ended - start) * 1000, 3)
            if ended >= self.deadline:
                return Check(
                    status="unknown", elapsed_ms=elapsed, reason="reading budget exhausted"
                ), None
            if result == z3.unknown:
                return Check(
                    status="unknown", elapsed_ms=elapsed, reason=solver.reason_unknown()
                ), None
            if result == z3.unsat:
                return Check(status="unsat", elapsed_ms=elapsed), None
            return Check(status="sat", elapsed_ms=elapsed), solver.model() if model else None
        finally:
            solver.pop()


def _polarities(budget: _Budget, solver: z3.Solver, question: z3.BoolRef) -> Polarity:
    yes, _ = budget.run(solver, question)
    no, _ = budget.run(solver, z3.Not(question))
    finding = {
        ("sat", "unsat"): "entailed",
        ("unsat", "sat"): "refuted",
        ("sat", "sat"): "open",
    }.get((yes.status, no.status), "inconclusive")
    return Polarity(yes=yes, no=no, finding=finding)


def _direction(
    budget: _Budget,
    solver: z3.Solver,
    compiled: CompiledPolicy,
    program: FormulaReply,
    primitive_ids: set[str],
    premise: Expr,
    submitted: Expr,
    reading: Expr,
    s: z3.BoolRef,
    r: z3.BoolRef,
    direction: Direction,
) -> DirectionCheck:
    affirmative = direction == Direction.SUBMITTED_YES
    signed_s, signed_r = (s, z3.Not(r)) if affirmative else (z3.Not(s), r)
    logical, model = budget.run(solver, signed_s, signed_r, model=True)
    if logical.status != "sat" or model is None:
        return DirectionCheck(
            check=logical,
            witness_status="not_applicable" if logical.status == "unsat" else "inconclusive",
            reason=logical.reason,
        )
    try:
        assignment = {
            sid: str(value) if isinstance(value, Fraction) else value
            for sid, value in decode_model(compiled, model).items()
        }
        decoded = check_assignment(program, premise, submitted, reading, direction, assignment)
    except (AttributeError, ArithmeticError, ValueError, TypeError, z3.Z3Exception) as error:
        return DirectionCheck(
            check=logical, witness_status="inconclusive", reason=f"witness rejected: {error}"
        )

    pins = []
    for sid in sorted(primitive_ids):
        value = decoded[sid]
        literal = z3.Q(value.numerator, value.denominator) if isinstance(value, Fraction) else value
        pins.append(compiled.context.symbols[sid] == literal)
    consistency, _ = budget.run(solver, *pins)
    if consistency.status != "sat":
        return DirectionCheck(
            check=logical,
            witness_status="inconclusive",
            primitive_checks={"consistent": consistency},
            reason="could not confirm consistency with primitive values fixed",
        )
    opposite_s, _ = budget.run(solver, *pins, z3.Not(signed_s))
    opposite_r, _ = budget.run(solver, *pins, z3.Not(signed_r))
    checks = {
        "consistent": consistency,
        "opposite_submitted": opposite_s,
        "opposite_reading": opposite_r,
    }
    if opposite_s.status != "unsat" or opposite_r.status != "unsat":
        return DirectionCheck(
            check=logical,
            witness_status="inconclusive",
            primitive_checks=checks,
            reason="primitive values do not force both answers"
            if "sat" in (opposite_s.status, opposite_r.status)
            else "forcing both answers was inconclusive",
        )
    stated = _stated_refs(premise) & primitive_ids
    return DirectionCheck(
        check=logical,
        witness_status="verified",
        primitive_checks=checks,
        witness=Witness(
            assignment=assignment,
            scenario_stated={sid: assignment[sid] for sid in sorted(stated)},
            other_primitives={sid: assignment[sid] for sid in sorted(primitive_ids - stated)},
            evaluated_rule_ids=tuple(rule.rule_id for rule in program.rules),
            submitted_value=affirmative,
            reading_value=not affirmative,
        ),
    )


def compare_questions(
    program: FormulaReply,
    submitted: Expr,
    *,
    call_ms: int = 2_000,
    reading_ms: int = 60_000,
) -> tuple[ContextComparison, ContextComparison]:
    """Evaluate both implications within policy and within policy plus facts."""
    if any(type(v) is not int or v < 1 for v in (call_ms, reading_ms)):
        raise ValueError("Solver budgets must be positive integers in milliseconds")
    budget = _Budget(call_ms, monotonic() + reading_ms / 1000)
    compiled = compile_policy(comparison_module(program))
    validate_claim_expressions(program.premise, program.query, compiled.env)
    validate_claim_expressions(program.premise, submitted, compiled.env)
    s = compile_expr(submitted, compiled.context)
    r = compile_expr(program.query, compiled.context)
    primitive = {d.symbol_id for d in program.declarations if d.role == "fact"} - set(
        program.outputs
    )

    def in_context(context: Context) -> ContextComparison:
        premise = program.premise if context == Context.SCENARIO else Expr.boolean(True)
        solver = z3.Solver()
        # FormulaReply expresses domain constraints and policy rules explicitly.
        solver.add(
            *compiled.rule_constraints,
            *compiled.activations.values(),
            compile_expr(premise, compiled.context),
        )
        consistency, _ = budget.run(solver)
        if consistency.status != "sat":
            return ContextComparison(
                context=context,
                consistency=consistency,
                relation="inconsistent" if consistency.status == "unsat" else "inconclusive",
            )
        submitted_finding = _polarities(budget, solver, s)
        reading_finding = _polarities(budget, solver, r)
        directions = {
            direction: _direction(
                budget,
                solver,
                compiled,
                program,
                primitive,
                premise,
                submitted,
                program.query,
                s,
                r,
                direction,
            )
            for direction in Direction
        }
        raw = {side.check.status for side in directions.values()}
        relation = (
            "different" if "sat" in raw else "equivalent" if raw == {"unsat"} else "inconclusive"
        )
        return ContextComparison(
            context=context,
            consistency=consistency,
            relation=relation,
            submitted=submitted_finding,
            reading=reading_finding,
            directions=directions,
        )

    return in_context(Context.POLICY), in_context(Context.SCENARIO)
