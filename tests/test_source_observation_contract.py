"""Separate source-owned observation checks for the V4.1 release boundary."""

import copy

import pytest
import test_commitment_repair_v34_controls as fixture

from bench import source_condition_contract as conditions
from bench import source_fidelity_review_v3 as review
from bench import source_observation_contract as observations


def both(*args):
    return {"op": "and", "args": list(args)}


def truth():
    return {"op": "bool", "bool_value": True}


def care_case():
    public = dict(
        id="care-observation-control",
        policy_text=(
            "For an ordinary new claim, eligibility requires at least 35 hours of care.\n"
            "For an existing award during a qualifying temporary reduction, eligibility may "
            "continue while the qualifying disability benefit continues, even below 35 hours."
        ),
        scenario=(
            "I currently receive the disability benefit and currently provide approximately "
            "30 hours of care per week."
        ),
        question="Am I eligible under the care-hours rule?",
    )
    target = fixture.target(public, mode="eligibility")
    source = review.source_request(public, target)
    cite = {
        source_name: next(
            item["citation_id"] for item in source["citation_catalog"] if item["source"] == source_name
        )
        for source_name in ("policy_text", "scenario", "question")
    }

    declarations = [
        fixture.declaration("at_least_35"),
        fixture.declaration("new_claim"),
        fixture.declaration("existing_award"),
        fixture.declaration("temporary_reduction"),
        fixture.declaration("current_benefit_receipt"),
        fixture.declaration("qualifying_component"),
        fixture.declaration("continuing_benefit"),
        fixture.declaration("eligible", role="decision"),
    ]
    parent = dict(
        declarations=declarations,
        rules=[
            dict(
                rule_id="ordinary_hours",
                assertion=fixture.implies(
                    both(fixture.ref("eligible"), fixture.ref("new_claim")),
                    fixture.ref("at_least_35"),
                ),
                evidence=[],
            ),
            dict(
                rule_id="continuation",
                assertion=fixture.implies(
                    both(
                        fixture.neg(fixture.ref("new_claim")),
                        fixture.ref("existing_award"),
                        fixture.ref("temporary_reduction"),
                        fixture.ref("qualifying_component"),
                        fixture.ref("continuing_benefit"),
                    ),
                    fixture.ref("eligible"),
                ),
                evidence=[],
            ),
        ],
        premise=truth(),
        query=fixture.ref("eligible"),
        outputs=["eligible"],
        interpretation=public["question"],
        premise_evidence=[],
        question_evidence=[],
        uncertainties=[],
    )

    def predicate(pid, symbol, role="fact", source_name="policy_text"):
        return dict(
            predicate_id=pid,
            symbol_id=symbol,
            role=role,
            sort="Bool",
            interpretation=pid.replace("_", " "),
            source_quote_ids=[cite[source_name]],
        )

    rule_draft = dict(
        candidate_query=fixture.ref("eligible"),
        predicates=[
            predicate("hours_threshold", "at_least_35"),
            predicate("new_claim", "new_claim"),
            predicate("existing_award", "existing_award"),
            predicate("temporary_reduction", "temporary_reduction"),
            predicate("qualifying_component", "qualifying_component"),
            predicate("continuing_benefit", "continuing_benefit"),
            predicate("eligibility", "eligible", role="decision", source_name="question"),
        ],
        target_parts=[
            dict(
                part_id="answer",
                mode="eligibility",
                polarity="positive",
                positive_expression=fixture.ref("eligible"),
                predicate_ids=["eligibility"],
                source_quote_ids=[cite["question"]],
                interpretation="Current eligibility.",
            )
        ],
        necessary_conditions=[
            dict(
                condition_id="ordinary_new_claim_hours",
                part_id="answer",
                commitment_id="ordinary_hours_requirement",
                applicability=fixture.ref("new_claim"),
                condition=fixture.ref("at_least_35"),
                predicate_ids=["new_claim", "hours_threshold"],
                source_quote_ids=[cite["policy_text"]],
                interpretation="Ordinary new claims require the threshold.",
            )
        ],
        world_tests=[
            dict(
                world_id="ordinary_below_threshold",
                part_id="answer",
                commitment_id="ordinary_hours_requirement",
                world=both(fixture.ref("new_claim"), fixture.neg(fixture.ref("at_least_35"))),
                expectation="refute_positive",
                predicate_ids=["new_claim", "hours_threshold"],
                source_quote_ids=[cite["policy_text"]],
                interpretation="An ordinary below-threshold new claim remains refuted.",
            ),
            dict(
                world_id="temporary_continuation_below_threshold",
                part_id="answer",
                commitment_id="temporary_continuation_exception",
                world=both(
                    fixture.neg(fixture.ref("new_claim")),
                    fixture.ref("existing_award"),
                    fixture.ref("temporary_reduction"),
                    fixture.ref("qualifying_component"),
                    fixture.ref("continuing_benefit"),
                    fixture.neg(fixture.ref("at_least_35")),
                ),
                expectation="admit_positive",
                predicate_ids=[
                    "new_claim",
                    "existing_award",
                    "temporary_reduction",
                    "qualifying_component",
                    "continuing_benefit",
                    "hours_threshold",
                ],
                source_quote_ids=[cite["policy_text"]],
                interpretation="The qualifying continuation exception remains admitted.",
            ),
        ],
        source_interpretation="Synthetic care rule-scope boundary.",
    )
    source_contract = conditions.seal_contract(public, target, parent, source, rule_draft)

    observation_draft = dict(
        predicates=[
            predicate("hours_threshold", "at_least_35", source_name="scenario"),
            predicate("new_claim", "new_claim", source_name="scenario"),
            predicate("existing_award", "existing_award", source_name="scenario"),
            predicate("temporary_reduction", "temporary_reduction", source_name="scenario"),
            predicate(
                "current_benefit_receipt", "current_benefit_receipt", source_name="scenario"
            ),
            predicate("qualifying_component", "qualifying_component", source_name="scenario"),
            predicate("continuing_benefit", "continuing_benefit", source_name="scenario"),
        ],
        observation_checks=[
            dict(
                check_id="approximate_hours_threshold",
                expression=fixture.ref("at_least_35"),
                expectation="undetermined",
                predicate_ids=["hours_threshold"],
                source_quote_ids=[cite["scenario"]],
                interpretation="Approximately 30 hours without an error bound fixes neither side.",
            ),
            dict(
                check_id="new_claim_status",
                expression=fixture.ref("new_claim"),
                expectation="undetermined",
                predicate_ids=["new_claim"],
                source_quote_ids=[cite["scenario"]],
                interpretation="The scenario does not say this is a new claim.",
            ),
            dict(
                check_id="existing_award_status",
                expression=fixture.ref("existing_award"),
                expectation="undetermined",
                predicate_ids=["existing_award"],
                source_quote_ids=[cite["scenario"]],
                interpretation="Current benefit receipt does not itself establish an existing award.",
            ),
            dict(
                check_id="temporary_reduction_status",
                expression=fixture.ref("temporary_reduction"),
                expectation="undetermined",
                predicate_ids=["temporary_reduction"],
                source_quote_ids=[cite["scenario"]],
                interpretation="No temporary reduction is reported.",
            ),
            dict(
                check_id="current_benefit_receipt",
                expression=fixture.ref("current_benefit_receipt"),
                expectation="entailed",
                predicate_ids=["current_benefit_receipt"],
                source_quote_ids=[cite["scenario"]],
                interpretation="The scenario expressly reports current receipt.",
            ),
            dict(
                check_id="qualifying_component_status",
                expression=fixture.ref("qualifying_component"),
                expectation="undetermined",
                predicate_ids=["qualifying_component"],
                source_quote_ids=[cite["scenario"]],
                interpretation="Current receipt does not establish a qualifying component.",
            ),
            dict(
                check_id="future_continuation",
                expression=fixture.ref("continuing_benefit"),
                expectation="undetermined",
                predicate_ids=["continuing_benefit"],
                source_quote_ids=[cite["scenario"]],
                interpretation="Current receipt does not establish future continuation.",
            ),
        ],
        required_uncertainties=[
            dict(
                check_id="hours_threshold_unknown",
                predicate_ids=["hours_threshold"],
                missingness="not_supplied",
                source_quote_ids=[cite["scenario"]],
                interpretation="The exact threshold side remains a primitive unknown.",
            )
        ],
        source_interpretation="Synthetic care observation boundary.",
    )
    observation_contract = observations.seal_contract(
        public, target, parent, source, observation_draft
    )
    return public, target, source, parent, source_contract, observation_contract


def current_receipt(public):
    return dict(
        origin="external_fact",
        assertion=fixture.ref("current_benefit_receipt"),
        evidence=[fixture.quote("scenario", public["scenario"])],
        interpretation="The scenario expressly reports current disability-benefit receipt.",
    )


def hours_unknown(public):
    return dict(
        kind="primitive_fact",
        uncertainty_id="actual_care_hours_threshold_unknown",
        issue="The approximate report does not fix whether care is at least 35 hours.",
        affected_symbol_ids=["at_least_35"],
        missingness="not_supplied",
        context=[fixture.quote("scenario", public["scenario"])],
        policy_context=[fixture.quote("policy_text", public["policy_text"])],
    )


def test_scope_contract_can_pass_while_retained_approximation_hardening_is_blocked():
    public, target, source, parent, source_contract, observation_contract = care_case()
    assert conditions.qualify(public, target, parent, source, source_contract, parent)[
        "status"
    ] == "qualified"
    hardened = [
        current_receipt(public),
        dict(
            origin="external_fact",
            assertion=fixture.neg(fixture.ref("at_least_35")),
            evidence=[fixture.quote("scenario", public["scenario"])],
            interpretation="Approximately 30 is treated as definitely below 35.",
        ),
    ]
    result = observations.qualify(
        public,
        target,
        parent,
        source,
        observation_contract,
        parent,
        hardened,
        [hours_unknown(public)],
    )
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["checks"] if not check["passed"]}
    assert "observation:approximate_hours_threshold:positive_possible" in failed


def test_corrected_care_observations_keep_hours_and_statuses_unknown_but_current_receipt_explicit():
    public, target, source, parent, source_contract, observation_contract = care_case()
    rule_result = conditions.qualify(public, target, parent, source, source_contract, parent)
    observation_result = observations.qualify(
        public,
        target,
        parent,
        source,
        observation_contract,
        parent,
        [current_receipt(public)],
        [hours_unknown(public)],
    )
    assert rule_result["status"] == "qualified"
    assert observation_result["status"] == "qualified", observation_result
    assert observation_result["all_solver_checks_nonvacuous"]


def test_native_observation_projection_matches_authored_fact_without_mutation():
    public, target, source, parent, _, sealed = care_case()
    authored = current_receipt(public)
    projected = {key: value for key, value in authored.items() if key != "origin"}
    before = copy.deepcopy(projected)
    ledger = [hours_unknown(public)]
    expected = observations.qualify(
        public, target, parent, source, sealed, parent, [authored], ledger
    )
    actual = observations.qualify(
        public, target, parent, source, sealed, parent, [projected], ledger
    )
    assert actual["status"] == "qualified", actual
    assert actual == expected
    assert projected == before


@pytest.mark.parametrize("origin", ["reported_belief", "policy_conclusion", None])
def test_explicit_non_fact_origin_cannot_be_read_as_native_projection(origin):
    public, target, source, parent, _, sealed = care_case()
    fact = current_receipt(public)
    fact["origin"] = origin
    result = observations.qualify(
        public, target, parent, source, sealed, parent, [fact], [hours_unknown(public)]
    )
    assert result["status"] == "blocked"
    assert any("input validation failed" in reason for reason in result["blocking_reasons"])


def test_invented_claim_or_temporary_reduction_status_is_blocked_independently():
    public, target, source, parent, _, observation_contract = care_case()
    invented = [
        current_receipt(public),
        dict(
            origin="external_fact",
            assertion=fixture.ref("new_claim"),
            evidence=[fixture.quote("scenario", public["scenario"])],
            interpretation="Invented claim status.",
        ),
        dict(
            origin="external_fact",
            assertion=fixture.ref("temporary_reduction"),
            evidence=[fixture.quote("scenario", public["scenario"])],
            interpretation="Invented temporary-reduction status.",
        ),
    ]
    result = observations.qualify(
        public,
        target,
        parent,
        source,
        observation_contract,
        parent,
        invented,
        [hours_unknown(public)],
    )
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["checks"] if not check["passed"]}
    assert "observation:new_claim_status:negative_possible" in failed
    assert "observation:temporary_reduction_status:negative_possible" in failed


def test_current_receipt_does_not_satisfy_future_continuation_check():
    public, target, source, parent, _, observation_contract = care_case()
    future = copy.deepcopy(current_receipt(public))
    future["assertion"] = fixture.ref("continuing_benefit")
    future["interpretation"] = "Current receipt is incorrectly promoted to future continuation."
    result = observations.qualify(
        public,
        target,
        parent,
        source,
        observation_contract,
        parent,
        [current_receipt(public), future],
        [hours_unknown(public)],
    )
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["checks"] if not check["passed"]}
    assert "observation:future_continuation:negative_possible" in failed


def test_current_receipt_does_not_establish_a_qualifying_component():
    public, target, source, parent, _, observation_contract = care_case()
    qualifying = copy.deepcopy(current_receipt(public))
    qualifying["assertion"] = fixture.ref("qualifying_component")
    qualifying["interpretation"] = (
        "Current receipt is incorrectly promoted to a qualifying benefit component."
    )
    result = observations.qualify(
        public,
        target,
        parent,
        source,
        observation_contract,
        parent,
        [current_receipt(public), qualifying],
        [hours_unknown(public)],
    )
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["checks"] if not check["passed"]}
    assert "observation:qualifying_component_status:negative_possible" in failed
