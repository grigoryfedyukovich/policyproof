from dataclasses import replace
from hashlib import sha256

import pytest

from bench.portfolio_contract_formation import (
    CriteriaProposal,
    ExclusionProposal,
    Fact,
    binding_errors,
)
from bench.portfolio_exclusion_scope import (
    Applicability,
    ExclusionScope,
    Measurement,
    ReviewedTarget,
    ScopedThreshold,
    check_criteria_scope,
    check_exclusion_scope,
)
from bench.portfolio_numeric_exclusion import ReviewedThreshold

RULE = "Route A serves applicants aged 13 or younger."
OTHER_RULE = "Route B requires applicants to be 16 or older."
INVENTORY = "Support is available only through route A or route B."
CASE = {
    "question": "Can I receive support?",
    "scenario": "I am 14 years old.",
    "policy": f"{INVENTORY} {RULE} {OTHER_RULE}",
}
TARGET = {
    "subject": "the applicant",
    "action": "receive support",
    "scope": "the archived programme",
    "modality": "actual_eligibility",
    "quantifier": "some route",
    "yes_means": "the applicant qualifies",
}


def exclusion(rule=RULE):
    return ExclusionProposal.model_validate(
        {
            "target": TARGET,
            "disposition": "excluded",
            "reason": "exclusion",
            "explanation": "The applicant fails an age requirement.",
            "blocker": {
                "requirement": rule,
                "policy_quote": rule,
                "materiality": "a mandatory age requirement",
                "fact": {"field": "scenario", "quote": CASE["scenario"]},
            },
            "limits": [],
        }
    )


def scope_for(proposal, packet=CASE):
    review = ReviewedTarget(
        packet["question"],
        packet["scenario"],
        proposal.target,
        "individual_eligibility",
        sha256(packet["policy"].encode()).hexdigest(),
    )
    age = Measurement("applicant", "age", "years", "at application")
    first = ScopedThreshold(
        ReviewedThreshold(RULE, "le", "", "I am ", " years old"),
        age,
        age,
        Applicability(RULE, None, "Policy limits entry to route A."),
        "The stated age limit is mandatory for route A.",
        "scenario",
        "A",
    )
    second = replace(
        first,
        threshold=ReviewedThreshold(OTHER_RULE, "ge", "", "I am ", " years old"),
        applies=Applicability(OTHER_RULE, None, "Policy limits entry to route B."),
        necessity="The stated age limit is mandatory for route B.",
        route="B",
    )
    return ExclusionScope(review, (first, second), ("A", "B"))


def test_route_failure_only_supports_its_declared_scope():
    proposal = exclusion()
    scope = scope_for(proposal)
    result = check_exclusion_scope([proposal], CASE, scope)
    assert (result.status, result.reason) == ("supported_blocker", "alternative_routes_open")
    assert not result.overall_exclusion
    assert result.blocked_routes == ("A",)
    assert result.open_routes == ("B",)
    assert result.blockers[0].comparison is not None


@pytest.mark.parametrize(
    ("basis", "overall"),
    [(None, False), ("There are many more routes.", False), (INVENTORY, True)],
)
def test_route_composition_needs_source_reviewed_exhaustiveness(basis, overall):
    proposal = exclusion()
    scope = replace(scope_for(proposal), exhaustive_policy_quote=basis)
    result = check_exclusion_scope([proposal, exclusion(OTHER_RULE)], CASE, scope)
    assert result.overall_exclusion == overall
    assert result.blocked_routes == ("A", "B")
    assert result.open_routes == ()
    assert result.reason == (
        "all_reviewed_routes_blocked" if overall else "route_inventory_not_exhaustive"
    )


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("applies", None, "branch_not_established"),
        ("necessity", None, "necessity_or_exception_unresolved"),
        ("case_measurement", Measurement("sibling", "age", "years", "now"), "wrong_measurement"),
        (
            "case_measurement",
            Measurement("applicant", "age", "years", "at decision"),
            "wrong_measurement",
        ),
    ],
)
def test_exact_quotes_alone_cannot_establish_scope(field, value, reason):
    proposal = exclusion()
    scope = scope_for(proposal)
    condition = replace(scope.thresholds[0], **{field: value})
    assert binding_errors(proposal, CASE, require_exclusion_fact=True) == ()
    result = check_exclusion_scope([proposal], CASE, replace(scope, thresholds=(condition,)))
    assert (result.status, result.reason) == ("semantic_review_needed", reason)
    assert not result.overall_exclusion


def test_satisfied_condition_refutes_blocker_without_certifying_eligibility():
    packet = CASE | {"scenario": "I am 13 years old."}
    proposal = exclusion()
    proposal.blocker.fact = Fact(field="scenario", quote=packet["scenario"])
    scope = scope_for(proposal, packet)
    result = check_exclusion_scope([proposal], packet, scope)
    assert (result.status, result.reason) == ("refuted_blocker", "checked_conditions_satisfied")
    assert not result.overall_exclusion
    assert check_exclusion_scope([proposal], packet, None).status == "out_of_scope"


def test_criteria_scope_requires_the_selected_branch_quotes():
    branch = "For a refusal, provide form A."
    other = "For nonresponse, provide form B."
    packet = {
        "question": "Which form is required?",
        "scenario": "The authority refused.",
        "policy": f"{branch} {other}",
    }
    case_fact = {"field": "scenario", "quote": packet["scenario"]}
    proposal = CriteriaProposal.model_validate(
        {
            "target": TARGET | {"modality": "other"},
            "disposition": "established",
            "reason": "criteria_stated",
            "explanation": "The authority refused.",
            "criteria": [{"criterion": "submit A", "policy_quote": branch}],
            "scope_facts": [
                {
                    "requirement": "refusal",
                    "materiality": "selects the appeal branch",
                    "status": "met",
                    "policy_quote": branch,
                    "fact": case_fact,
                }
            ],
            "limits": [],
        }
    )
    review = replace(scope_for(proposal, packet).reviewed, kind="criteria")
    applies = Applicability(branch, Fact.model_validate(case_fact), "Refusal selects form A.")
    seal = check_criteria_scope(proposal, packet, review, applies, (branch,))
    assert seal.status == "criteria_scope_established"
    proposal.criteria[0].policy_quote = other
    assert binding_errors(proposal, packet) == ()
    assert check_criteria_scope(proposal, packet, review, applies, (branch,)).reason == (
        "criteria_rule_unbound"
    )
    scope = replace(scope_for(proposal, packet), reviewed=review)
    assert check_exclusion_scope([exclusion()], packet, scope).reason == "criteria_target"
