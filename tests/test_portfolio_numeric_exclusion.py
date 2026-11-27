from dataclasses import replace
from decimal import Decimal
from hashlib import sha256

import pytest

from bench.portfolio_contract_formation import ExclusionProposal, binding_errors
from bench.portfolio_numeric_exclusion import (
    ReviewedNumericExclusion,
    ReviewedThreshold,
    check_numeric_exclusion,
)

POLICY = "You must weigh 120kg or less and have a waist of 110cm or less."
QUESTION = "Do I meet the requirements to volunteer?"
TARGET = {
    "subject": "the applicant",
    "action": "qualify as a volunteer",
    "scope": "current eligibility under the guide",
    "modality": "actual_eligibility",
    "quantifier": "this person",
    "yes_means": "the applicant meets the requirements",
}


def exclusion(scenario, rule=POLICY):
    return ExclusionProposal.model_validate(
        {
            "target": TARGET,
            "disposition": "excluded",
            "reason": "exclusion",
            "explanation": "The applicant exceeds a mandatory limit.",
            "blocker": {
                "requirement": "fall within the mandatory limits",
                "policy_quote": rule,
                "fact": {"field": "scenario", "quote": scenario},
                "materiality": "Each limit applies to every eligible applicant.",
            },
            "limits": [],
        }
    )


def review_for(proposal, policy=POLICY):
    return ReviewedNumericExclusion(
        QUESTION,
        "I weigh 145kg and my waist is 130cm.",
        proposal.target,
        sha256(policy.encode()).hexdigest(),
        "scenario",
        (
            ReviewedThreshold("weigh 120kg or less", "le", "kg", "I weigh ", " and"),
            ReviewedThreshold("waist of 110cm or less", "le", "cm", "my waist is ", "."),
        ),
    )


@pytest.mark.parametrize(
    ("weight", "waist", "errors"),
    [
        ("145", "130", ()),
        ("115", "130", ()),
        ("145", "100", ()),
        ("115", "100", ("numeric_requirements_met",)),
        ("120", "110", ("numeric_requirements_met",)),
        ("120.01", "110", ()),
    ],
)
def test_recomputes_compound_exclusion_when_quotes_are_updated(weight, waist, errors):
    scenario = f"I weigh {weight}kg and my waist is {waist}cm."
    packet = {"question": QUESTION, "scenario": scenario, "policy": POLICY}
    proposal = exclusion(scenario)
    assert binding_errors(proposal, packet, require_exclusion_fact=True) == ()
    check = check_numeric_exclusion(proposal, packet, review_for(proposal))
    assert check.errors == errors
    assert [row.observed for row in check.comparisons] == [Decimal(weight), Decimal(waist)]


def test_requires_case_context_and_rejects_policy_or_target_substitution():
    scenario = "I weigh 145kg and my waist is 130cm."
    packet = {"question": QUESTION, "scenario": scenario, "policy": POLICY}
    proposal = exclusion(scenario)
    review = review_for(proposal)
    partial = exclusion("45kg")
    assert check_numeric_exclusion(partial, packet, review).errors == (
        "missing_bound_numeric_comparison",
    )
    assert check_numeric_exclusion(
        proposal, packet | {"policy": POLICY + " Another rule follows."}, review
    ).errors == ("reviewed_policy_mismatch",)
    assert check_numeric_exclusion(
        proposal, packet | {"question": "May I attend a fitness test?"}, review
    ).errors == ("reviewed_case_mismatch",)
    assert check_numeric_exclusion(
        proposal, packet | {"scenario": scenario + " I received a waiver."}, review
    ).errors == ("reviewed_case_mismatch",)
    changed = proposal.model_copy(
        update={"target": proposal.target.model_copy(update={"scope": "fitness test only"})}
    )
    assert check_numeric_exclusion(changed, packet, review).errors == ("reviewed_target_mismatch",)


@pytest.mark.parametrize(("age", "errors"), [("18", ()), ("19", ("numeric_requirements_met",))])
def test_strict_age_comparison_with_sentence_punctuation(age, errors):
    policy = "Applicants must be over 18."
    scenario = f"I am {age} years old."
    proposal = exclusion(scenario, policy)
    packet = {"question": QUESTION, "scenario": scenario, "policy": policy}
    review = replace(
        review_for(proposal, policy),
        scenario="I am 17 years old.",
        requirements=(ReviewedThreshold(policy, "gt", "", "I am ", " years old"),),
    )
    assert check_numeric_exclusion(proposal, packet, review).errors == errors
