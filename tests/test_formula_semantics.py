"""Deterministic checks against independently cited question and policy bindings."""

import pytest
from app.dsl.ast import Expr
from app.dsl.canonicalize import canonicalize_expr
from app.translation.decision import Citation, Observation, PublicInput
from app.translation.formula_models import Citation as FormulaCitation
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.translation.route_models import Guard, TargetIdentity

from bench.formula_semantics import (
    ConditionalFinding,
    QuestionExpectation,
    RuleExpectation,
    SemanticContract,
    SemanticIssue,
    check_readings,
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
    assert grounded.reviewed_query_finding == "REFUTED"
    assert grounded.reviewed_rule_ids == ("adult_requirement",)
    assert grounded.reviewed_observation_indices == (0,)
    assert grounded.reviewed_supports_saved_answer


def test_cited_rule_requires_independent_semantic_review_to_support_a_saved_answer():
    rule = FormulaRule(
        rule_id="unclear_grant",
        assertion=APPLY,
        evidence=(
            FormulaCitation.model_validate(
                cite(PUBLIC.policy_text, "Residents may apply unless suspended.").model_dump()
            ),
        ),
    )
    result = check_semantics(PUBLIC, formula(rule), SemanticContract(question=TARGET))
    assert not result.issues
    assert result.contract_query_finding == "ENTAILED"
    assert result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_rule_ids
    assert not result.reviewed_supports_saved_answer


@pytest.mark.parametrize(
    "premise", [operation("not", ADULT), operation("and", ADULT, operation("not", ADULT))]
)
def test_unreviewed_or_inconsistent_premise_cannot_supply_reviewed_support(premise):
    rule = FormulaRule(rule_id="adult_requirement", assertion=operation("implies", APPLY, ADULT))
    result = check_semantics(
        PUBLIC,
        formula(rule, premise=premise),
        SemanticContract(question=TARGET, rules=(requirement(),)),
    )
    assert result.contract_query_finding in {"REFUTED", "INCONSISTENT"}
    assert result.reviewed_rule_ids == ("adult_requirement",)
    assert result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_supports_saved_answer


def test_reviewed_answer_to_the_expected_question_cannot_clear_a_polarity_mismatch():
    rule = FormulaRule(rule_id="adult_requirement", assertion=operation("implies", APPLY, ADULT))
    observation = Observation(
        assertion=operation("not", ADULT),
        evidence=(cite(PUBLIC.scenario, "I am 17 years old."),),
        interpretation="The applicant is under 18.",
    )
    candidate = formula(rule, query=operation("not", APPLY), premise=observation.assertion)
    contract = SemanticContract(
        question=TARGET, rules=(requirement(),), observations=(observation,)
    )
    result = check_semantics(PUBLIC, candidate, contract)
    assert result.issues == (SemanticIssue("query_polarity_mismatch", "may_apply"),)
    assert result.contract_query_finding == result.reviewed_query_finding == "REFUTED"
    assert not result.reviewed_supports_saved_answer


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


@pytest.mark.parametrize(
    ("award_finding", "decision", "supports"),
    [("ENTAILED", "yes", True), ("REFUTED", None, False), ("OPEN", None, False)],
)
def test_readings_require_agreement_and_keep_each_finding(award_finding, decision, supports):
    policy = "Residents may apply. " + (
        "Residents receive a place."
        if award_finding == "ENTAILED"
        else "Residents do not receive a place."
    )
    public = PUBLIC.model_copy(update={"policy_text": policy})
    residence = Observation(
        assertion=RESIDENT,
        evidence=(cite(public.scenario, "I live here."),),
        interpretation="The applicant is a resident.",
    )
    apply = RuleExpectation(
        rule_id="application",
        relation="sufficient",
        condition=RESIDENT,
        head=APPLY,
        evidence=(cite(policy, "Residents may apply."),),
        interpretation="Permission to apply.",
    )
    award = RuleExpectation(
        rule_id="award",
        relation="sufficient",
        condition=RESIDENT,
        head=ASSESSMENT if award_finding == "ENTAILED" else operation("not", ASSESSMENT),
        evidence=(cite(policy, policy.removeprefix("Residents may apply. ")),),
        interpretation="Receiving a place.",
    )
    alternate_target = TARGET.model_copy(update={"symbol_id": "receives_award", "level": "award"})
    rules = (apply,) if award_finding == "OPEN" else (apply, award)
    saved = formula(
        *(
            FormulaRule(rule_id=r.rule_id, assertion=operation("implies", r.condition, r.head))
            for r in rules
        ),
        premise=RESIDENT,
    )
    contracts = (
        SemanticContract(question=TARGET, rules=(apply,), observations=(residence,)),
        SemanticContract(question=alternate_target, rules=rules[1:], observations=(residence,)),
    )
    result = check_readings(public, saved, contracts)
    assert tuple(item.semantics.reviewed_query_finding for item in result.readings) == (
        "ENTAILED",
        award_finding,
    )
    assert result.reviewed_decision == decision
    assert result.reviewed_supports_saved_answer is supports

    if supports:
        no_bound_query = check_readings(
            public, saved.model_copy(update={"query": ADULT}), contracts
        )
        assert no_bound_query.reviewed_decision == "yes"
        assert not no_bound_query.reviewed_supports_saved_answer
        extra = RuleExpectation(
            rule_id="unmatched",
            relation="necessary",
            condition=RESIDENT,
            head=ASSESSMENT,
            evidence=award.evidence,
            interpretation="An unmatched reviewed award rule.",
        )
        unresolved_review = check_readings(
            public, saved, (contracts[0], contracts[1].model_copy(update={"rules": (award, extra)}))
        )
        assert unresolved_review.reviewed_decision == "yes"
        assert not unresolved_review.reviewed_supports_saved_answer


def test_readings_require_distinct_signed_targets():
    contract = SemanticContract(question=TARGET)
    with pytest.raises(ValueError, match="at least two distinct signed question targets"):
        check_readings(PUBLIC, formula(), (contract, contract))


def test_reviewed_scope_and_exception_give_only_conditional_support():
    assertion = operation("implies", RESIDENT, APPLY, unless=(SUSPENDED,))
    rule = FormulaRule(rule_id="resident_route", assertion=assertion)
    saved = formula(rule)
    contract = SemanticContract(question=TARGET, rules=(route(),))
    result = check_semantics(PUBLIC, saved, contract)
    applicability = canonicalize_expr(operation("and", RESIDENT, operation("not", SUSPENDED)))
    assert result.reviewed_conditionals == (
        ConditionalFinding("resident_route", applicability, "ENTAILED", "OPEN"),
    )
    assert result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_supports_saved_answer
    assert not check_semantics(
        PUBLIC, saved, SemanticContract(question=TARGET)
    ).reviewed_conditionals


def test_numeric_requirement_can_refute_without_yielding_eligibility_when_met():
    text = "Applicants must be at least 18."
    public = PUBLIC.model_copy(update={"policy_text": text})
    minimum = operation("ge", Expr.ref("age"), Expr.integer(18))
    expectation = RuleExpectation(
        rule_id="minimum_age",
        relation="necessary",
        condition=minimum,
        head=APPLY,
        evidence=(cite(text, text),),
        interpretation="Age threshold for applications.",
    )
    rule = FormulaRule(rule_id="minimum_age", assertion=operation("implies", APPLY, minimum))
    saved = formula(rule)
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="age", sort="Int", description="Age in years"),
            )
        }
    )
    result = check_semantics(public, saved, SemanticContract(question=TARGET, rules=(expectation,)))
    assert result.reviewed_conditionals == (
        ConditionalFinding("minimum_age", canonicalize_expr(minimum), "OPEN", "REFUTED"),
    )
    assert result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_supports_saved_answer


def test_mismatched_rule_cannot_supply_conditionals():
    wrong = FormulaRule(rule_id="adult_requirement", assertion=operation("implies", ADULT, APPLY))
    result = check_semantics(
        PUBLIC, formula(wrong), SemanticContract(question=TARGET, rules=(requirement(),))
    )
    assert result.issues == (SemanticIssue("reversed_rule_direction", "adult_requirement"),)
    assert not result.reviewed_conditionals
