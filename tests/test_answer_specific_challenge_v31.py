"""The atomic wire format derives links without changing materiality semantics."""

import copy
import json

import pytest

from bench import answer_specific_challenge_v31 as C
from bench import answer_specific_review_v3 as R

PUBLIC = {
    "id": "atomic-wire-control",
    "policy_text": "Members may apply. Approval needs a separate review.",
    "question": "May I apply?",
    "scenario": "I am a member.",
}


def raw(v):
    return json.dumps(v).encode()


def parents(answer="yes"):
    req = R.prepare_proposal(PUBLIC)

    def cite(source):
        return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)

    value = {
        "answer": answer,
        "interpretation": {
            "yes_means": "I am permitted to apply.",
            "answer_mode": "permission_to_apply",
            "quantifier": "individual",
            "time": "Now",
            "scope": "This member's application",
            "explicit_conditions": [],
            "evidence_ids": [cite("question")],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Members may apply.",
                "evidence_ids": [cite("policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": "I am a member.",
                "evidence_ids": [cite("scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "Membership permits application.",
        "uncertainties": [
            {
                "kind": "missing_fact",
                "description": "Ultimate approval is unknown.",
                "evidence_ids": [cite("policy_text")],
                "affected_ground_indices": [0],
            }
        ],
    }
    p = R.validate_proposal(req, raw(value))
    assert p["status"] == "valid"
    return req, p, C.prepare_challenge(req, p)


def assessment(req, effect="cannot_change_claim"):
    return {
        "effect": effect,
        "reason": "Approval is not the application permission being claimed.",
        "evidence_ids": [req["citation_catalog"][-1]["citation_id"]],
    }


def test_components_claims_and_blocker_ids_are_derived_from_one_uncertainty_key():
    _, p, req = parents()
    reply = {"uncertainty_assessments": {"u000": assessment(req)}}
    result = C.validate_challenge(req, raw(reply))
    assert result["status"] == "valid", result
    blocker = result["challenge"]["blocker_assessments"][0]
    assert blocker["source_id"] == "u000" and blocker["affected_component_ids"] == ["u000"]
    assert blocker["claim"] == req["claim_frame"]
    assert R.reduce_answer(p, result)["empirical_answer"] == "yes"
    schema = req["response_schema"]["properties"]["uncertainty_assessments"]
    assert schema["required"] == ["u000"] and not schema["additionalProperties"]


def test_duplicate_uncertainty_keys_cannot_hide_an_invalid_first_assessment():
    _, _, request = parents()
    valid = raw(assessment(request))
    ambiguous = b'{"uncertainty_assessments":{"u000":null,"u000":' + valid + b"}}"
    result = C.validate_challenge(request, ambiguous)
    assert result["status"] == "invalid"
    assert result["error"] == "duplicate JSON key"


@pytest.mark.parametrize("ids", [{}, {"u001": {}}, {"u000": {}, "u001": {}}])
def test_unknown_or_missing_uncertainty_ids_are_rejected(ids):
    _, _, req = parents()
    reply = {"uncertainty_assessments": {k: assessment(req) for k in ids}}
    assert C.validate_challenge(req, raw(reply))["status"] == "invalid"


def test_target_attachment_derives_target_judgment_without_duplicate_kind_gate():
    _, p, req = parents()
    issue = {
        "issue_id": "i1",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": ["target"],
        "reason": "The target is too narrow.",
        "evidence_ids": [req["citation_catalog"][0]["citation_id"]],
    }
    result = C.validate_challenge(
        req, raw({"issues": [issue], "uncertainty_assessments": {"u000": assessment(req)}})
    )
    assert result["status"] == "valid", result
    assert result["wire_challenge"]["issues"][0]["kind"] == "source_mismatch"
    assert R.reduce_answer(p, result)["primary_reason"] == "target_mismatch"


def test_concern_carries_materiality_once_and_decisive_source_gap_still_blocks():
    _, p, req = parents()
    effect = assessment(req, "decisive_source_gap")
    effect["unsupported_step"] = "The decisive member-to-permission premise lacks source support."
    issue = {
        "issue_id": "i1",
        "severity": "concern",
        "kind": "missing_support",
        "affected_component_ids": ["g000"],
        "reason": "Missing support.",
        "evidence_ids": effect["evidence_ids"],
        "materiality": effect,
    }
    reply = {"issues": [issue], "uncertainty_assessments": {"u000": assessment(req)}}
    result = C.validate_challenge(req, raw(reply))
    assert result["status"] == "valid", result
    assert R.reduce_answer(p, result)["primary_reason"] == "decisive_source_gap"
    del reply["issues"][0]["materiality"]
    assert C.validate_challenge(req, raw(reply))["status"] == "invalid"


def test_resealed_request_cannot_drop_required_source_uncertainty():
    _, _, req = parents()
    forged = copy.deepcopy(req)
    forged["required_uncertainty_ids"] = []
    forged = R.previous._seal({k: v for k, v in forged.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        C.verify_challenge_request(forged)


def test_unknown_remains_nonblocking_and_claim_truth_is_not_certified():
    _, p, req = parents()
    result = C.validate_challenge(
        req, raw({"uncertainty_assessments": {"u000": assessment(req, "unknown")}})
    )
    assert result["status"] == "valid", result
    decision = R.reduce_answer(p, result)
    assert decision["empirical_answer"] == "yes"
    assert not decision["semantic_truth_verified"] and not decision["formal_evidence_qualified"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Will the group participate as part of any evaluation?", C.CONDITIONAL_PROTOCOL),
        ("May I apply if the office reopens?", C.CONDITIONAL_PROTOCOL),
        ("Was the appointment made in February?", C.PROTOCOL),
        ("Will the government provide the requested details?", C.PROTOCOL),
    ],
)
def test_optional_condition_protocol_selection_uses_only_literal_question(question, expected):
    assert C.protocol_for_question(question) == expected


@pytest.mark.parametrize("protocol", [C.CONDITIONAL_PROTOCOL, C.SHAPE_PROTOCOL])
def test_opt_in_protocols_keep_the_parent_and_atomic_schema_bound(protocol):
    proposal_request, proposal, original = parents()
    request = C.prepare_challenge(proposal_request, proposal, protocol=protocol)
    assert {key for key in original if original[key] != request[key]} == {
        "prompt",
        "protocol",
        "request_sha256",
    }
    result = C.validate_challenge(
        request, raw({"uncertainty_assessments": {"u000": assessment(request)}})
    )
    assert result["request_sha256"] == request["request_sha256"]
    assert R.reduce_answer(proposal, result)["empirical_answer"] == "yes"

    swapped = {key: value for key, value in request.items() if key != "request_sha256"}
    swapped["prompt"] = original["prompt"]
    with pytest.raises(ValueError, match="reconstruction"):
        C.verify_challenge_request(R.previous._seal(swapped))


def test_negative_support_review_requires_a_frozen_no_and_preserves_the_atomic_contract():
    proposal_request, yes, _ = parents()
    with pytest.raises(ValueError, match="requires a NO"):
        C.prepare_challenge(proposal_request, yes, protocol=C.NEGATIVE_SUPPORT_PROTOCOL)

    proposal_request, no, ordinary = parents("no")
    focused = C.prepare_challenge(proposal_request, no, protocol=C.NEGATIVE_SUPPORT_PROTOCOL)
    assert {key for key in ordinary if ordinary[key] != focused[key]} == {
        "prompt",
        "protocol",
        "request_sha256",
    }
    result = C.validate_challenge(
        focused, raw({"uncertainty_assessments": {"u000": assessment(focused)}})
    )
    assert result["status"] == "valid"
    assert R.reduce_answer(no, result)["empirical_answer"] == "no"

    swapped = {key: value for key, value in focused.items() if key != "request_sha256"}
    swapped["prompt"] = ordinary["prompt"]
    with pytest.raises(ValueError, match="reconstruction"):
        C.verify_challenge_request(R.previous._seal(swapped))
