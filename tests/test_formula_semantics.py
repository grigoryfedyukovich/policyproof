"""Deterministic checks against independently cited question and policy bindings."""

import pytest
from app.dsl.ast import Expr
from app.translation.decision import Citation, Observation, PublicInput
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.translation.route_models import Guard, TargetIdentity

from bench.formula_semantics import (
    QuestionExpectation,
    RuleExpectation,
    SemanticContract,
    SemanticIssue,
    check_semantics,
)
from bench.formula_submission import operation

PUBLIC = PublicInput(
    policy_text=(
        "Applicants must be adults. Residents may apply unless suspended. "
        "Outside the district, applications are by post."
    ),
    scenario="I live here. I am 17 years old.",
    question="Can I apply?",
)
APPLY = Expr.ref("may_apply")
ADULT = Expr.ref("adult")
RESIDENT = Expr.ref("resident")
SUSPENDED = Expr.ref("suspended")
ASSESSMENT = Expr.ref("receives_award")
TRUE = Expr.boolean(True)


def cite(text, quote):
    start = text.index(quote)
    return Citation(start=start, end=start + len(quote), quote=quote)


TARGET = QuestionExpectation(
    symbol_id="may_apply",
    actor="applicant",
    action="apply",
    object="service",
    level="permission",
    polarity="positive",
    evidence=(cite(PUBLIC.question, "Can I apply?"),),
)


def formula(*rules, query=APPLY, premise=TRUE):
    return FormulaReply(
        declarations=tuple(
            FormulaSymbol(symbol_id=name, description=name)
            for name in ("may_apply", "adult", "resident", "suspended", "receives_award")
        ),
        rules=rules,
        query=query,
        premise=premise,
        interpretation="Permission to apply.",
    )


def requirement():
    return RuleExpectation(
        rule_id="adult_requirement",
        relation="necessary",
        condition=ADULT,
        head=APPLY,
        evidence=(cite(PUBLIC.policy_text, "Applicants must be adults."),),
        interpretation="Adults meet the age requirement.",
    )


def route():
    return RuleExpectation(
        rule_id="resident_route",
        relation="sufficient",
        condition=Expr.boolean(True),
        head=APPLY,
        scope=(
            Guard(
                condition_id="residence",
                assertion=RESIDENT,
                interpretation="Resident route scope.",
                evidence=(cite(PUBLIC.policy_text, "Residents may apply"),),
            ),
        ),
        exceptions=(
            Guard(
                condition_id="suspension",
                assertion=SUSPENDED,
                interpretation="Suspension exception.",
                evidence=(cite(PUBLIC.policy_text, "unless suspended"),),
            ),
        ),
        evidence=(cite(PUBLIC.policy_text, "Residents may apply unless suspended."),),
        interpretation="The resident route is subject to suspension.",
    )


@pytest.mark.parametrize(
    ("query", "candidate_target", "expected"),
    [
        (operation("not", APPLY), None, "query_polarity_mismatch"),
        (ASSESSMENT, None, "query_target_mismatch"),
        (
            APPLY,
            TargetIdentity(
                **TARGET.model_dump(exclude={"evidence", "polarity", "level"}), level="award"
            ),
            "query_target_mismatch",
        ),
    ],
)
def test_checks_the_query_against_the_cited_target(query, candidate_target, expected):
    result = check_semantics(
        PUBLIC,
        formula(query=query),
        SemanticContract(question=TARGET),
        candidate_target=candidate_target,
    )
    assert result.issues == (SemanticIssue(expected, "may_apply"),)


def test_detects_reversed_requirement_even_when_the_current_premise_masks_it():
    expected = requirement()
    wrong = FormulaRule(rule_id=expected.rule_id, assertion=operation("implies", ADULT, APPLY))
    result = check_semantics(
        PUBLIC, formula(wrong, premise=APPLY), SemanticContract(question=TARGET, rules=(expected,))
    )
    assert result.issues == (SemanticIssue("reversed_rule_direction", "adult_requirement"),)
    right = wrong.model_copy(update={"assertion": operation("or", operation("not", APPLY), ADULT)})
    assert not check_semantics(
        PUBLIC, formula(right), SemanticContract(question=TARGET, rules=(expected,))
    ).issues


@pytest.mark.parametrize(
    ("assertion", "issues"),
    [
        (
            operation("implies", RESIDENT, APPLY),
            (SemanticIssue("rule_applies_during_exception", "resident_route"),),
        ),
        (
            operation("implies", operation("not", SUSPENDED), APPLY),
            (SemanticIssue("rule_applies_outside_scope", "resident_route"),),
        ),
        (operation("implies", RESIDENT, APPLY, unless=(SUSPENDED,)), ()),
    ],
)
def test_checks_rule_scope_and_exception_independently(assertion, issues):
    rule = FormulaRule(rule_id="resident_route", assertion=assertion)
    result = check_semantics(
        PUBLIC, formula(rule), SemanticContract(question=TARGET, rules=(route(),))
    )
    assert result.issues == issues


def test_missing_observation_and_disconnected_premise_have_distinct_diagnostics():
    requirement_rule = FormulaRule(
        rule_id="adult_requirement", assertion=operation("implies", APPLY, ADULT)
    )
    observation = Observation(
        assertion=operation("not", ADULT),
        evidence=(cite(PUBLIC.scenario, "I am 17 years old."),),
        interpretation="The applicant is under 18.",
    )
    contract = SemanticContract(
        question=TARGET, rules=(requirement(),), observations=(observation,)
    )
    initial = check_semantics(PUBLIC, formula(requirement_rule, premise=RESIDENT), contract)
    assert initial.issues == (SemanticIssue("observation_missing", "observation[0]"),)
    assert initial.disconnected_premise_symbols == ("resident",)
    assert initial.contract_query_finding == "OPEN"
    assert initial.branch_compatibility["adult"] == {
        "yes": {"true": "sat", "false": "unsat"},
        "no": {"true": "sat", "false": "sat"},
    }
    grounded = check_semantics(
        PUBLIC, formula(requirement_rule, premise=observation.assertion), contract
    )
    assert not grounded.issues
    assert grounded.contract_query_finding == "REFUTED"


def test_reports_unconnected_query_symbol_and_validates_independent_evidence():
    contract = SemanticContract(question=TARGET)
    result = check_semantics(PUBLIC, formula(), contract)
    assert result.query_only_symbols == ("may_apply",)
    incorrect = contract.model_copy(
        update={
            "question": TARGET.model_copy(
                update={
                    "evidence": (Citation(start=0, end=12, quote="May I apply?"),),
                }
            )
        }
    )
    with pytest.raises(ValueError, match="citation does not match"):
        check_semantics(PUBLIC, formula(), incorrect)
