"""Directional comparisons, conservative evidence, and both contexts."""

import pytest
import z3
from app.dsl.ast import Expr
from app.dsl.typecheck import DSLComplexityError
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.verifier import question_comparison as cmp

X = Expr.ref("x")
Y = Expr.ref("y")
ACTIVE = Expr.ref("active")
SUSPENDED = Expr.ref("suspended")
PERMITTED = Expr.ref("permitted")


def _not(value):
    return Expr(op="not", arg=value)


def _and(*values):
    return Expr(op="and", args=values)


def _eq(left, right):
    return Expr(op="eq", left=left, right=right)


def _program(reading, *rules, facts=None, sorts=None, decisions=()):
    sorts = sorts or {"x": "Bool", "y": "Bool"}
    return FormulaReply(
        declarations=tuple(
            FormulaSymbol(
                symbol_id=sid,
                sort=sort,
                description=sid,
                role="decision" if sid in decisions else "fact",
            )
            for sid, sort in sorts.items()
        ),
        rules=tuple(
            FormulaRule(rule_id=f"rule_{index}", assertion=rule) for index, rule in enumerate(rules)
        ),
        premise=Expr.boolean(True) if facts is None else facts,
        query=reading,
        outputs=decisions,
        interpretation="Synthetic comparison",
    )


@pytest.mark.parametrize(
    ("saved", "reading", "expected"),
    [
        (_and(X, Y), _and(Y, X), ("unsat", "unsat")),
        (X, _and(X, Y), ("sat", "unsat")),
        (_and(X, Y), X, ("unsat", "sat")),
        (X, _not(X), ("sat", "sat")),
    ],
)
def test_directional_relation_and_independent_witnesses(saved, reading, expected):
    program = _program(reading)
    for result in cmp.compare_questions(program, saved):
        assert result.consistency.status == "sat"
        assert result.relation == ("equivalent" if expected == ("unsat", "unsat") else "different")
        assert result.submitted.finding == result.reading.finding == "open"
        for direction, status in zip(cmp.Direction, expected, strict=True):
            evidence = result.directions[direction]
            assert evidence.check.status == status
            if status == "sat":
                assert evidence.witness_status == "verified"
                assert evidence.witness.submitted_value == (
                    direction == cmp.Direction.SUBMITTED_YES
                )
                assert evidence.witness.reading_value != evidence.witness.submitted_value
                assert all(
                    evidence.primitive_checks[key].status == "unsat"
                    for key in ("opposite_submitted", "opposite_reading")
                )


@pytest.mark.parametrize("suspended", [False, True])
def test_source_exception_can_agree_in_this_scenario_or_produce_a_direction(suspended):
    facts = _and(ACTIVE, SUSPENDED if suspended else _not(SUSPENDED))
    program = _program(
        PERMITTED,
        _eq(PERMITTED, _and(ACTIVE, _not(SUSPENDED))),
        facts=facts,
        sorts={"active": "Bool", "suspended": "Bool", "permitted": "Bool"},
        decisions=("permitted",),
    )
    policy, scenario = cmp.compare_questions(program, ACTIVE)
    assert policy.relation == "different"
    assert scenario.relation == ("different" if suspended else "equivalent")
    assert scenario.submitted.finding == "entailed"
    assert scenario.reading.finding == ("refuted" if suspended else "entailed")
    if suspended:
        witness = scenario.directions[cmp.Direction.SUBMITTED_YES].witness
        assert witness.scenario_stated == {"active": True, "suspended": True}
        assert witness.other_primitives == {}
        assert witness.assignment["permitted"] is False


def test_inconsistent_context_does_not_establish_an_implication():
    policy, scenario = cmp.compare_questions(_program(X, X, facts=_not(X)), X)
    assert policy.relation == "equivalent"
    assert policy.submitted.finding == "entailed"
    assert scenario.consistency.status == "unsat"
    assert scenario.relation == "inconsistent"
    assert scenario.directions is None
    assert scenario.submitted is None

    for result in cmp.compare_questions(_program(X, X, _not(X)), Y):
        assert result.relation == "inconsistent"
        assert result.directions is None


def test_an_unconstrained_decision_has_no_verified_witness():
    program = _program(Y, decisions=("y",))
    for result in cmp.compare_questions(program, X):
        for evidence in result.directions.values():
            assert evidence.check.status == "sat"
            assert evidence.witness_status == "inconclusive"
            assert evidence.witness is None
            assert evidence.primitive_checks["opposite_reading"].status == "sat"


def test_rational_assignment_is_rechecked_and_corrupted_assignments_fail():
    reading = Expr(op="lt", left=X, right=Expr.rational(1, 4))
    saved = Expr(op="lt", left=X, right=Expr.rational(1, 2))
    program = _program(reading, facts=_eq(X, Expr.rational(1, 3)), sorts={"x": "Real"})
    _, scenario = cmp.compare_questions(program, saved)
    direction = cmp.Direction.SUBMITTED_YES
    witness = scenario.directions[direction].witness
    assert witness.assignment == witness.scenario_stated == {"x": "1/3"}
    assert (
        cmp.check_assignment(
            program,
            program.premise,
            saved,
            reading,
            direction,
            witness.assignment,
        )["x"].denominator
        == 3
    )
    for corrupt in ({"x": "2/3"}, {"x": "2/6"}, {}, {"x": True}):
        with pytest.raises(ValueError):
            cmp.check_assignment(program, program.premise, saved, reading, direction, corrupt)


def test_type_errors_fail_before_solver_use():
    program = _program(X)
    with pytest.raises(ValueError, match="unknown symbol"):
        cmp.compare_questions(program, Expr.ref("unreviewed"))
    with pytest.raises(ValueError, match="requires Bool"):
        cmp.compare_questions(program, Expr.integer(1))


def test_unknown_and_deadline_never_establish_equivalence(monkeypatch):
    monkeypatch.setattr(z3.Solver, "check", lambda *_: z3.unknown)
    monkeypatch.setattr(z3.Solver, "reason_unknown", lambda *_: "timeout")
    results = cmp.compare_questions(_program(X), X)
    assert all(
        result.relation == "inconclusive" and result.directions is None for result in results
    )
    assert all(result.consistency.reason == "timeout" for result in results)
    clock = iter([0, 2, 3])
    monkeypatch.setattr(cmp, "monotonic", lambda: next(clock))
    results = cmp.compare_questions(_program(X), X, reading_ms=1)
    assert all(result.consistency.status == "skipped" for result in results)


def test_reviewed_theory_does_not_inherit_rules_from_symbol_names():
    action = Expr.ref("may_file")
    ban = Expr.ref("must_not_file")
    program = _program(_not(ban), sorts={"may_file": "Bool", "must_not_file": "Bool"})
    for result in cmp.compare_questions(program, action):
        witness = result.directions[cmp.Direction.SUBMITTED_YES].witness
        assert witness.assignment == {"may_file": True, "must_not_file": True}


def test_zero_divisor_does_not_supply_a_witness():
    quotient = Expr(op="div", left=Expr.integer(1), right=X)
    saved = Expr(op="gt", left=quotient, right=Expr.integer(0))
    program = _program(Expr.boolean(False), _eq(X, Expr.integer(0)), sorts={"x": "Int"})
    with pytest.raises(DSLComplexityError, match="arithmetic degree"):
        cmp.compare_questions(program, saved)
    with pytest.raises(ValueError, match="division by zero"):
        cmp.check_assignment(
            program, program.premise, saved, program.query, cmp.Direction.SUBMITTED_YES, {"x": 0}
        )
