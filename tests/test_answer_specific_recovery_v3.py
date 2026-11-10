"""Bounded initial-abstention recovery controls; no model calls."""

import copy
import json

import pytest

from bench import answer_specific_recovery_v3 as A
from bench import answer_specific_review_v3 as R

PUBLIC = {
    "id": "recovery-control",
    "policy_text": "Members may apply for approval. Approval is granted only after a separate review.",
    "question": "Will my application be approved?",
    "scenario": "I am a member and have not yet received a review decision.",
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(req, source):
    return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)


def proposal(req, *, answer="abstain", mode="approved_outcome", conditions=()):
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The stated application will be approved.",
            "answer_mode": mode,
            "quantifier": "individual",
            "time": "For the current application.",
            "scope": "This applicant and this application.",
            "explicit_conditions": list(conditions),
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Approval follows a separate review rather than membership alone.",
                "evidence_ids": [cite(req, "policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": "No review decision has yet been received.",
                "evidence_ids": [cite(req, "scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1] if answer != "abstain" else [],
        "rationale": "The current source does not establish an approval outcome.",
        "uncertainties": [],
    }


def initial(req, *, mode="approved_outcome", conditions=()):
    result = R.validate_proposal(req, raw(proposal(req, mode=mode, conditions=conditions)))
    assert result["status"] == "valid", result
    return result


def recovery_value(
    req, *, answer="abstain", mode="approved_outcome", conditions=(), qualifications=()
):
    value = proposal(req, answer=answer, mode=mode, conditions=conditions)
    if answer != "abstain":
        value["decisive_ground_indices"] = [0, 1]
    return {"candidate": value, "qualifications": list(qualifications)}


def supported_review(bundle):
    return {"issues": [], "blocker_assessments": []}


def test_recovery_is_only_prepared_for_a_valid_initial_abstention():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    assert recovery["recovery_contract"] == {
        "candidate_calls": 1,
        "validation_calls_if_binary": 1,
        "maximum_additional_calls": 2,
        "retries": 0,
    }
    binary = R.validate_proposal(req, raw(proposal(req, answer="yes")))
    assert binary["status"] == "valid"
    with pytest.raises(ValueError, match="abstention"):
        A.prepare_recovery_request(req, binary)


def test_supported_same_claim_can_recover_after_one_independent_validation():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery, answer="no")))
    assert candidate["status"] == "valid", candidate
    bundle = A.prepare_validation_bundle(recovery, candidate)
    review = A.validate_recovery_review(recovery, candidate, bundle, raw(supported_review(bundle)))
    assert review["status"] == "valid", review
    decision = A.reduce_recovery(abstain, candidate, review)
    assert decision["final_answer"] == "no"
    assert decision["recovered"]
    assert decision["denominator_preserved"]
    assert decision["maximum_additional_calls"] == 2 and decision["retries"] == 0


def test_recovery_cannot_turn_approved_outcome_into_permission_to_apply():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    candidate = A.validate_recovery_candidate(
        recovery,
        raw(recovery_value(recovery, answer="yes", mode="permission_to_apply")),
    )
    assert candidate["status"] == "invalid"


def test_new_binary_condition_must_be_explicitly_bound_to_literal_question():
    req = R.prepare_proposal(PUBLIC)
    unresolved = initial(req, mode="unresolved")
    recovery = A.prepare_recovery_request(req, unresolved)
    condition = "if the separate review approves the application"
    no_qualification = A.validate_recovery_candidate(
        recovery,
        raw(
            recovery_value(
                recovery,
                answer="yes",
                mode="approved_outcome",
                conditions=[condition],
            )
        ),
    )
    assert no_qualification["status"] == "invalid"

    wrong_domain = {
        "kind": "literal_question_condition",
        "text": condition,
        "evidence_ids": [cite(recovery, "policy_text")],
    }
    invalid = A.validate_recovery_candidate(
        recovery,
        raw(
            recovery_value(
                recovery,
                answer="yes",
                mode="approved_outcome",
                conditions=[condition],
                qualifications=[wrong_domain],
            )
        ),
    )
    assert invalid["status"] == "invalid"


def test_candidate_abstention_stops_without_spending_validation_slot():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery)))
    assert candidate["status"] == "valid"
    with pytest.raises(ValueError, match="needs no validation"):
        A.prepare_validation_bundle(recovery, candidate)
    decision = A.reduce_recovery(abstain, candidate, None)
    assert decision["final_answer"] == "abstain"
    assert decision["primary_reason"] == "recovery_still_abstain"


def test_independent_target_concern_blocks_a_recovery_candidate():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery, answer="no")))
    bundle = A.prepare_validation_bundle(recovery, candidate)
    challenge = bundle["challenge_request"]
    issue = {
        "issue_id": "target1",
        "severity": "concern",
        "kind": "target_meaning",
        "affected_component_ids": ["target"],
        "reason": "The candidate may answer a different outcome proposition.",
        "evidence_ids": [cite(challenge, "question")],
    }
    blocker = {
        "blocker_id": "b000",
        "source_id": "target1",
        "affected_component_ids": ["target"],
        "claim": challenge["claim_frame"],
        "effect": "unknown",
        "reason": "Target alignment remains unresolved.",
        "evidence_ids": [cite(challenge, "question")],
        "unsupported_step": None,
        "defeating_completion": None,
    }
    validation = A.validate_recovery_review(
        recovery,
        candidate,
        bundle,
        raw({"issues": [issue], "blocker_assessments": [blocker]}),
    )
    assert validation["status"] == "valid", validation
    decision = A.reduce_recovery(abstain, candidate, validation)
    assert decision["final_answer"] == "abstain"
    assert decision["primary_reason"] == "recovery_not_validated"


def test_recovery_candidate_bytes_are_bound_and_not_silently_repaired():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    invalid_bytes = b'{"candidate":'
    candidate = A.validate_recovery_candidate(recovery, invalid_bytes)
    assert candidate["status"] == "invalid"
    decision = A.reduce_recovery(abstain, candidate, None)
    assert decision["final_answer"] == "abstain"
    assert decision["primary_reason"] == "recovery_candidate_invalid"


def test_validation_bundle_is_bound_to_exact_candidate_raw_hash():
    req = R.prepare_proposal(PUBLIC)
    abstain = initial(req)
    recovery = A.prepare_recovery_request(req, abstain)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery, answer="no")))
    bundle = A.prepare_validation_bundle(recovery, candidate)
    forged = copy.deepcopy(candidate)
    forged["raw_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="binding changed"):
        A.verify_validation_bundle(recovery, forged, bundle)


def test_resolved_recovery_cannot_invert_yes_proposition_with_same_frame():
    req = R.prepare_proposal(PUBLIC)
    recovery = A.prepare_recovery_request(req, initial(req))
    value = recovery_value(recovery, answer="yes")
    value["candidate"]["interpretation"]["yes_means"] = (
        "The stated application will not be approved."
    )
    result = A.validate_recovery_candidate(recovery, raw(value))
    assert result["status"] == "invalid"
    assert "literal YES" in result["error"]


def test_recovery_cannot_use_a_candidate_from_another_initial_response():
    req = R.prepare_proposal(PUBLIC)
    first = initial(req)
    recovery = A.prepare_recovery_request(req, first)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery, answer="no")))
    other_value = proposal(req)
    other_value["rationale"] = "A different first response to the same request."
    other = R.validate_proposal(req, raw(other_value))
    decision = A.reduce_recovery(other, candidate, None)
    assert decision["final_answer"] == "abstain"
    assert decision["primary_reason"] == "recovery_parent_mismatch"


def test_recovery_cannot_use_a_review_of_another_candidate():
    req = R.prepare_proposal(PUBLIC)
    first = initial(req)
    recovery = A.prepare_recovery_request(req, first)
    candidate = A.validate_recovery_candidate(recovery, raw(recovery_value(recovery, answer="no")))
    bundle = A.prepare_validation_bundle(recovery, candidate)
    review = A.validate_recovery_review(recovery, candidate, bundle, raw(supported_review(bundle)))
    value = recovery_value(recovery, answer="yes")
    other = A.validate_recovery_candidate(recovery, raw(value))
    decision = A.reduce_recovery(first, other, review)
    assert decision["final_answer"] == "abstain"
    assert decision["validation_decision"]["primary_reason"] == "review_parent_mismatch"
