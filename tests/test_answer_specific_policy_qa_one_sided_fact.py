"""One decisive reply can settle a case with multiple missing facts."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_provisional_fact import with_review
from tests.test_answer_specific_policy_qa_second_fact import FIRST, branch
from tests.test_answer_specific_policy_qa_unknown_fact import resume
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw


def one_sided_prediction(decisive):
    policy = (
        "Members may reserve the room only with written authorization, a deposit, and a valid badge."
        if decisive == "no"
        else "Members may reserve the room with written authorization, a deposit, or a valid badge."
    )
    request = qa.prepare_prediction(
        {**PUBLIC, "policy_text": policy, "scenario": "I am a member reserving this room today."},
        protocol=qa.PREDICTION_PROTOCOL_V14,
    )
    body = proposal(request, answer="abstain")
    body["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": description,
            "evidence_ids": [cite(request, "question")],
        }
        for description in ("Written authorization.", "Paid deposit.", "Valid badge.")
    ]
    value = decisive == "yes"
    body["one_sided_fact_clarification"] = {
        "primitive_question": FIRST,
        "uncertainty_index": 0,
        "policy_clause": policy,
        "reason": "One value of the authorization fact settles this reservation.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
        "completions": [
            branch(value, decisive, "The authorization condition settles this reservation."),
            branch(not value, "unresolved", "Deposit and badge status remain material."),
        ],
    }
    return request, body


def one_sided_inputs(tmp_path, decisive="no"):
    request, body = one_sided_prediction(decisive)
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **trusted)
    assert prediction["status"] == "valid", prediction.get("error")
    return (request, prediction, decisive), trusted


def one_sided_review(tmp_path, decisive="no"):
    args, trusted = one_sided_inputs(tmp_path, decisive)
    followup = qa.prepare_fact_followup(*args, **trusted)
    trusted.update(resume(followup, tmp_path, decisive))
    request = qa.prepare_fact_scope_review(*args, **trusted)
    assert request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V8
    review = scope_reply(request)
    review["independence"] = dict(review["followup"])
    review["clarification"]["support"] = "insufficient"
    other = "yes_branch" if decisive == "no" else "no_branch"
    review[other]["support"] = "insufficient"
    Draft202012Validator(request["response_schema"]).validate(review)
    return args, trusted, request, review


@pytest.mark.parametrize("decisive", ["yes", "no"])
def test_only_the_decisive_reply_enters_the_reviewed_release_path(tmp_path, decisive):
    args, trusted, request, review = one_sided_review(tmp_path, decisive)
    initial, prediction, _ = args
    assert qa.reduce_answers(
        initial, prediction, trusted_prediction_receipt=trusted["trusted_prediction_receipt"]
    )["fact_clarification"] == {
        "question": FIRST,
        "answers": ["yes", "no", "unknown"],
        "one_sided": True,
        "reply_guidance": qa.DIRECT_FACT_REPLY_GUIDANCE,
    }
    assert request["remaining_missing_facts"] == prediction["proposal"]["uncertainties"][1:]
    assert qa.prepare_fact_scope_review(*args, **trusted, allow_second_fact=True) == request
    assert qa.reduce_fact_followup(*args, **trusted)["reason"] == "followup_scope_review_missing"
    reviewed = with_review(trusted, request, review, tmp_path)
    assert qa.reduce_fact_followup(*args, **reviewed, allow_second_fact=True) == {
        "answer": decisive,
        "reason": "fact_clarified",
    }
    with pytest.raises(ValueError, match="requires a reviewed additional"):
        qa.prepare_second_fact_followup(qa.FirstFactExchange(*args, **reviewed), "no")


@pytest.mark.parametrize("reply", ["unknown", "yes"])
def test_unknown_and_open_replies_close_without_prediction_or_review(tmp_path, reply):
    args, trusted = one_sided_inputs(tmp_path)
    exchange = (*args[:2], reply)
    assert qa.prepare_fact_followup(*exchange, **trusted) is None
    assert qa.prepare_fact_scope_review(*exchange, **trusted, allow_second_fact=True) is None
    assert qa.reduce_fact_followup(*exchange, **trusted, allow_second_fact=True) == {
        "answer": "abstain",
        "reason": "fact_unresolved",
    }


@pytest.mark.parametrize(
    "defect", ["independence", "selected_branch", "followup", "other_branch", "missing_judgment"]
)
def test_unqualified_bound_review_cannot_release(tmp_path, defect):
    args, trusted, request, review = one_sided_review(tmp_path)
    if defect == "missing_judgment":
        review.pop("independence")
    elif defect == "other_branch":
        review["yes_branch"]["support"] = "sufficient"
    else:
        review["no_branch" if defect == "selected_branch" else defect]["support"] = "insufficient"
    assert qa.reduce_fact_followup(*args, **with_review(trusted, request, review, tmp_path)) == {
        "answer": "abstain",
        "reason": (
            "followup_scope_review_invalid"
            if defect == "missing_judgment"
            else "followup_support_unconfirmed"
        ),
    }


@pytest.mark.parametrize(
    "defect",
    ["two_facts", "duplicate_fact", "source_gap", "target_gap", "missing_index", "two_definite"],
)
def test_action_requires_three_fact_dependencies_and_one_definite_branch(tmp_path, defect):
    request, body = one_sided_prediction("no")
    action = body["one_sided_fact_clarification"]
    facts = body["uncertainties"]
    if defect == "two_facts":
        facts.pop()
    elif defect == "duplicate_fact":
        facts[2] = dict(facts[1])
    elif defect == "source_gap":
        facts[2]["kind"] = "missing_source"
    elif defect == "target_gap":
        facts[2]["kind"] = "target_meaning"
    elif defect == "missing_index":
        action["uncertainty_index"] = 3
    else:
        action["completions"][1]["answer"] = "yes"
    encoded = raw(body)
    prediction = qa.validate_prediction(
        request, encoded, trusted_prediction_receipt=capture(tmp_path, request, encoded)
    )
    assert prediction["status"] == "invalid"
    assert (
        "distinct missing case facts" if defect != "two_definite" else "one definite"
    ) in prediction["error"]
