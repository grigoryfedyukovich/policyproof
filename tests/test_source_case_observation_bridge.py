"""Conditional structured-input decisions, using the native observation gate."""

import copy

import pytest
from app.translation import source_case_proof as cases
from test_source_case_proof import reviewed_setup, setup

from bench import source_case_observation_bridge as bridge


@pytest.mark.parametrize(
    "facts,answer",
    [
        ({"active": True, "guests": 1, "available": True}, "yes"),
        ({"available": False}, "no"),
        ({"active": True, "guests": 1}, "abstain"),
        ({"active": False, "guests": 1, "available": True}, "abstain"),
    ],
)
def test_structured_decisions_require_both_source_and_native_observation_qualification(
    facts, answer
):
    evidence, child, envelope, review = setup()
    proof = cases.prove_case(evidence, child, envelope, facts, raw_review=review)
    decision = bridge.qualify_structured_case(
        evidence,
        child,
        envelope,
        proof,
        cases.native.canonical_bytes(facts),
        case_id="structured_control",
        quantifier="individual",
        raw_source_review=review,
    )
    assert decision["observation_qualification"]["status"] == "qualified"
    assert decision["answer"] == answer and decision["release_authority"] == (answer != "abstain")
    assert decision["unresolved_gap_ids"] == ["month_gap"]
    assert not decision["natural_language_grounding_authorized"]
    bridge.verify_decision(evidence, child, envelope, decision, raw_source_review=review)


def test_observation_success_cannot_override_a_missing_source_review():
    evidence, child, envelope, _ = setup()
    proof = cases.prove_case(evidence, child, envelope, {"available": False})
    decision = bridge.qualify_structured_case(
        evidence,
        child,
        envelope,
        proof,
        b'{"available":false}',
        case_id="unreviewed",
        quantifier="individual",
    )
    assert decision["observation_qualification"]["status"] == "qualified"
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize(
    "scenario",
    [
        b"approximately 30 hours",
        b'{"available":true}',
        b'{"available":0}',
        b'{"month_scope":false}',
    ],
)
def test_structured_interface_rejects_english_drift_types_and_policy_values(scenario):
    evidence, child, envelope, review = setup()
    proof = cases.prove_case(evidence, child, envelope, {"available": False}, raw_review=review)
    with pytest.raises(ValueError):
        bridge.qualify_structured_case(
            evidence,
            child,
            envelope,
            proof,
            scenario,
            case_id="invalid",
            quantifier="individual",
            raw_source_review=review,
        )


def test_rehashed_changed_decision_cannot_pass_full_qualification_replay():
    evidence, child, envelope, review = setup()
    proof = cases.prove_case(evidence, child, envelope, {"available": False}, raw_review=review)
    decision = bridge.qualify_structured_case(
        evidence,
        child,
        envelope,
        proof,
        b'{"available":false}',
        case_id="tamper",
        quantifier="individual",
        raw_source_review=review,
    )
    forged = copy.deepcopy(decision)
    forged["answer"] = "yes"
    forged["sha256"] = cases.native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(cases.native.Error, match="decision_replay"):
        bridge.verify_decision(evidence, child, envelope, forged, raw_source_review=review)


@pytest.mark.parametrize(
    "facts,answer",
    [
        ({"active": True, "guests": 1, "available": True}, "yes"),
        ({"available": False}, "no"),
        ({"active": True, "guests": 1}, "abstain"),
    ],
)
def test_normally_reviewed_inventory_uses_same_structured_observation_gate(facts, answer):
    context, envelope, review = reviewed_setup()
    proof = cases.prove_reviewed_case(
        context, envelope, facts, raw_effect_review=review
    )
    decision = bridge.qualify_reviewed_structured_case(
        context,
        envelope,
        proof,
        cases.native.canonical_bytes(facts),
        case_id="reviewed_control",
        quantifier="individual",
        raw_effect_review=review,
    )
    assert decision["protocol"] == "structured-source-case-decision-v2"
    assert decision["source_context_sha256"] == cases.reviewed_context_sha256(context)
    assert decision["raw_source_review_sha256"] == cases.native.v2.bytes_digest(
        context.raw_review_response
    )
    assert decision["observation_qualification"]["status"] == "qualified"
    assert decision["answer"] == answer
    assert decision["release_authority"] == (answer != "abstain")
    bridge.verify_reviewed_decision(
        context, envelope, decision, raw_effect_review=review
    )


def test_reviewed_structured_gate_cannot_override_unbounded_source_effect():
    context, envelope, review = reviewed_setup("unknown")
    facts = {"available": False}
    proof = cases.prove_reviewed_case(
        context, envelope, facts, raw_effect_review=review
    )
    decision = bridge.qualify_reviewed_structured_case(
        context,
        envelope,
        proof,
        cases.native.canonical_bytes(facts),
        case_id="reviewed_unbounded",
        quantifier="individual",
        raw_effect_review=review,
    )
    assert decision["observation_qualification"]["status"] == "qualified"
    assert decision["answer"] == "abstain" and not decision["release_authority"]
