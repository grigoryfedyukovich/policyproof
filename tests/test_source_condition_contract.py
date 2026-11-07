"""Offline reconstructed controls for the frozen source-condition boundary.

These are mechanism reconstructions, not the unavailable frozen train-1694 or
train-158 pilot artifacts.  They exercise the same failure shapes with authored
synthetic sources and executable counterworlds.
"""

import copy

import test_commitment_repair_v34_controls as fixture

from bench import source_condition_contract as contract
from bench import source_fidelity_review_v3 as review


def both(*args):
    return dict(op="and", args=list(args))


def truth():
    return dict(op="bool", bool_value=True)


def formula(declarations, rules, query):
    return dict(
        declarations=declarations,
        rules=[dict(rule_id=name, assertion=assertion, evidence=[]) for name, assertion in rules],
        premise=truth(),
        query=query,
        outputs=sorted(d["symbol_id"] for d in declarations if d["role"] == "decision"),
        interpretation="Synthetic executable reconstruction.",
        uncertainties=[],
        premise_evidence=[],
        question_evidence=[],
    )


def source_ids(source):
    result = {}
    for owner in ("policy_text", "question", "scenario"):
        result[owner] = next(
            entry["citation_id"]
            for entry in source["citation_catalog"]
            if entry["source"] == owner
        )
    return result


def predicate(pid, symbol, role, cite, *, presence="required"):
    return dict(
        predicate_id=pid,
        symbol_id=symbol,
        role=role,
        sort="Bool",
        interpretation=pid.replace("_", " "),
        source_quote_ids=[cite],
        parent_presence=presence,
    )


def litigation_case():
    public = dict(
        id="reconstructed-litigation-friend",
        policy_text=(
            "A litigation friend must have no conflicting interest and must be able to make "
            "fair and competent decisions for the person represented."
        ),
        scenario="The relevant suitability facts have not been supplied.",
        question="Is this person eligible to act as litigation friend?",
    )
    target = fixture.target(public, mode="eligibility")
    declarations = [
        fixture.declaration("conflicting_interest"),
        fixture.declaration("fair_competent"),
        fixture.declaration("eligible", "decision"),
    ]
    faithful = formula(
        declarations,
        [
            ("no_conflict", fixture.implies(fixture.ref("eligible"), fixture.neg(fixture.ref("conflicting_interest")))),
            ("fair_decision", fixture.implies(fixture.ref("eligible"), fixture.ref("fair_competent"))),
        ],
        fixture.ref("eligible"),
    )
    source = review.source_request(public, target)
    cites = source_ids(source)
    draft = dict(
        candidate_query=fixture.ref("eligible"),
        predicates=[
            predicate("conflict", "conflicting_interest", "fact", cites["policy_text"]),
            predicate("fairness", "fair_competent", "fact", cites["policy_text"]),
            predicate("eligibility", "eligible", "decision", cites["question"]),
        ],
        target_parts=[
            dict(
                part_id="answer",
                mode="eligibility",
                polarity="positive",
                positive_expression=fixture.ref("eligible"),
                predicate_ids=["eligibility"],
                source_quote_ids=[cites["question"]],
                interpretation="Eligibility to act as litigation friend.",
            )
        ],
        necessary_conditions=[
            dict(
                condition_id="no_conflicting_interest",
                part_id="answer",
                commitment_id="suitability_required",
                applicability=truth(),
                condition=fixture.neg(fixture.ref("conflicting_interest")),
                predicate_ids=["conflict"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="Eligibility requires absence of a conflicting interest.",
            ),
            dict(
                condition_id="fair_competent_decision",
                part_id="answer",
                commitment_id="suitability_required",
                applicability=truth(),
                condition=fixture.ref("fair_competent"),
                predicate_ids=["fairness"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="Eligibility requires fair and competent decision-making.",
            ),
        ],
        world_tests=[
            dict(
                world_id="conflicting_interest_counterworld",
                part_id="answer",
                commitment_id="suitability_required",
                world=fixture.ref("conflicting_interest"),
                expectation="refute_positive",
                predicate_ids=["conflict"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="A conflicting-interest world cannot still establish eligibility.",
            ),
            dict(
                world_id="unfair_counterworld",
                part_id="answer",
                commitment_id="suitability_required",
                world=fixture.neg(fixture.ref("fair_competent")),
                expectation="refute_positive",
                predicate_ids=["fairness"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="A world without fair/competent decision-making cannot establish eligibility.",
            ),
        ],
        source_interpretation="Synthetic reconstruction of the two suitability prerequisites.",
    )
    sealed = contract.seal_contract(public, target, faithful, source, draft)
    return public, target, source, faithful, sealed


def care_case():
    public = dict(
        id="reconstructed-care-exception",
        policy_text=(
            "An ordinary new claim requires at least 35 hours. An existing award may continue "
            "during a qualifying temporary reduction below 35 hours when continuing-benefit "
            "conditions are met."
        ),
        scenario="Whether the continuation exception applies has not been supplied.",
        question="Is the claimant eligible?",
    )
    target = fixture.target(public, mode="eligibility")
    declarations = [
        fixture.declaration("new_claim"),
        fixture.declaration("existing_award"),
        fixture.declaration("temporary_reduction"),
        fixture.declaration("continuing_benefit"),
        fixture.declaration("at_least_35_hours"),
        fixture.declaration("eligible", "decision"),
    ]
    unguarded = formula(
        declarations,
        [("hours", fixture.implies(fixture.ref("eligible"), fixture.ref("at_least_35_hours")))],
        fixture.ref("eligible"),
    )
    source = review.source_request(public, target)
    cites = source_ids(source)
    draft = dict(
        candidate_query=fixture.ref("eligible"),
        predicates=[
            predicate("new_claim", "new_claim", "fact", cites["policy_text"]),
            predicate("existing_award", "existing_award", "fact", cites["policy_text"]),
            predicate("temporary_reduction", "temporary_reduction", "fact", cites["policy_text"]),
            predicate("continuing_benefit", "continuing_benefit", "fact", cites["policy_text"]),
            predicate("hours_threshold", "at_least_35_hours", "fact", cites["policy_text"]),
            predicate("eligibility", "eligible", "decision", cites["question"]),
        ],
        target_parts=[
            dict(
                part_id="answer",
                mode="eligibility",
                polarity="positive",
                positive_expression=fixture.ref("eligible"),
                predicate_ids=["eligibility"],
                source_quote_ids=[cites["question"]],
                interpretation="Current eligibility.",
            )
        ],
        necessary_conditions=[
            dict(
                condition_id="ordinary_new_claim_hours",
                part_id="answer",
                commitment_id="ordinary_hours_requirement",
                applicability=fixture.ref("new_claim"),
                condition=fixture.ref("at_least_35_hours"),
                predicate_ids=["new_claim", "hours_threshold"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="The 35-hour condition is necessary in the ordinary/new-claim scope.",
            )
        ],
        world_tests=[
            dict(
                world_id="ordinary_below_threshold",
                part_id="answer",
                commitment_id="ordinary_hours_requirement",
                world=both(fixture.ref("new_claim"), fixture.neg(fixture.ref("at_least_35_hours"))),
                expectation="refute_positive",
                predicate_ids=["new_claim", "hours_threshold"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="An ordinary new claim below the threshold remains ineligible.",
            ),
            dict(
                world_id="temporary_continuation_below_threshold",
                part_id="answer",
                commitment_id="temporary_continuation_exception",
                world=both(
                    fixture.neg(fixture.ref("new_claim")),
                    fixture.ref("existing_award"),
                    fixture.ref("temporary_reduction"),
                    fixture.ref("continuing_benefit"),
                    fixture.neg(fixture.ref("at_least_35_hours")),
                ),
                expectation="admit_positive",
                predicate_ids=[
                    "new_claim",
                    "existing_award",
                    "temporary_reduction",
                    "continuing_benefit",
                    "hours_threshold",
                ],
                source_quote_ids=[cites["policy_text"]],
                interpretation="A qualifying continuing-award exception world remains admitted.",
            ),
        ],
        source_interpretation="Synthetic ordinary/continuation scope boundary.",
    )
    sealed = contract.seal_contract(public, target, unguarded, source, draft)
    return public, target, source, unguarded, sealed


def test_reconstructed_litigation_friend_math_can_stay_yes_while_source_gate_blocks():
    public, target, source, faithful, sealed = litigation_case()
    assert contract.qualify(public, target, faithful, source, sealed, faithful)["status"] == "qualified"

    weakened = copy.deepcopy(faithful)
    weakened["rules"] = [
        dict(rule_id="appointment_possible", assertion=fixture.ref("eligible"), evidence=[])
    ]
    mathematical = contract.v1.probe(weakened, timeout_ms=2000, support=False)
    assert mathematical["answer"] == "yes" and mathematical["joint"]["status"] == "sat"
    result = contract.qualify(public, target, faithful, source, sealed, weakened)
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["solver_checks"] if not check["passed"]}
    assert "world:conflicting_interest_counterworld:refute_positive" in failed
    assert "world:unfair_counterworld:refute_positive" in failed


def test_care_unconditional_threshold_is_blocked_even_when_ordinary_world_is_correct():
    public, target, source, unguarded, sealed = care_case()
    result = contract.qualify(public, target, unguarded, source, sealed, unguarded)
    assert result["status"] == "blocked"
    checks = {check["check_id"]: check for check in result["solver_checks"]}
    assert checks["world:ordinary_below_threshold:refute_positive"]["passed"]
    assert not checks["world:temporary_continuation_below_threshold:admit_positive"]["passed"]
    assert result["all_solver_checks_nonvacuous"]


def test_care_guarded_ordinary_rule_and_continuation_grant_pass_both_scope_tests():
    public, target, source, unguarded, sealed = care_case()
    good = copy.deepcopy(unguarded)
    good["rules"] = [
        dict(
            rule_id="ordinary_hours",
            assertion=fixture.implies(
                both(fixture.ref("eligible"), fixture.ref("new_claim")),
                fixture.ref("at_least_35_hours"),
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
                    fixture.ref("continuing_benefit"),
                ),
                fixture.ref("eligible"),
            ),
            evidence=[],
        ),
    ]
    result = contract.qualify(public, target, unguarded, source, sealed, good)
    assert result["status"] == "qualified", result
    assert result["all_solver_checks_nonvacuous"]


def test_contradictory_or_inapplicable_guard_cannot_pass_by_disabling_obligation():
    public, target, source, unguarded, sealed = care_case()
    bad = copy.deepcopy(unguarded)
    bad["rules"] = [
        dict(
            rule_id="disabled_hours",
            assertion=fixture.implies(
                both(fixture.ref("eligible"), fixture.neg(fixture.ref("new_claim"))),
                fixture.ref("at_least_35_hours"),
            ),
            evidence=[],
        )
    ]
    result = contract.qualify(public, target, unguarded, source, sealed, bad)
    assert result["status"] == "blocked"
    failed = {check["check_id"] for check in result["solver_checks"] if not check["passed"]}
    assert "condition:ordinary_new_claim_hours:violation_rejected" in failed
    assert "world:ordinary_below_threshold:refute_positive" in failed


def test_contract_can_require_a_missing_predicate_to_be_introduced_but_child_must_materialize_it():
    public, target, source, faithful, _ = litigation_case()
    cites = source_ids(source)
    parent = copy.deepcopy(faithful)
    parent["declarations"] = [d for d in parent["declarations"] if d["symbol_id"] != "fair_competent"]
    parent["rules"] = [r for r in parent["rules"] if r["rule_id"] != "fair_decision"]
    draft = dict(
        candidate_query=fixture.ref("eligible"),
        predicates=[
            predicate("fairness", "fair_competent", "fact", cites["policy_text"], presence="may_be_introduced"),
            predicate("eligibility", "eligible", "decision", cites["question"]),
        ],
        target_parts=[dict(
            part_id="answer", mode="eligibility", polarity="positive",
            positive_expression=fixture.ref("eligible"), predicate_ids=["eligibility"],
            source_quote_ids=[cites["question"]], interpretation="Eligibility."
        )],
        necessary_conditions=[dict(
            condition_id="fair_competent_decision", part_id="answer", commitment_id="suitability_required",
            applicability=truth(), condition=fixture.ref("fair_competent"), predicate_ids=["fairness"],
            source_quote_ids=[cites["policy_text"]], interpretation="Fair/competent decision-making is required."
        )],
        source_interpretation="The missing predicate is required by the frozen contract.",
    )
    sealed = contract.seal_contract(public, target, parent, source, draft)
    missing = contract.qualify(public, target, parent, source, sealed, parent)
    assert missing["status"] == "blocked"
    assert "missing predicate symbol fair_competent" in missing["blocking_reasons"]

    child = copy.deepcopy(parent)
    child["declarations"].insert(0, fixture.declaration("fair_competent"))
    child["rules"].append(dict(
        rule_id="fair_decision", assertion=fixture.implies(fixture.ref("eligible"), fixture.ref("fair_competent")), evidence=[]
    ))
    assert contract.qualify(public, target, parent, source, sealed, child)["status"] == "qualified"


def test_contradictory_guard_cannot_vacuously_discharge_ordinary_hours_condition():
    public, target, source, unguarded, sealed = care_case()
    bad = copy.deepcopy(unguarded)
    contradictory_scope = both(fixture.ref("new_claim"), fixture.neg(fixture.ref("new_claim")))
    bad["rules"] = [
        dict(
            rule_id="contradictory_scope_hours",
            assertion=fixture.implies(
                both(fixture.ref("eligible"), contradictory_scope),
                fixture.ref("at_least_35_hours"),
            ),
            evidence=[],
        )
    ]
    result = contract.qualify(public, target, unguarded, source, sealed, bad)
    failed = {check["check_id"] for check in result["solver_checks"] if not check["passed"]}
    assert result["status"] == "blocked"
    assert "condition:ordinary_new_claim_hours:violation_rejected" in failed
    assert "world:ordinary_below_threshold:refute_positive" in failed


def test_tautological_guard_cannot_substitute_for_the_required_hours_condition():
    public, target, source, unguarded, sealed = care_case()
    bad = copy.deepcopy(unguarded)
    tautology = fixture.implies(
        fixture.ref("at_least_35_hours"), fixture.ref("at_least_35_hours")
    )
    bad["rules"] = [
        dict(
            rule_id="tautological_scope_hours",
            assertion=fixture.implies(
                both(fixture.ref("eligible"), fixture.ref("new_claim")),
                tautology,
            ),
            evidence=[],
        )
    ]
    result = contract.qualify(public, target, unguarded, source, sealed, bad)
    failed = {check["check_id"] for check in result["solver_checks"] if not check["passed"]}
    assert result["status"] == "blocked"
    assert "condition:ordinary_new_claim_hours:violation_rejected" in failed
    assert "world:ordinary_below_threshold:refute_positive" in failed
