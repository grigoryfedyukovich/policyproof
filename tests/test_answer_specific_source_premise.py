"""Structural premise checks and native admission on fixed source packets."""

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_premise as premise
from bench.answer_specific_source_audit import SourceReviewCapture
from tests.test_answer_specific_review_v3 import cite, proposal_value

PUBLIC = {
    "id": "c-" + "1" * 24,
    "question": "Can I reserve the room at the club?",
    "scenario": "I joined the club last month.",
    "policy_text": "Members can reserve a room once they pay the deposit.",
}


def packet():
    request = premise.prepare_request(PUBLIC)
    scope = {
        "reason": "The deposit controls permission under the cited rule.",
        "context_evidence_ids": [cite(request, "question"), cite(request, "scenario")],
        "policy_evidence_ids": [cite(request, "policy_text")],
    }
    reply = {
        **scope,
        "answer": "abstain",
        "yes_means": "The questioner can now reserve a room at the club.",
        "question_excerpt": "Can I reserve the room at the club?",
        "premises": [
            {
                "statement": "The member paid the deposit.",
                "origin": "unreported",
                "context_quote": "I joined the club last month.",
                "context_evidence_ids": [cite(request, "scenario")],
            }
        ],
        "comparison": {
            **scope,
            "kind": "missing_case_fact",
            "premise_index": 0,
            "policy_clause": PUBLIC["policy_text"],
            "branches": [
                {**scope, "condition": "The deposit was paid.", "outcome": "yes"},
                {**scope, "condition": "The deposit was unpaid.", "outcome": "no"},
            ],
        },
    }
    return request, reply


def capture(request, reply):
    wire, raw = io._canonical(request), io._canonical(reply)
    return SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))


def test_material_dependency_admits_a_whole_question_hold():
    request, reply = packet()
    first = capture(request, reply)
    assert (
        native._validated_answer(
            request, first.raw_reply, first.trusted_receipt, first.request_bytes
        )
        == "abstain"
    )
    premise.verify_request(request)
    v3_request = v3.prepare_proposal({**PUBLIC, "id": "c-" + "2" * 24})
    proposal = capture(v3_request, proposal_value(v3_request))
    result = premise.compare_captured_proposal(proposal, first)
    assert result["proposal_answer"] == "yes"
    assert result["source_review"]["answer"] == "abstain"
    same_case_id = v3.prepare_proposal(PUBLIC)
    with pytest.raises(ValueError, match="exact original proposal"):
        premise.compare_captured_proposal(
            capture(same_case_id, proposal_value(same_case_id)), first
        )


@pytest.mark.parametrize("defect", ["reported", "out_of_range", "quote", "clause", "binary"])
def test_invalid_materiality_claims_fail_native_admission(defect):
    request, reply = packet()
    if defect == "reported":
        reply["premises"][0]["origin"] = "reported"
    if defect == "out_of_range":
        reply["comparison"]["premise_index"] = 1
    if defect == "quote":
        reply["premises"][0]["context_quote"] = "I paid the deposit."
    if defect == "clause":
        reply["comparison"]["policy_clause"] = "Membership waives the deposit."
    if defect == "binary":
        reply["answer"] = "yes"
    first = capture(request, reply)
    with pytest.raises(ValueError):
        native._validated_answer(
            request, first.raw_reply, first.trusted_receipt, first.request_bytes
        )


def test_unknown_premise_does_not_withhold_an_invariant_binary():
    request, reply = packet()
    reply["answer"] = "no"
    reply["comparison"]["branches"][0]["outcome"] = "no"
    assert premise.validate_reply(request, io._canonical(reply)).answer == "no"
