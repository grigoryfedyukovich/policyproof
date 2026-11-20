"""Check the second clarification through the capture-bound public entry points."""

from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw

RULE = "A member with written authorization may reserve the room while the room is open."
FIRST = "Did you receive written reservation authorization?"
SECOND = "Is the room open for reservations now?"


def branch(value, answer, derivation):
    return {
        "value": value,
        "answer": answer,
        "derivation": derivation,
        "compatibility_reason": "The scenario leaves this fact open.",
    }


def action(request, question, completions):
    return {
        "primitive_question": question,
        "policy_clause": RULE,
        "reason": "The reported fact is required by the reservation rule.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
        "completions": completions,
    }


def resumed(request, answer):
    value = proposal(request, answer=answer)
    value["grounds"][0]["claim"] = RULE
    observations = [c for c in request["citation_catalog"] if "User’s answer" in c["quote"]]
    value["grounds"][1].update(
        claim=observations[-1]["quote"],
        evidence_ids=[c["citation_id"] for c in observations],
    )
    value["rationale"] = "The reported replies determine which prerequisites are satisfied."
    return raw(value)


def make_exchange(tmp_path, *, first_answer="yes", defect=None):
    request = qa.prepare_prediction(
        {**PUBLIC, "policy_text": RULE, "scenario": "I'm a member and requested authorization."},
        protocol=qa.PREDICTION_PROTOCOL_V10,
    )
    initial = proposal(request, answer="abstain")
    initial["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": "Written authorization is unreported.",
            "evidence_ids": [cite(request, "question")],
        }
    ]
    initial["fact_clarification"] = {
        **action(
            request,
            FIRST,
            [
                branch(True, "yes", "Authorization permits reservation."),
                branch(False, "no", "The required authorization is absent."),
            ],
        ),
        "uncertainty_index": 0,
    }
    initial_raw = raw(initial)
    receipt = capture(tmp_path, request, initial_raw)
    prediction = qa.validate_prediction(request, initial_raw, trusted_prediction_receipt=receipt)
    assert prediction["status"] == "valid"
    trusted = {"trusted_prediction_receipt": receipt}
    followup = qa.prepare_fact_followup(request, prediction, "yes", **trusted)
    followup_raw = resumed(followup, first_answer)
    first_capture = {
        **trusted,
        "followup_raw": followup_raw,
        "trusted_followup_receipt": capture(tmp_path, followup, followup_raw),
    }
    review_request = qa.prepare_fact_scope_review(
        request, prediction, "yes", **first_capture, allow_second_fact=True
    )
    assert review_request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V3
    review = scope_reply(review_request)
    review["yes_branch"]["support"] = review["followup"]["support"] = "insufficient"
    review["next_fact"] = action(
        review_request,
        SECOND,
        [
            branch(True, "yes", "The room is open and written authorization is reported."),
            branch(False, "no", "The room is closed, so reservation is unavailable."),
        ],
    )
    if defect == "duplicate":
        review["next_fact"]["primitive_question"] = FIRST
    elif defect == "scope":
        review["no_branch"]["target_alignment"] = "changed"
    elif defect == "quote":
        review["next_fact"]["policy_clause"] = "The operator guarantees every reservation."
    elif defect == "same_outcome":
        review["next_fact"]["completions"][1]["answer"] = "yes"
    elif defect == "unneeded":
        review["yes_branch"]["support"] = review["followup"]["support"] = "sufficient"
    elif defect == "no_question":
        review.pop("next_fact")
    Draft202012Validator(review_request["response_schema"]).validate(review)
    review_raw = raw(review)
    return qa.FirstFactExchange(
        request,
        prediction,
        "yes",
        **first_capture,
        scope_review_raw=review_raw,
        trusted_scope_review_receipt=capture(tmp_path, review_request, review_raw),
    )


def first_outcome(exchange):
    return qa.reduce_fact_followup(
        exchange.request,
        exchange.prediction,
        exchange.reply,
        trusted_prediction_receipt=exchange.trusted_prediction_receipt,
        followup_raw=exchange.followup_raw,
        trusted_followup_receipt=exchange.trusted_followup_receipt,
        scope_review_raw=exchange.scope_review_raw,
        trusted_scope_review_receipt=exchange.trusted_scope_review_receipt,
        allow_second_fact=True,
    )


@pytest.mark.parametrize("reply", ["yes", "no"])
def test_second_answer_has_two_bound_replies_and_final_review(tmp_path, reply):
    exchange = make_exchange(tmp_path)
    assert first_outcome(exchange) == {
        "answer": "abstain",
        "reason": "second_fact_clarification_required",
        "fact_clarification": {"question": SECOND, "answers": ["yes", "no", "unknown"]},
    }
    second = qa.prepare_second_fact_followup(exchange, reply)
    assert second["public"]["question"] == exchange.request["public"]["question"]
    assert second["public"]["policy_text"] == RULE
    assert second["source_snapshot_identity"] == exchange.request["source_snapshot_identity"]
    assert f"Clarification: “{FIRST}” User’s answer: yes." in second["public"]["scenario"]
    assert second["public"]["scenario"].endswith(
        f"Clarification: “{SECOND}” User’s answer: {reply}."
    )
    encoded = resumed(second, reply)
    trusted = {
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, second, encoded),
    }
    assert qa.reduce_second_fact_followup(exchange, reply, **trusted) == {
        "answer": "abstain",
        "reason": "followup_scope_review_missing",
    }
    review_request = qa.prepare_second_fact_scope_review(exchange, reply, **trusted)
    assert review_request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL
    assert review_request["previous_scope_review"] == exchange.trusted_scope_review_receipt
    assert f"Clarification: “{FIRST}” User’s answer: yes." in review_request["public"]["scenario"]
    review_raw = raw(scope_reply(review_request))
    review_receipt = capture(tmp_path, review_request, review_raw)
    assert qa.reduce_second_fact_followup(
        exchange,
        reply,
        **trusted,
        scope_review_raw=review_raw,
        trusted_scope_review_receipt=review_receipt,
    ) == {"answer": reply, "reason": "fact_clarified"}
    with pytest.raises(ValueError, match="does not bind"):
        qa.reduce_second_fact_followup(exchange, "no" if reply == "yes" else "yes", **trusted)
    with pytest.raises(ValueError, match="does not bind"):
        qa.prepare_second_fact_followup(replace(exchange, reply="no"), reply)


def test_initial_abstention_can_identify_one_more_fact_and_unknown_stops(tmp_path):
    exchange = make_exchange(tmp_path, first_answer="abstain")
    assert first_outcome(exchange)["reason"] == "second_fact_clarification_required"
    assert qa.prepare_second_fact_followup(exchange, "unknown") is None
    assert qa.reduce_second_fact_followup(exchange, "unknown") == {
        "answer": "abstain",
        "reason": "fact_unresolved",
    }


@pytest.mark.parametrize(
    ("defect", "reason"),
    [
        ("duplicate", "followup_scope_review_invalid"),
        ("quote", "followup_scope_review_invalid"),
        ("same_outcome", "followup_scope_review_invalid"),
        ("scope", "followup_scope_unconfirmed"),
        ("unneeded", "fact_clarified"),
        ("no_question", "followup_support_unconfirmed"),
    ],
)
def test_second_question_needs_one_grounded_remaining_dependency(tmp_path, defect, reason):
    exchange = make_exchange(tmp_path, defect=defect)
    assert first_outcome(exchange)["reason"] == reason
    with pytest.raises(ValueError, match="requires a reviewed additional factual clarification"):
        qa.prepare_second_fact_followup(exchange, "yes")


def test_final_review_cannot_request_a_third_fact(tmp_path):
    exchange = make_exchange(tmp_path)
    second = qa.prepare_second_fact_followup(exchange, "yes")
    encoded = resumed(second, "yes")
    trusted = {
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, second, encoded),
    }
    review_request = qa.prepare_second_fact_scope_review(exchange, "yes", **trusted)
    review = scope_reply(review_request)
    review["next_fact"] = {}
    review_raw = raw(review)
    assert qa.reduce_second_fact_followup(
        exchange,
        "yes",
        **trusted,
        scope_review_raw=review_raw,
        trusted_scope_review_receipt=capture(tmp_path, review_request, review_raw),
    ) == {"answer": "abstain", "reason": "followup_scope_review_invalid"}
