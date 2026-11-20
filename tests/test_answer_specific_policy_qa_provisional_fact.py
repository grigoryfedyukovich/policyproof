"""Provisional first questions and their reviewed continuations."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_second_fact import (
    FIRST,
    RULE,
    SECOND,
    action,
    branch,
    resumed,
)
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw


@pytest.fixture
def provisional():
    request = qa.prepare_prediction(
        {**PUBLIC, "policy_text": RULE, "scenario": "I'm a member and requested authorization."},
        protocol=qa.PREDICTION_PROTOCOL_V11,
    )
    body = proposal(request, answer="abstain")
    body["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": description,
            "evidence_ids": [cite(request, "question")],
        }
        for description in (
            "Written authorization is unreported.",
            "The room's opening status is unreported.",
        )
    ]
    body["provisional_fact_clarification"] = {
        **action(
            request,
            FIRST,
            [
                branch(False, "no", "Without written authorization the member cannot reserve."),
                {
                    **branch(
                        True,
                        "unresolved",
                        "With authorization, reservation still requires an open room.",
                    ),
                    "remaining_uncertainty_index": 1,
                    "remaining_question": SECOND,
                },
            ],
        ),
        "uncertainty_index": 0,
    }
    return request, body


def first_capture(provisional, tmp_path, reply, answer):
    request, body = provisional
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **trusted)
    assert prediction["status"] == "valid", prediction.get("error")
    direct = qa.reduce_answers(request, prediction, **trusted)
    assert direct["direct_prediction"] == "abstain"
    assert direct["fact_clarification"] == {
        "question": FIRST,
        "answers": ["yes", "no", "unknown"],
        "provisional": True,
    }
    assert qa.prepare_fact_followup(request, prediction, "unknown", **trusted) is None
    followup = qa.prepare_fact_followup(request, prediction, reply, **trusted)
    response = resumed(followup, answer)
    trusted.update(
        followup_raw=response, trusted_followup_receipt=capture(tmp_path, followup, response)
    )
    args = request, prediction, reply
    review = qa.prepare_fact_scope_review(*args, **trusted)
    assert review["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V4
    return args, trusted, review


def reviewed(review_request):
    review = scope_reply(review_request)
    review["clarification"]["support"] = review["yes_branch"]["support"] = "insufficient"
    return review


def with_review(trusted, request, review, tmp_path):
    encoded = raw(review)
    return {
        **trusted,
        "scope_review_raw": encoded,
        "trusted_scope_review_receipt": capture(tmp_path, request, encoded),
    }


def test_definite_branch_releases_after_one_review(provisional, tmp_path):
    args, trusted, review_request = first_capture(provisional, tmp_path, "no", "no")
    assert qa.reduce_fact_followup(*args, **trusted)["answer"] == "abstain"
    review = reviewed(review_request)
    assert qa.reduce_fact_followup(
        *args, **with_review(trusted, review_request, review, tmp_path)
    ) == {"answer": "no", "reason": "fact_clarified"}


@pytest.mark.parametrize("first_answer", ["abstain", "yes"])
def test_open_branch_names_one_bound_second_question(provisional, tmp_path, first_answer):
    args, trusted, review_request = first_capture(provisional, tmp_path, "yes", first_answer)
    assert qa.reduce_fact_followup(*args, **trusted)["answer"] == "abstain"
    review = reviewed(review_request)
    review["followup"]["support"] = "insufficient"
    review["next_fact"] = action(
        review_request,
        SECOND,
        [
            branch(True, "yes", "The authorized member may reserve the open room."),
            branch(False, "no", "The room is closed."),
        ],
    )
    trusted = with_review(trusted, review_request, review, tmp_path)
    assert qa.reduce_fact_followup(*args, **trusted) == {
        "answer": "abstain",
        "reason": "second_fact_clarification_required",
        "fact_clarification": {"question": SECOND, "answers": ["yes", "no", "unknown"]},
    }
    exchange = qa.FirstFactExchange(*args, **trusted)
    assert qa.prepare_second_fact_followup(exchange, "unknown") is None
    second = qa.prepare_second_fact_followup(exchange, "yes")
    assert second["public"]["question"] == args[0]["public"]["question"]
    assert second["public"]["policy_text"] == RULE
    assert f"Clarification: “{FIRST}” User’s answer: yes." in second["public"]["scenario"]
    assert second["public"]["scenario"].endswith(f"Clarification: “{SECOND}” User’s answer: yes.")
    encoded = resumed(second, "yes")
    final = {
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, second, encoded),
    }
    review_request = qa.prepare_second_fact_scope_review(exchange, "yes", **final)
    assert review_request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V5
    assert review_request["resumed_prediction"]["scenario"] == second["public"]["scenario"]
    assert review_request["public"]["scenario"].endswith(
        f"Clarification: “{FIRST}” User’s answer: yes."
    )
    assert qa.reduce_second_fact_followup(
        exchange, "yes", **with_review(final, review_request, scope_reply(review_request), tmp_path)
    ) == {"answer": "yes", "reason": "fact_clarified"}


def test_pending_branch_cannot_release_a_premature_binary(provisional, tmp_path):
    args, trusted, review_request = first_capture(provisional, tmp_path, "yes", "yes")
    assert qa.reduce_fact_followup(
        *args, **with_review(trusted, review_request, scope_reply(review_request), tmp_path)
    ) == {"answer": "abstain", "reason": "followup_branch_unresolved"}


def test_review_cannot_replace_the_remaining_fact(provisional, tmp_path):
    args, trusted, review_request = first_capture(provisional, tmp_path, "yes", "abstain")
    review = reviewed(review_request)
    review["followup"]["support"] = "insufficient"
    review["next_fact"] = action(
        review_request,
        "Has anyone already reserved the room?",
        [branch(True, "no", "The room is taken."), branch(False, "yes", "The room is unreserved.")],
    )
    trusted = with_review(trusted, review_request, review, tmp_path)
    assert qa.reduce_fact_followup(*args, **trusted) == {
        "answer": "abstain",
        "reason": "followup_scope_review_invalid",
    }
    with pytest.raises(ValueError, match="requires a reviewed additional factual clarification"):
        qa.prepare_second_fact_followup(qa.FirstFactExchange(*args, **trusted), "yes")


@pytest.mark.parametrize(
    ("defect", "reason"),
    [
        ("source_gap", "two distinct missing case facts"),
        ("same_dependency", "two distinct missing case facts"),
        ("same_question", "distinct remaining fact question"),
        ("no_decisive_branch", "one definite and one unresolved branch"),
    ],
)
def test_provisional_actions_require_a_particular_two_fact_shape(
    provisional, tmp_path, defect, reason
):
    request, body = provisional
    answers = body["provisional_fact_clarification"]["completions"]
    if defect == "source_gap":
        body["uncertainties"][1]["kind"] = "missing_source"
    elif defect == "same_dependency":
        answers[1]["remaining_uncertainty_index"] = 0
    elif defect == "same_question":
        answers[1]["remaining_question"] = FIRST
    else:
        answers[0] = {**answers[1], "value": False}
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **trusted)
    assert prediction["status"] == "invalid"
    assert reason in prediction["error"]
    assert "fact_clarification" not in qa.reduce_answers(request, prediction, **trusted)
