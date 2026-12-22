"""Deterministic checks against independently cited question and policy bindings."""

import pytest
from app.dsl.ast import Expr
from app.dsl.canonicalize import canonicalize_expr
from app.translation.decision import Citation, Observation, PublicInput
from app.translation.formula_models import Citation as FormulaCitation
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.translation.route_models import Guard, TargetIdentity
from pydantic_core import to_jsonable_python

from bench.formula_semantics import (
    CompoundQuestionExpectation,
    ConditionalFinding,
    DefinedGuardFinding,
    GuardDefinition,
    PremiseRemovalCheck,
    QuantityThreshold,
    QuestionExpectation,
    QuestionObservationFinding,
    QuestionObservationResult,
    RuleExpectation,
    SavedInputCondition,
    SemanticContract,
    SemanticIssue,
    check_readings,
    check_same_fact_answers,
    check_semantics,
    diagnose_reviewed_branches,
    diagnose_saved_proof,
    diagnose_saved_query,
    minimize_saved_proof,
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


@pytest.fixture
def dormancy_case():
    public = PublicInput(
        policy_text="Companies that register late must file a return for their dormant period.",
        scenario="We registered after the accounting reference date.",
        question="Must we file a return for the period we were dormant?",
    )
    late, dormant, must_file = map(Expr.ref, ("late_registration", "dormant", "must_file"))
    rule = RuleExpectation(
        rule_id="dormancy_return",
        relation="sufficient",
        condition=operation("and", late, dormant),
        head=must_file,
        evidence=(cite(public.policy_text, public.policy_text),),
        interpretation=public.policy_text,
    )
    target = QuestionExpectation(
        symbol_id="must_file",
        actor="company",
        action="file",
        object="dormant-period return",
        level="obligation",
        polarity="positive",
        evidence=(cite(public.question, public.question),),
    )
    saved = FormulaReply(
        declarations=(
            FormulaSymbol(symbol_id="late_registration", description="Registered late"),
            FormulaSymbol(symbol_id="dormant", description="The company was dormant"),
            FormulaSymbol(symbol_id="must_file", description="Must file", role="decision"),
        ),
        rules=(
            FormulaRule(
                rule_id=rule.rule_id, assertion=operation("implies", rule.condition, must_file)
            ),
        ),
        premise=late,
        query=must_file,
        outputs=("must_file",),
        interpretation="Must file a return for the dormant period.",
    )
    observation = Observation(
        assertion=dormant,
        evidence=(cite(public.question, "the period we were dormant"),),
        interpretation="The question describes a dormant period.",
    )
    registration = Observation(
        assertion=late,
        evidence=(cite(public.scenario, public.scenario),),
        interpretation="The company registered late.",
    )
    contract = SemanticContract(question=target, rules=(rule,), observations=(registration,))
    return public, saved, contract, observation


@pytest.mark.parametrize(
    ("grounding", "premise_finding", "hypothetical"),
    [
        ("omitted", "OPEN", "ENTAILED"),
        ("asserted", "ENTAILED", "ENTAILED"),
        ("contradicted", "REFUTED", "INCONSISTENT"),
    ],
)
def test_question_supplied_fact_changes_only_the_hypothetical_finding(
    dormancy_case, grounding, premise_finding, hypothetical
):
    public, saved, contract, observation = dormancy_case
    if grounding != "omitted":
        assertion = observation.assertion
        if grounding == "contradicted":
            assertion = operation("not", assertion)
        saved = saved.model_copy(update={"premise": operation("and", saved.premise, assertion)})
    baseline = check_semantics(public, saved, contract)
    result = check_semantics(public, saved, contract, question_observations=(observation,))
    assert isinstance(result, QuestionObservationResult)
    assert result.question_observation_findings == (
        QuestionObservationFinding(0, premise_finding, hypothetical, "ENTAILED"),
    )
    baseline_fields = to_jsonable_python(baseline)
    assert "question_observation_findings" not in baseline_fields
    assert {k: v for k, v in vars(result).items() if k != "question_observation_findings"} == vars(
        baseline
    )
    if grounding == "omitted":
        assert result.contract_query_finding == "OPEN"
        assert not result.reviewed_supports_saved_answer


@pytest.mark.parametrize("unreviewed", ["rules", "observations"])
def test_question_observation_does_not_rely_on_an_unreviewed_rule_or_fact(
    dormancy_case, unreviewed
):
    public, saved, contract, observation = dormancy_case
    partial = contract.model_copy(update={unreviewed: ()})

    result = check_semantics(public, saved, partial, question_observations=(observation,))

    assert result.question_observation_findings == (
        QuestionObservationFinding(0, "OPEN", "ENTAILED", "OPEN"),
    )
    assert (result.contract_query_finding, result.reviewed_query_finding) == ("OPEN", "OPEN")
    assert not result.reviewed_supports_saved_answer


def test_question_observation_can_conflict_with_a_reviewed_scenario_fact(dormancy_case):
    public, saved, contract, observation = dormancy_case
    active = "We were trading throughout that period."
    public = public.model_copy(update={"scenario": f"{public.scenario} {active}"})
    contrary = Observation(
        assertion=operation("not", observation.assertion),
        evidence=(cite(public.scenario, active),),
        interpretation="The company was trading during the period.",
    )
    saved = saved.model_copy(
        update={"premise": operation("and", saved.premise, contrary.assertion)}
    )
    contract = contract.model_copy(update={"observations": (*contract.observations, contrary)})

    result = check_semantics(public, saved, contract, question_observations=(observation,))

    assert result.question_observation_findings == (
        QuestionObservationFinding(0, "REFUTED", "INCONSISTENT", "INCONSISTENT"),
    )
    assert result.reviewed_observation_indices == (0, 1)
    assert not result.reviewed_supports_saved_answer


def test_question_observation_cannot_use_an_exact_quote_from_the_scenario(dormancy_case):
    public, saved, contract, observation = dormancy_case
    observation = observation.model_copy(
        update={"evidence": (cite(public.scenario, public.scenario),)}
    )
    with pytest.raises(ValueError, match="citation does not match"):
        check_semantics(public, saved, contract, question_observations=(observation,))


def test_question_observation_cannot_assert_the_original_decision(dormancy_case):
    public, saved, contract, observation = dormancy_case
    observation = observation.model_copy(update={"assertion": saved.query})
    with pytest.raises(ValueError, match="independent factual inputs"):
        check_semantics(public, saved, contract, question_observations=(observation,))


def test_detached_update_query_stays_open_when_the_review_is_required():
    public = PublicInput(
        policy_text="Review the assessment after significant changes to the ship.",
        scenario="We installed a new propulsion system, a significant change.",
        question="Do we have to update the risk assessment?",
    )
    changed, review, update = map(Expr.ref, ("ship_changed", "review_required", "update_required"))
    reviewed = RuleExpectation(
        rule_id="review_after_change",
        relation="sufficient",
        condition=changed,
        head=review,
        evidence=(cite(public.policy_text, public.policy_text),),
        interpretation=public.policy_text,
    )
    contract = SemanticContract(
        question=QuestionExpectation(
            symbol_id="update_required",
            actor="operator",
            action="update",
            object="risk assessment",
            level="obligation",
            polarity="positive",
            evidence=(cite(public.question, public.question),),
        ),
        rules=(reviewed,),
        observations=(
            Observation(
                assertion=changed,
                evidence=(cite(public.scenario, public.scenario),),
                interpretation=public.scenario,
            ),
        ),
    )
    saved = FormulaReply(
        declarations=(
            FormulaSymbol(symbol_id="ship_changed", description="Significant change"),
            FormulaSymbol(symbol_id="review_required", description="Review", role="decision"),
            FormulaSymbol(symbol_id="update_required", description="Update", role="decision"),
        ),
        rules=(
            FormulaRule(rule_id=reviewed.rule_id, assertion=operation("implies", changed, review)),
        ),
        premise=changed,
        query=update,
        outputs=("review_required", "update_required"),
        interpretation=public.question,
    )
    result = check_semantics(public, saved, contract)
    assert result.reviewed_rule_ids == ("review_after_change",)
    assert result.query_only_symbols == ("update_required",)
    assert result.contract_query_finding == result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_supports_saved_answer
    diagnosis = diagnose_saved_query(saved)
    assert diagnosis.finding == "OPEN"
    assert diagnosis.query_completely_disconnected
    assert diagnosis.shared_inputs == ("ship_changed",)
    assert diagnosis.opposite_answers_with_shared_inputs == "possible"
    assert diagnosis.opposite_answers_varying_query_symbols == "possible"
    assert diagnosis.other_decisive_outputs == {"review_required": "yes"}
    assert not diagnosis.input_conditions
    replacement = check_semantics(public, saved.model_copy(update={"query": review}), contract)
    assert SemanticIssue("query_target_mismatch", "update_required") in replacement.issues


@pytest.mark.parametrize("definition_location", ["rule", "premise"])
def test_saved_query_depends_on_a_fact_even_when_both_branches_are_open(definition_location):
    equivalence = operation("eq", APPLY, RESIDENT)
    if definition_location == "rule":
        saved = formula(FormulaRule(rule_id="residence_defines_permission", assertion=equivalence))
    else:
        saved = formula(premise=equivalence)
    saved = saved.model_copy(update={"outputs": ("may_apply",)})
    diagnosis = diagnose_saved_query(saved)
    assert diagnosis.finding == "OPEN"
    assert diagnosis.query_only_symbols == ()
    assert diagnosis.opposite_answers_with_shared_inputs == "impossible"
    assert diagnosis.opposite_answers_varying_query_symbols == "impossible"
    assert diagnosis.input_conditions == (SavedInputCondition("resident", "ENTAILED", "REFUTED"),)


def test_saved_factual_query_remains_a_shared_input():
    diagnosis = diagnose_saved_query(formula(query=RESIDENT))
    assert diagnosis.finding == "OPEN"
    assert "resident" in diagnosis.shared_inputs
    assert diagnosis.opposite_answers_with_shared_inputs == "impossible"
    assert diagnosis.opposite_answers_varying_query_symbols == "possible"
    assert not diagnosis.input_conditions


def test_saved_compound_query_can_have_one_unlinked_conjunct():
    saved = formula(query=operation("and", APPLY, ASSESSMENT), premise=ASSESSMENT).model_copy(
        update={"outputs": ("may_apply", "receives_award")}
    )
    diagnosis = diagnose_saved_query(saved)
    assert diagnosis.finding == "OPEN"
    assert diagnosis.query_only_symbols == ("may_apply",)
    assert not diagnosis.query_completely_disconnected
    assert diagnosis.opposite_answers_with_shared_inputs == "possible"
    assert not diagnosis.other_decisive_outputs


def test_saved_decisive_query_skips_the_opposite_answer_checks():
    diagnosis = diagnose_saved_query(formula(premise=APPLY))
    assert diagnosis.finding == "ENTAILED"
    assert diagnosis.opposite_answers_with_shared_inputs == "not_open"
    assert diagnosis.opposite_answers_varying_query_symbols == "not_open"
    assert not diagnosis.input_conditions


def test_saved_proof_checks_each_premise_and_rule_separately():
    saved = formula(
        FormulaRule(rule_id="residence", assertion=operation("implies", RESIDENT, ADULT)),
        FormulaRule(rule_id="permission", assertion=operation("implies", ADULT, APPLY)),
        FormulaRule(rule_id="separate_award", assertion=ASSESSMENT),
        premise=operation("and", RESIDENT, SUSPENDED),
    )

    result = diagnose_saved_proof(saved)

    assert result.finding == "ENTAILED"
    assert result.premise_checks == (
        PremiseRemovalCheck(RESIDENT, "sat"),
        PremiseRemovalCheck(SUSPENDED, "unsat"),
    )
    assert result.rule_checks == {
        "residence": "sat",
        "permission": "sat",
        "separate_award": "unsat",
    }


def test_saved_negative_proof_checks_whether_yes_becomes_possible():
    saved = formula(
        FormulaRule(
            rule_id="ban", assertion=operation("implies", SUSPENDED, operation("not", APPLY))
        ),
        premise=SUSPENDED,
    )

    result = diagnose_saved_proof(saved)

    assert result.finding == "REFUTED"
    assert result.premise_checks == (PremiseRemovalCheck(SUSPENDED, "sat"),)
    assert result.rule_checks == {"ban": "sat"}


def test_saved_proof_preserves_duplicate_premises_during_single_removal():
    saved = formula(
        FormulaRule(
            rule_id="route",
            assertion=operation("implies", operation("and", ADULT, RESIDENT), APPLY),
        ),
        premise=operation("and", ADULT, operation("and", ADULT, RESIDENT)),
    )

    result = diagnose_saved_proof(saved)

    assert result.premise_checks == (
        PremiseRemovalCheck(ADULT, "unsat"),
        PremiseRemovalCheck(ADULT, "unsat"),
        PremiseRemovalCheck(RESIDENT, "sat"),
    )


@pytest.mark.parametrize(
    ("premise", "finding"), [(TRUE, "OPEN"), (Expr.boolean(False), "INCONSISTENT")]
)
def test_saved_proof_skips_nonbinary_queries(premise, finding):
    result = diagnose_saved_proof(formula(premise=premise))

    assert result.finding == finding
    assert not result.premise_checks
    assert not result.rule_checks


def test_saved_proof_finds_a_support_when_alternative_routes_are_individually_redundant():
    saved = formula(
        FormulaRule(rule_id="adult_route", assertion=operation("implies", ADULT, APPLY)),
        FormulaRule(rule_id="resident_route", assertion=operation("implies", RESIDENT, APPLY)),
        premise=operation("and", ADULT, RESIDENT),
    )
    dependencies = diagnose_saved_proof(saved)
    assert all(item.opposite_status == "unsat" for item in dependencies.premise_checks)
    assert set(dependencies.rule_checks.values()) == {"unsat"}

    support = minimize_saved_proof(saved)

    assert support.premise_indices == (1,)
    assert support.rule_ids == ("resident_route",)
    assert support.branch_statuses == {"yes": "sat", "no": "unsat"}
    assert support.inclusion_minimal


def test_saved_negative_proof_support_preserves_refutation():
    saved = formula(
        FormulaRule(
            rule_id="bar", assertion=operation("implies", SUSPENDED, operation("not", APPLY))
        ),
        premise=operation("and", RESIDENT, SUSPENDED),
    )

    support = minimize_saved_proof(saved)

    assert support.finding == "REFUTED"
    assert support.premise_indices == (1,)
    assert support.rule_ids == ("bar",)
    assert support.branch_statuses == {"yes": "unsat", "no": "sat"}
    assert support.inclusion_minimal


def test_saved_tautological_query_has_empty_support():
    saved = formula(query=operation("or", APPLY, operation("not", APPLY)), premise=RESIDENT)

    support = minimize_saved_proof(saved)

    assert support.finding == "ENTAILED"
    assert not support.premise_indices
    assert not support.rule_ids
    assert support.branch_statuses == {"yes": "sat", "no": "unsat"}
    assert support.inclusion_minimal


def test_saved_open_query_has_no_proof_support():
    support = minimize_saved_proof(formula())

    assert support.finding == "OPEN"
    assert not support.branch_statuses
    assert not support.inclusion_minimal


def test_saved_input_conditions_exclude_a_fixed_fact_and_a_decision_output():
    saved = formula(
        FormulaRule(
            rule_id="adult_resident_route",
            assertion=operation("implies", operation("and", ADULT, RESIDENT), APPLY),
        ),
        FormulaRule(rule_id="award_route", assertion=operation("implies", ASSESSMENT, APPLY)),
        premise=ADULT,
    ).model_copy(update={"outputs": ("may_apply", "receives_award")})
    diagnosis = diagnose_saved_query(saved)
    assert diagnosis.finding == "OPEN"
    assert diagnosis.input_conditions == (SavedInputCondition("resident", "ENTAILED", "OPEN"),)
    assert not diagnosis.inconclusive_input_symbols


def test_saved_compound_guard_can_settle_a_query_without_a_decisive_single_input():
    guard = operation("and", RESIDENT, operation("not", SUSPENDED))
    rule = FormulaRule(
        rule_id="qualified_resident_route", assertion=operation("implies", guard, APPLY)
    )
    saved = formula(rule).model_copy(update={"outputs": ("may_apply",)})

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.finding == "OPEN"
    assert not diagnosis.input_conditions
    assert diagnosis.rule_conditions == (
        ConditionalFinding(rule.rule_id, guard, "ENTAILED", "OPEN"),
    )
    assert not diagnosis.inconclusive_rule_ids


def test_saved_compound_guard_preserves_repeated_numeric_operands():
    offset = Expr.ref("offset")
    squared = operation("mul", offset, offset)
    guard = operation("and", RESIDENT, operation("gt", squared, Expr.integer(1)))
    rule = FormulaRule(rule_id="offset_route", assertion=operation("implies", guard, APPLY))
    saved = formula(rule, premise=operation("eq", offset, Expr.integer(-2)))
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="offset", sort="Int", description="Signed offset"),
            ),
            "outputs": ("may_apply",),
        }
    )

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.rule_conditions == (
        ConditionalFinding(rule.rule_id, guard, "ENTAILED", "OPEN"),
    )


def test_saved_compound_guard_cannot_use_a_decision_output_as_an_input():
    guard = operation("and", RESIDENT, ASSESSMENT)
    rule = FormulaRule(rule_id="award_route", assertion=operation("implies", guard, APPLY))
    saved = formula(rule).model_copy(update={"outputs": ("may_apply", "receives_award")})

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.finding == "OPEN"
    assert not diagnosis.rule_conditions


def test_saved_compound_guard_already_fixed_by_the_premise_is_not_a_condition():
    guard = operation("and", RESIDENT, ADULT)
    rule = FormulaRule(
        rule_id="age_route",
        assertion=operation("implies", guard, operation("implies", APPLY, SUSPENDED)),
    )
    saved = formula(rule, premise=guard).model_copy(update={"outputs": ("may_apply",)})

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.finding == "OPEN"
    assert not diagnosis.rule_conditions


def test_saved_compound_guard_for_a_disconnected_output_is_not_a_query_condition():
    guard = operation("and", RESIDENT, ADULT)
    rule = FormulaRule(rule_id="award_route", assertion=operation("implies", guard, ASSESSMENT))
    saved = formula(rule).model_copy(update={"outputs": ("may_apply", "receives_award")})

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.query_completely_disconnected
    assert not diagnosis.rule_conditions


@pytest.mark.parametrize("definition_kind", ["left", "right", "one_way", "guarded", "decision"])
def test_saved_guard_expands_only_an_unconditional_definition_of_derived_state(definition_kind):
    below_threshold, turnover = Expr.ref("below_threshold"), Expr.ref("turnover")
    comparison = operation("lt", turnover, Expr.integer(83000))
    equivalence = operation("eq", below_threshold, comparison)
    if definition_kind == "right":
        definition = operation("eq", comparison, below_threshold)
    elif definition_kind == "one_way":
        definition = operation("implies", comparison, below_threshold)
    elif definition_kind == "guarded":
        definition = operation("implies", RESIDENT, equivalence)
    else:
        definition = equivalence

    guard = operation("and", RESIDENT, below_threshold)
    saved = formula(
        FormulaRule(rule_id="threshold", assertion=definition),
        FormulaRule(rule_id="eligibility_route", assertion=operation("implies", guard, APPLY)),
    )
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="turnover", sort="Int", description="Taxable turnover"),
                FormulaSymbol(
                    symbol_id="below_threshold",
                    role="decision" if definition_kind == "decision" else "derived",
                    description="Taxable turnover below the threshold",
                ),
            ),
            "outputs": ("may_apply",),
        }
    )

    diagnosis = diagnose_saved_query(saved)

    assert diagnosis.finding == "OPEN"
    assert not diagnosis.input_conditions
    assert not diagnosis.rule_conditions
    assert not diagnosis.inconclusive_defined_rule_ids
    if definition_kind in {"left", "right"}:
        assert diagnosis.defined_rule_conditions == (
            DefinedGuardFinding(
                "eligibility_route",
                guard,
                "ENTAILED",
                "OPEN",
                (GuardDefinition("below_threshold", "threshold", comparison),),
                ("resident", "turnover"),
            ),
        )
    else:
        assert not diagnosis.defined_rule_conditions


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


@pytest.mark.parametrize(
    ("arithmetic", "comparison", "threshold", "maximum"),
    [("mul", "gt", 1, 0), ("add", "ge", 4, 3)],
)
def test_reviewed_conditionals_keep_repeated_arithmetic_operands(
    arithmetic, comparison, threshold, maximum
):
    policy = f"Applicants may apply when {arithmetic}(offset, offset) {comparison} {threshold}."
    scenario = f"The offset is at most {maximum}."
    public = PUBLIC.model_copy(update={"policy_text": policy, "scenario": scenario})
    offset = Expr.ref("offset")
    condition = operation(
        comparison, operation(arithmetic, offset, offset), Expr.integer(threshold)
    )
    bound = operation("le", offset, Expr.integer(maximum))
    expectation = RuleExpectation(
        rule_id="offset_route",
        relation="sufficient",
        condition=condition,
        head=APPLY,
        evidence=(cite(policy, policy),),
        interpretation=policy,
    )
    observation = Observation(
        assertion=bound,
        evidence=(cite(scenario, scenario),),
        interpretation=scenario,
    )
    saved = formula(
        FormulaRule(rule_id="offset_route", assertion=operation("implies", condition, APPLY)),
        premise=bound,
    )
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="offset", sort="Int", description="Signed offset"),
            )
        }
    )

    result = check_semantics(
        public,
        saved,
        SemanticContract(question=TARGET, rules=(expectation,), observations=(observation,)),
    )

    assert result.reviewed_query_finding == "OPEN"
    (finding,) = result.reviewed_conditionals
    assert (finding.rule_id, finding.if_true, finding.if_false) == (
        "offset_route",
        "ENTAILED",
        "OPEN",
    )
    assert finding.condition in (condition, canonicalize_expr(condition))
    assert operation(arithmetic, offset, offset) in (
        finding.condition.left,
        finding.condition.right,
    )


def test_mismatched_rule_cannot_supply_conditionals():
    wrong = FormulaRule(rule_id="adult_requirement", assertion=operation("implies", ADULT, APPLY))
    result = check_semantics(
        PUBLIC, formula(wrong), SemanticContract(question=TARGET, rules=(requirement(),))
    )
    assert result.issues == (SemanticIssue("reversed_rule_direction", "adult_requirement"),)
    assert not result.reviewed_conditionals


def test_declared_decision_output_cannot_supply_conditional_support():
    text = "Award recipients may apply."
    public = PUBLIC.model_copy(update={"policy_text": text})
    review = RuleExpectation(
        rule_id="award_route",
        relation="sufficient",
        condition=ASSESSMENT,
        head=APPLY,
        evidence=(cite(text, text),),
        interpretation=text,
    )
    contract = SemanticContract(question=TARGET, rules=(review,))
    rule = FormulaRule(rule_id=review.rule_id, assertion=operation("implies", ASSESSMENT, APPLY))
    saved = formula(rule)
    assert check_semantics(public, saved, contract).reviewed_conditionals == (
        ConditionalFinding(review.rule_id, ASSESSMENT, "ENTAILED", "OPEN"),
    )
    marked_output = saved.model_copy(update={"outputs": ("receives_award",)})
    result = check_semantics(public, marked_output, contract)
    assert result.reviewed_query_finding == "OPEN"
    assert not result.reviewed_conditionals


@pytest.fixture
def numeric_definition():
    text = "An application meets the age criterion exactly when the applicant is at least 18."
    public = PUBLIC.model_copy(update={"policy_text": text})
    age = Expr.ref("age")
    threshold = operation("ge", age, Expr.integer(18))
    definition = RuleExpectation(
        rule_id="age_definition",
        relation="equivalent",
        condition=threshold,
        head=APPLY,
        evidence=(cite(text, text),),
        interpretation="The threshold defines the age criterion.",
    )
    fact = Observation(
        assertion=operation("eq", age, Expr.integer(17)),
        evidence=(cite(public.scenario, "I am 17 years old."),),
        interpretation="The applicant's age is 17.",
    )
    saved = formula(
        FormulaRule(rule_id=definition.rule_id, assertion=operation("eq", APPLY, threshold)),
        query=threshold,
        premise=fact.assertion,
    )
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="age", sort="Int", description="Age in years"),
            )
        }
    )
    return (
        public,
        saved,
        SemanticContract(question=TARGET, rules=(definition,), observations=(fact,)),
    )


@pytest.mark.parametrize("negative", (False, True))
def test_reviewed_definition_aligns_threshold_with_signed_target(numeric_definition, negative):
    public, saved, contract = numeric_definition
    if negative:
        saved = saved.model_copy(update={"query": operation("not", saved.query)})
        contract = contract.model_copy(
            update={"question": TARGET.model_copy(update={"polarity": "negative"})}
        )
    result = check_semantics(public, saved, contract, query_definition_rule_id="age_definition")
    assert not result.issues
    assert result.reviewed_supports_saved_answer
    assert result.reviewed_query_finding == ("ENTAILED" if negative else "REFUTED")
    flipped = saved.model_copy(update={"query": operation("not", saved.query)})
    result = check_semantics(public, flipped, contract, query_definition_rule_id="age_definition")
    assert result.issues == (SemanticIssue("query_polarity_mismatch", "may_apply"),)
    assert not result.reviewed_supports_saved_answer


def test_one_way_assertion_cannot_align_the_query(numeric_definition):
    public, saved, contract = numeric_definition
    one_way = saved.rules[0].model_copy(
        update={"assertion": operation("implies", saved.query, APPLY)}
    )
    result = check_semantics(
        public,
        saved.model_copy(update={"rules": (one_way,)}),
        contract,
        query_definition_rule_id="age_definition",
    )
    assert result.issues == (
        SemanticIssue("query_target_mismatch", "may_apply"),
        SemanticIssue("rule_assertion_mismatch", "age_definition"),
    )
    assert not result.reviewed_supports_saved_answer


def test_contract_and_checker_cannot_both_supply_definitions(numeric_definition):
    public, saved, contract = numeric_definition
    contract = contract.model_copy(update={"query_definition_rule_ids": ("age_definition",)})
    with pytest.raises(ValueError, match="either the contract or checker arguments"):
        check_semantics(public, saved, contract, query_definition_rule_id="age_definition")


def test_reviewed_branch_models_leave_an_unsupported_numeric_premise_open(numeric_definition):
    public, saved, contract = numeric_definition
    open_review = contract.model_copy(
        update={"observations": (), "query_definition_rule_ids": ("age_definition",)}
    )
    diagnosis = diagnose_reviewed_branches(public, saved, open_review)
    assert diagnosis.semantics.contract_query_finding == "REFUTED"
    assert diagnosis.semantics.reviewed_query_finding == diagnosis.witness_probe_finding == "OPEN"
    assert diagnosis.witnesses.yes["age"] >= 18
    assert diagnosis.witnesses.no["age"] < 18
    assert diagnosis.witnesses.differing_facts == ("age",)
    assert [
        (item.if_true, item.if_false) for item in diagnosis.semantics.reviewed_conditionals
    ] == [("ENTAILED", "REFUTED")]


def test_decisive_review_does_not_generate_countermodels(numeric_definition):
    public, saved, contract = numeric_definition
    bound = contract.model_copy(update={"query_definition_rule_ids": ("age_definition",)})
    diagnosis = diagnose_reviewed_branches(public, saved, bound)
    assert diagnosis.semantics.reviewed_query_finding == "REFUTED"
    assert diagnosis.witness_probe_finding is None
    assert diagnosis.witnesses is None


def test_an_unserializable_real_witness_preserves_the_open_finding():
    scenario = "The square of the measurement is 2."
    public = PUBLIC.model_copy(update={"scenario": scenario})
    measure = Expr.ref("measurement")
    square = operation("eq", operation("mul", measure, measure), Expr.integer(2))
    observation = Observation(
        assertion=square, evidence=(cite(scenario, scenario),), interpretation=scenario
    )
    saved = formula(premise=square)
    saved = saved.model_copy(
        update={
            "declarations": (
                *saved.declarations,
                FormulaSymbol(symbol_id="measurement", sort="Real", description="Measurement"),
            )
        }
    )
    diagnosis = diagnose_reviewed_branches(
        public, saved, SemanticContract(question=TARGET, observations=(observation,))
    )
    assert diagnosis.semantics.reviewed_query_finding == "OPEN"
    assert diagnosis.witness_probe_finding == "UNEXECUTABLE"
    assert diagnosis.witnesses is None


def test_same_fact_answers_cannot_disagree_on_a_reviewed_numeric_definition(numeric_definition):
    public, saved, contract = numeric_definition
    contract = contract.model_copy(
        update={"observations": (), "query_definition_rule_ids": ("age_definition",)}
    )
    result = check_same_fact_answers(public, saved, contract)
    assert result.semantics.reviewed_query_finding == "OPEN"
    assert result.opposite_answers == "impossible"
    assert "age" in result.shared_facts and "may_apply" not in result.shared_facts


def test_sufficient_rule_allows_ambiguity_under_one_shared_fact_assignment():
    saved = formula(
        FormulaRule(
            rule_id="resident_route",
            assertion=operation("implies", RESIDENT, APPLY, unless=(SUSPENDED,)),
        )
    )
    contract = SemanticContract(question=TARGET, rules=(route(),))
    result = check_same_fact_answers(PUBLIC, saved, contract)
    assert result.semantics.reviewed_query_finding == "OPEN"
    assert result.opposite_answers == "possible"
    assert {"resident", "suspended"} <= set(result.shared_facts)


def test_cited_primitive_fact_remains_shared_when_it_is_the_question():
    public = PUBLIC.model_copy(update={"question": "Am I a resident?"})
    question = TARGET.model_copy(
        update={
            "symbol_id": "resident",
            "action": "reside",
            "object": "the district",
            "level": "fact",
            "evidence": (cite(public.question, public.question),),
        }
    )
    result = check_same_fact_answers(
        public, formula(query=RESIDENT), SemanticContract(question=question)
    )
    assert result.semantics.reviewed_query_finding == "OPEN"
    assert result.opposite_answers == "impossible"
    assert "resident" in result.shared_facts


def test_both_answer_branches_keep_reviewed_observations_about_an_output():
    public = PUBLIC.model_copy(
        update={
            "policy_text": "All and only confirmed adults who live here may apply.",
            "scenario": "The agency confirmed my adult status.",
        }
    )
    criteria = operation("and", RESIDENT, ADULT)
    definition = RuleExpectation(
        rule_id="residency_definition",
        relation="equivalent",
        condition=criteria,
        head=APPLY,
        evidence=(cite(public.policy_text, public.policy_text),),
        interpretation=public.policy_text,
    )
    observed = Observation(
        assertion=ADULT,
        evidence=(cite(public.scenario, public.scenario),),
        interpretation=public.scenario,
    )
    saved = formula(
        FormulaRule(rule_id=definition.rule_id, assertion=operation("eq", APPLY, criteria)),
        premise=ADULT,
    ).model_copy(update={"outputs": ("adult",)})
    contract = SemanticContract(question=TARGET, rules=(definition,), observations=(observed,))
    result = check_same_fact_answers(public, saved, contract)
    assert result.semantics.reviewed_query_finding == "OPEN"
    assert result.opposite_answers == "impossible"
    assert "resident" in result.shared_facts and "adult" not in result.shared_facts


def test_matching_definition_does_not_reuse_a_coincidence_in_the_premise(numeric_definition):
    public, saved, contract = numeric_definition
    same_values = operation("and", saved.premise, operation("not", RESIDENT))
    result = check_semantics(
        public,
        saved.model_copy(update={"query": RESIDENT, "premise": same_values}),
        contract,
        query_definition_rule_id="age_definition",
    )
    assert result.issues == (SemanticIssue("query_target_mismatch", "may_apply"),)
    assert not result.reviewed_supports_saved_answer


def test_procedural_output_cannot_be_a_factual_definition(numeric_definition):
    public, saved, contract = numeric_definition
    definition = contract.rules[0].model_copy(update={"condition": ASSESSMENT})
    saved = saved.model_copy(update={"outputs": ("receives_award",)})
    with pytest.raises(ValueError, match="Query definition must use factual inputs"):
        check_semantics(
            public,
            saved,
            contract.model_copy(update={"rules": (definition,)}),
            query_definition_rule_id="age_definition",
        )


def test_a_scoped_equivalence_cannot_supply_a_global_query_definition(numeric_definition):
    public, saved, contract = numeric_definition
    scope = Guard(
        condition_id="local_scope",
        assertion=RESIDENT,
        evidence=contract.rules[0].evidence,
        interpretation="An example of a limited scope.",
    )
    definition = contract.rules[0].model_copy(update={"scope": (scope,)})
    with pytest.raises(ValueError, match="Query definition must be an unguarded equivalence"):
        check_semantics(
            public,
            saved,
            contract.model_copy(update={"rules": (definition,)}),
            query_definition_rule_id="age_definition",
        )


@pytest.fixture
def compound_question():
    public = PublicInput(
        policy_text="Residents may apply. Residents receive a place.",
        scenario="I live here.",
        question="May I apply and receive a place?",
    )
    targets = (
        TARGET.model_copy(update={"evidence": (cite(public.question, "May I apply"),)}),
        TARGET.model_copy(
            update={
                "symbol_id": "receives_award",
                "action": "receive a place",
                "level": "award",
                "evidence": (cite(public.question, "receive a place"),),
            }
        ),
    )
    question = CompoundQuestionExpectation(
        operator="and", components=targets, evidence=(cite(public.question, public.question),)
    )
    rules = tuple(
        RuleExpectation(
            rule_id=key,
            relation="sufficient",
            condition=RESIDENT,
            head=head,
            evidence=(cite(public.policy_text, quote),),
            interpretation=quote,
        )
        for key, head, quote in (
            ("apply", APPLY, "Residents may apply."),
            ("award", ASSESSMENT, "Residents receive a place."),
        )
    )
    resident = Observation(
        assertion=RESIDENT,
        evidence=(cite(public.scenario, "I live here."),),
        interpretation="Speaker is a resident.",
    )
    candidate = formula(
        *(
            FormulaRule(rule_id=r.rule_id, assertion=operation("implies", RESIDENT, r.head))
            for r in rules
        ),
        query=operation("and", APPLY, ASSESSMENT),
        premise=RESIDENT,
    )
    return (
        public,
        candidate,
        SemanticContract(question=question, rules=rules, observations=(resident,)),
    )


def test_compound_answer_requires_reviewed_support_for_both_conjuncts(compound_question):
    public, candidate, contract = compound_question
    partial = check_semantics(
        public, candidate, contract.model_copy(update={"rules": contract.rules[:1]})
    )
    assert not partial.issues
    assert partial.contract_query_finding == "ENTAILED" and partial.reviewed_query_finding == "OPEN"
    assert not partial.reviewed_supports_saved_answer
    complete = check_semantics(public, candidate, contract)
    assert complete.reviewed_query_finding == "ENTAILED"
    assert complete.reviewed_supports_saved_answer


def test_reviewed_failure_of_one_component_refutes_conjunction(compound_question):
    public, candidate, contract = compound_question
    text = "Residents do not receive a place."
    public = public.model_copy(update={"policy_text": text})
    negative = contract.rules[1].model_copy(
        update={"head": operation("not", ASSESSMENT), "evidence": (cite(text, text),)}
    )
    rule = FormulaRule(
        rule_id=negative.rule_id, assertion=operation("implies", RESIDENT, negative.head)
    )
    result = check_semantics(
        public,
        candidate.model_copy(update={"rules": (rule,)}),
        contract.model_copy(update={"rules": (negative,)}),
    )
    assert result.reviewed_query_finding == "REFUTED" and result.reviewed_supports_saved_answer


def test_rejects_replacing_a_conjunction_with_an_easier_query(compound_question):
    public, candidate, contract = compound_question
    for query in (APPLY, operation("or", APPLY, ASSESSMENT)):
        result = check_semantics(public, candidate.model_copy(update={"query": query}), contract)
        assert result.issues == (SemanticIssue("query_target_mismatch", "query"),)
        assert not result.reviewed_supports_saved_answer


def test_reviewed_disjunction_can_be_supported_by_a_single_component(compound_question):
    public, candidate, contract = compound_question
    wording = "May I apply or receive a place?"
    public = public.model_copy(update={"question": wording})
    components = tuple(
        part.model_copy(update={"evidence": (cite(wording, part.evidence[0].quote),)})
        for part in contract.question.components
    )
    question = contract.question.model_copy(
        update={"operator": "or", "components": components, "evidence": (cite(wording, wording),)}
    )
    result = check_semantics(
        public,
        candidate.model_copy(update={"query": operation("or", APPLY, ASSESSMENT)}),
        contract.model_copy(update={"question": question, "rules": contract.rules[:1]}),
    )
    assert result.reviewed_query_finding == "ENTAILED" and result.reviewed_supports_saved_answer


def test_compound_query_can_use_two_separately_reviewed_definitions(compound_question):
    public, candidate, contract = compound_question
    text = "Residence defines the right to apply. Adulthood defines award eligibility."
    public = public.model_copy(
        update={"policy_text": text, "scenario": "I live here. I am an adult."}
    )
    rules = tuple(
        r.model_copy(
            update={"relation": "equivalent", "condition": fact, "evidence": (cite(text, quote),)}
        )
        for r, fact, quote in zip(contract.rules, (RESIDENT, ADULT), text.split(". "), strict=True)
    )
    adult = Observation(
        assertion=ADULT,
        evidence=(cite(public.scenario, "I am an adult."),),
        interpretation="Speaker is an adult.",
    )
    contract = contract.model_copy(
        update={"rules": rules, "observations": (*contract.observations, adult)}
    )
    candidate = candidate.model_copy(
        update={
            "query": operation("and", RESIDENT, ADULT),
            "premise": operation("and", RESIDENT, ADULT),
            "rules": tuple(
                FormulaRule(rule_id=r.rule_id, assertion=operation("eq", r.condition, r.head))
                for r in rules
            ),
        }
    )
    result = check_semantics(
        public, candidate, contract, query_definition_rule_ids=("apply", "award")
    )
    assert result.reviewed_supports_saved_answer
    for query, definition_ids in ((candidate.query, ("apply",)), (RESIDENT, ("apply", "award"))):
        narrowed = check_semantics(
            public,
            candidate.model_copy(update={"query": query}),
            contract,
            query_definition_rule_ids=definition_ids,
        )
        assert narrowed.issues == (SemanticIssue("query_target_mismatch", "query"),)
        assert not narrowed.reviewed_supports_saved_answer
    with pytest.raises(ValueError, match="Select only one query definition per target"):
        check_semantics(public, candidate, contract, query_definition_rule_ids=("apply", "apply"))


def test_one_component_cannot_be_used_as_a_factual_definition_of_another(compound_question):
    public, candidate, contract = compound_question
    definition = contract.rules[0].model_copy(
        update={"condition": ASSESSMENT, "relation": "equivalent"}
    )
    with pytest.raises(ValueError, match="Query definition must use factual inputs"):
        check_semantics(
            public,
            candidate,
            contract.model_copy(update={"rules": (definition,)}),
            query_definition_rule_ids=("apply",),
        )


@pytest.mark.parametrize("polarity", ["positive", "negative"])
def test_quantity_threshold_preserves_the_whole_signed_target(polarity):
    public = PublicInput(
        policy_text="A grant lasts at most three years.",
        scenario="I am a student.",
        question="Can I receive a grant for at least five years?",
    )
    years = Expr.ref("grant_years")
    target = QuantityThreshold(
        symbol_id="grant_years",
        quantity="grant duration in years",
        operator="ge",
        bound=5,
        evidence=(cite(public.question, "at least five years"),),
    )
    question = TARGET.model_copy(
        update={
            "symbol_id": "receives_award",
            "action": "receive a grant",
            "object": "student grant",
            "level": "award",
            "evidence": (cite(public.question, "receive a grant"),),
            "threshold": target,
            "polarity": polarity,
        }
    )
    limit = operation("le", years, Expr.integer(3))
    rule = RuleExpectation(
        rule_id="maximum_duration",
        relation="necessary",
        condition=limit,
        head=ASSESSMENT,
        evidence=(cite(public.policy_text, public.policy_text),),
        interpretation=public.policy_text,
    )
    contract = SemanticContract(question=question, rules=(rule,))
    duration = operation("ge", years, Expr.integer(5))
    qualified = operation("and", ASSESSMENT, duration)
    if polarity == "negative":
        qualified = operation("not", qualified)
    candidate = formula(
        FormulaRule(rule_id=rule.rule_id, assertion=operation("implies", ASSESSMENT, limit)),
        query=qualified,
    )
    candidate = candidate.model_copy(
        update={
            "declarations": (
                *candidate.declarations,
                FormulaSymbol(symbol_id="grant_years", sort="Int", description="Years of grant"),
            )
        }
    )
    result = check_semantics(public, candidate, contract)
    assert result.reviewed_query_finding == ("REFUTED" if polarity == "positive" else "ENTAILED")
    assert result.reviewed_supports_saved_answer
    shorter_duration = operation("ge", years, Expr.integer(4))
    for query in (ASSESSMENT, duration, operation("and", ASSESSMENT, shorter_duration)):
        if polarity == "negative":
            query = operation("not", query)
        mismatch = check_semantics(public, candidate.model_copy(update={"query": query}), contract)
        assert mismatch.issues == (SemanticIssue("query_target_mismatch", "receives_award"),)
        assert not mismatch.reviewed_supports_saved_answer

    wrong_symbol = target.model_copy(update={"symbol_id": "resident"})
    invalid = contract.model_copy(
        update={"question": question.model_copy(update={"threshold": wrong_symbol})}
    )
    with pytest.raises(ValueError, match="declared numeric symbol"):
        check_semantics(public, candidate, invalid)
