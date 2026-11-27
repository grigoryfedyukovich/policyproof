from copy import deepcopy

import pytest
from pydantic import ValidationError

from bench.portfolio_contract_formation import (
    ContractProposal,
    CriteriaProposal,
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
