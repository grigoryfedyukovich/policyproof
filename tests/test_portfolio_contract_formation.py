from copy import deepcopy

import pytest
from pydantic import ValidationError

from bench.portfolio_contract_formation import (
    ContractProposal,
    CriteriaProposal,
    ExclusionProposal,
    binding_errors,
    proposal_request,
)

PACKET = {
    "question": "Can I apply for education funding?",
    "scenario": "I live in Scotland.",
    "policy": (
        "Scotland residents can apply if they hold an approved offer. "
        "Eligibility does not guarantee a funding award."
    ),
    "published": "no",
}
PROPOSAL = {
    "target": {
        "subject": "this applicant",
        "action": "apply for education funding",
        "scope": "the archived scheme in Scotland",
        "modality": "availability",
        "quantifier": "one route",
        "yes_means": "a route to apply is available under the stated conditions",
    },
    "disposition": "qualified",
    "reason": "conditional_route",
    "explanation": "The route exists, but the offer requirement is unresolved.",
    "routes": [
        {
            "claim": "Scotland residents with an approved offer can apply",
            "effect": "resolves",
            "policy_quote": "Scotland residents can apply if they hold an approved offer.",
            "conditions": [
                {
                    "requirement": "lives in Scotland",
                    "materiality": "the route is open to Scotland residents",
                    "status": "met",
                    "policy_quote": "Scotland residents can apply",
                    "fact": {"field": "scenario", "quote": "I live in Scotland."},
                },
                {
                    "requirement": "approved offer",
                    "materiality": "the source makes the offer necessary",
                    "status": "unknown",
                    "policy_quote": "if they hold an approved offer",
                    "fact": None,
                },
            ],
        }
    ],
    "limits": [
        {
            "issue": "approval and application are separate",
            "policy_quote": "Eligibility does not guarantee a funding award.",
        }
    ],
}


def test_preserves_known_facts_and_unresolved_offer():
    assert binding_errors(ContractProposal.model_validate(PROPOSAL), PACKET) == ()
    request = proposal_request({"a": PACKET})
    assert b'"published"' not in request
    assert b"Eligibility does not guarantee a funding award." in request


def test_rejects_promotion_and_invented_fact():
    candidate = deepcopy(PROPOSAL)
    candidate.update(disposition="established", reason="settled")
    offer = candidate["routes"][0]["conditions"][1]
    assert binding_errors(ContractProposal.model_validate(candidate), PACKET) == (
        "no_resolving_route",
    )
    offer.update(status="met", fact={"field": "scenario", "quote": "I hold an approved offer."})
    assert binding_errors(ContractProposal.model_validate(candidate), PACKET) == (
        "routes[0].conditions[1].fact",
    )


def test_rejects_wrong_source_or_ambiguous_exact_quote():
    candidate = deepcopy(PROPOSAL)
    candidate["routes"][0]["policy_quote"] = "can apply"
    packet = PACKET | {"policy": PACKET["policy"] + " Residents can apply in writing."}
    assert binding_errors(ContractProposal.model_validate(candidate), packet) == (
        "routes[0].policy_quote",
    )
    candidate["routes"][0]["conditions"][0]["fact"]["field"] = "policy"
    with pytest.raises(ValidationError):
        ContractProposal.model_validate(candidate)


def test_criteria_can_be_known_when_applicability_is_unknown():
    packet = PACKET | {"question": "What are the requirements to apply for education funding?"}
    raw = {
        "target": PROPOSAL["target"]
        | {
            "action": "list the funding application requirements",
            "modality": "other",
            "yes_means": "the scheme states what is required to apply",
        },
        "disposition": "established",
        "reason": "criteria_stated",
        "explanation": "The source states the approved-offer requirement.",
        "criteria": [
            {"criterion": "approved offer", "policy_quote": "if they hold an approved offer"}
        ],
        "scope_facts": [deepcopy(PROPOSAL["routes"][0]["conditions"][0])],
        "limits": [],
    }
    assert binding_errors(CriteriaProposal.model_validate(raw), packet) == ()
    assert b"criteria_stated" in proposal_request({"a": packet}, allow_criteria=True)
    assert b"criteria_stated" not in proposal_request({"a": packet})
    raw["scope_facts"][0].update(status="unknown", fact=None)
    assert binding_errors(CriteriaProposal.model_validate(raw), packet) == ("scope_facts[0].fact",)
    raw["criteria"] = []
    with pytest.raises(ValidationError):
        CriteriaProposal.model_validate(raw)


AGE_FACT = "I am 17 years old."
AGE_RULE = "Applicants must be over 18."
AGE_PACKET = {
    "question": "Can I apply at my age?",
    "scenario": AGE_FACT,
    "policy": AGE_RULE,
}
EXCLUSION = {
    "target": PROPOSAL["target"] | {"scope": "age requirement to apply"},
    "disposition": "excluded",
    "reason": "exclusion",
    "explanation": "The applicant is below the required age.",
    "blocker": {
        "requirement": "age over 18",
        "policy_quote": AGE_RULE,
        "fact": {"field": "scenario", "quote": AGE_FACT},
        "materiality": "Age 17 fails the applicant-wide requirement.",
    },
    "limits": [],
}


@pytest.mark.parametrize(
    ("packet", "errors"),
    [
        (AGE_PACKET, ()),
        (AGE_PACKET | {"scenario": "I am 19 years old."}, ("blocker.fact",)),
        (AGE_PACKET | {"scenario": ""}, ("blocker.fact",)),
        (AGE_PACKET | {"scenario": f"{AGE_FACT} {AGE_FACT}"}, ("blocker.fact",)),
        (AGE_PACKET | {"question": AGE_FACT, "scenario": ""}, ("blocker.fact",)),
        (AGE_PACKET | {"policy": "Applicants must be over 16."}, ("blocker.policy_quote",)),
    ],
)
def test_exclusion_requires_both_bound_quotes(packet, errors):
    proposal = ExclusionProposal.model_validate(EXCLUSION)
    assert binding_errors(proposal, packet, require_exclusion_fact=True) == errors


def test_strict_exclusion_rejects_the_legacy_policy_only_form():
    raw = {key: value for key, value in EXCLUSION.items() if key != "blocker"} | {
        "routes": [],
        "limits": [{"issue": "age requirement", "policy_quote": AGE_RULE}],
    }
    legacy = ContractProposal.model_validate(raw)
    assert binding_errors(legacy, AGE_PACKET) == ()
    assert binding_errors(legacy, AGE_PACKET, require_exclusion_fact=True) == (
        "missing_bound_exclusion",
    )
    with pytest.raises(ValidationError):
        ExclusionProposal.model_validate(
            EXCLUSION | {"blocker": EXCLUSION["blocker"] | {"fact": None}}
        )
    original = proposal_request({"a": AGE_PACKET}, allow_criteria=True)
    strict = proposal_request({"a": AGE_PACKET}, allow_criteria=True, require_exclusion_fact=True)
    assert b"blocker: {requirement, policy_quote, fact, materiality}" in strict
    assert b"blocker: {requirement, policy_quote, fact, materiality}" not in original
    assert original.split(b"\nINPUT:\n")[1] == strict.split(b"\nINPUT:\n")[1]
