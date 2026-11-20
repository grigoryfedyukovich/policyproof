"""Exercise alternate questions and direct fact review through their public APIs."""

from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_provisional_fact import with_review
from tests.test_answer_specific_policy_qa_second_fact import FIRST, SECOND, branch
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw

AND = (
    "Written authorization is required to reserve this room.",
    "The room must be open for reservations.",
)
OR = (
    "Written authorization permits reservation of this room.",
    "A standing reservation permit also permits reservation of this room.",
)
PERMIT = "Do you hold a standing reservation permit for this room?"


def initial(tmp_path, *, disjunction=False, protocol=qa.PREDICTION_PROTOCOL_V12, alternate=None):
    clauses = OR if disjunction else AND
    alternate = alternate or (PERMIT if disjunction else SECOND)
    decisive = "yes" if disjunction else "no"
    policy = f"{clauses[0]} The room has movable furniture. {clauses[1]}"
    request = qa.prepare_prediction(
        {
            **PUBLIC,
            "id": "c-" + "1" * 24,
            "policy_text": policy,
            "scenario": "I am asking about my own reservation.",
        },
        protocol=protocol,
    )
    body = proposal(request, answer="abstain")
    body["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": description,
            "evidence_ids": [cite(request, "question")],
        }
        for description in ("Authorization is unreported.", f"The reply to {alternate} is unknown.")
    ]
    body["provisional_fact_clarification"] = {
        "primitive_question": FIRST,
        "reason": "One reply to the authorization question settles this reservation.",
        "policy_clause": clauses[0],
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
        "uncertainty_index": 0,
        "completions": [
            branch(disjunction, decisive, "This reply settles the first branch."),
            {
                **branch(not disjunction, "unresolved", "The other fact still matters."),
                "remaining_question": alternate,
                "remaining_uncertainty_index": 1,
            },
        ],
    }
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **trusted)
    assert prediction["status"] == "valid", prediction.get("error")
    return (request, prediction, "unknown"), trusted


def alternate_review(request, disjunction=False):
    return {
        "question_excerpt": request["public"]["question"],
        "reason": "The alternative is observable without knowing whether authorization was given.",
        "alternate": {
            "primitive_question": request["alternate_question"],
            "reason": "Both possible authorization states are assessed explicitly.",
            "target_alignment": "aligned",
            "distinct_and_observable": True,
            "policy_clauses": OR if disjunction else AND,
            "policy_evidence_ids": [cite(request, "policy_text")],
            "context_evidence_ids": [cite(request, "question")],
            "completions": [
                {
                    "value": value,
                    "answer_if_first_yes": "yes" if disjunction or value else "no",
                    "answer_if_first_no": "yes" if disjunction and value else "no",
                    "derivation": "Apply the stated reservation rule to these two possibilities.",
                }
                for value in (True, False)
            ],
        },
    }


def resume(request, tmp_path, answer):
    body = proposal(request, answer=answer)
    last_reply = next(
        entry
        for entry in reversed(request["citation_catalog"])
        if "User’s answer" in entry["quote"]
    )
    body["grounds"][0]["claim"] = request["public"]["policy_text"]
    body["grounds"][1].update(claim=last_reply["quote"], evidence_ids=[last_reply["citation_id"]])
    encoded = raw(body)
    return {
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, request, encoded),
    }


@pytest.mark.parametrize(
    ("disjunction", "decisive", "pending"), [(True, "yes", "no"), (False, "no", "yes")]
)
@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL_V12, qa.PREDICTION_PROTOCOL_V13])
def test_unknown_first_has_one_reviewed_alternate(
    tmp_path, disjunction, decisive, pending, protocol
):
    args, trusted = initial(tmp_path, disjunction=disjunction, protocol=protocol)
    direct = protocol == qa.PREDICTION_PROTOCOL_V13
    guidance = {"reply_guidance": qa.DIRECT_FACT_REPLY_GUIDANCE} if direct else {}
    assert qa.reduce_answers(*args[:2], **trusted)["fact_clarification"] == {
        "question": FIRST,
        "answers": ["yes", "no", "unknown"],
        "provisional": True,
        **guidance,
    }
    assert qa.prepare_fact_followup(*args, **trusted) is None
    assert qa.reduce_fact_followup(*args, **trusted)["reason"] == "fact_unresolved"
    review_request = qa.prepare_fact_scope_review(*args, **trusted)
    assert review_request["protocol"] == qa.ALTERNATE_FACT_REVIEW_PROTOCOL
    assert review_request["reported_reply"] == "unknown"
    assert (qa.DIRECT_FACT_REVIEW_INSTRUCTIONS in review_request["prompt"]) == direct
    review = alternate_review(review_request, disjunction)
    Draft202012Validator(review_request["response_schema"]).validate(qa._strict(raw(review)))
    reviewed = with_review(trusted, review_request, review, tmp_path)
    action = qa.reduce_fact_followup(*args, **reviewed)
    assert action == {
        "answer": "abstain",
        "reason": "second_fact_clarification_required",
        "fact_clarification": {
            "question": PERMIT if disjunction else SECOND,
            "answers": ["yes", "no", "unknown"],
            **guidance,
        },
    }
    exchange = qa.FirstFactExchange(
        *args, **reviewed, followup_raw=None, trusted_followup_receipt=None
    )
    for reply in ("unknown", pending):
        assert qa.prepare_second_fact_followup(exchange, reply) is None
        assert qa.reduce_second_fact_followup(exchange, reply)["reason"] == "fact_unresolved"

    request = qa.prepare_second_fact_followup(exchange, decisive)
    assert request["public"]["question"] == args[0]["public"]["question"]
    assert request["public"]["policy_text"] == args[0]["public"]["policy_text"]
    assert f"Clarification: “{FIRST}” User’s answer: unknown." in request["public"]["scenario"]
    assert request["public"]["scenario"].endswith(
        f"Clarification: “{action['fact_clarification']['question']}” User’s answer: {decisive}."
    )
    resumed = resume(request, tmp_path, decisive)
    assert qa.reduce_second_fact_followup(exchange, decisive, **resumed)["reason"] == (
        "followup_scope_review_missing"
    )
    final_request = qa.prepare_second_fact_scope_review(exchange, decisive, **resumed)
    assert final_request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V7
    assert (qa.DIRECT_FACT_REVIEW_INSTRUCTIONS in final_request["prompt"]) == direct
    assert final_request["previous_scope_review"] == exchange.trusted_scope_review_receipt
    assert final_request["resumed_prediction"]["scenario"] == request["public"]["scenario"]
    final = scope_reply(final_request)
    final.update(first_yes=dict(final["followup"]), first_no=dict(final["followup"]))
    Draft202012Validator(final_request["response_schema"]).validate(final)
    assert qa.reduce_second_fact_followup(
        exchange, decisive, **with_review(resumed, final_request, final, tmp_path)
    ) == {"answer": decisive, "reason": "fact_clarified"}
    final["first_no"]["support"] = "insufficient"
    withheld = tmp_path / "withheld"
    withheld.mkdir()
    assert qa.reduce_second_fact_followup(
        exchange, decisive, **with_review(resumed, final_request, final, withheld)
    ) == {"answer": "abstain", "reason": "followup_support_unconfirmed"}
    with pytest.raises(ValueError, match="does not bind"):
        qa.prepare_second_fact_followup(
            replace(exchange, scope_review_raw=exchange.scope_review_raw + b" "), decisive
        )


@pytest.mark.parametrize(
    "defect",
    ["dependent", "paraphrased_repeat", "repeated_question", "contradiction", "spliced_quote"],
)
def test_alternate_review_fails_closed(tmp_path, defect):
    alias = "Has written permission been issued to you?" if defect == "paraphrased_repeat" else None
    args, trusted = initial(tmp_path, alternate=alias)
    request = qa.prepare_fact_scope_review(*args, **trusted)
    body = alternate_review(request)
    alternate = body["alternate"]
    if defect == "dependent":
        body.update(alternate=None, reason="The alternate question presupposes authorization.")
    elif defect == "paraphrased_repeat":
        alternate["distinct_and_observable"] = False
    elif defect == "repeated_question":
        alternate["primitive_question"] = FIRST
    elif defect == "contradiction":
        alternate["completions"][0]["answer_if_first_no"] = "yes"
    else:
        alternate["policy_clauses"] = [" ".join(AND)]
    reviewed = with_review(trusted, request, body, tmp_path)
    result = qa.reduce_fact_followup(*args, **reviewed)
    assert result == {
        "answer": "abstain",
        "reason": (
            "fact_unresolved"
            if defect in {"dependent", "paraphrased_repeat"}
            else "alternate_fact_review_invalid"
        ),
    }
    exchange = qa.FirstFactExchange(
        *args, **reviewed, followup_raw=None, trusted_followup_receipt=None
    )
    with pytest.raises(ValueError, match="requires a reviewed additional"):
        qa.prepare_second_fact_followup(exchange, "yes")


def test_v11_unknown_does_not_prepare_review(tmp_path):
    args, trusted = initial(tmp_path, protocol=qa.PREDICTION_PROTOCOL_V11)
    assert qa.prepare_fact_scope_review(*args, **trusted) is None
    assert qa.reduce_fact_followup(*args, **trusted)["reason"] == "fact_unresolved"


@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL_V12, qa.PREDICTION_PROTOCOL_V13])
def test_review_accepts_separately_quoted_clauses_on_known_first_reply(tmp_path, protocol):
    args, trusted = initial(tmp_path, protocol=protocol)
    direct = protocol == qa.PREDICTION_PROTOCOL_V13
    args = (*args[:2], "yes")
    followup = qa.prepare_fact_followup(*args, **trusted)
    trusted.update(resume(followup, tmp_path, "abstain"))
    request = qa.prepare_fact_scope_review(*args, **trusted)
    assert request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V6
    assert (qa.DIRECT_FACT_REVIEW_INSTRUCTIONS in request["prompt"]) == direct
    review = scope_reply(request)
    review["followup"]["support"] = review["yes_branch"]["support"] = "insufficient"
    review["next_fact"] = {
        "primitive_question": SECOND,
        "policy_clauses": list(AND),
        "reason": "For this authorized member the room must be open.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
        "completions": [
            branch(True, "yes", "The authorized reservation is for an open room."),
            branch(False, "no", "The room is closed."),
        ],
    }
    Draft202012Validator(request["response_schema"]).validate(review)
    captures = with_review(trusted, request, review, tmp_path)
    result = qa.reduce_fact_followup(*args, **captures)
    assert result["reason"] == "second_fact_clarification_required"
    assert ("reply_guidance" in result["fact_clarification"]) == direct
    exchange = qa.FirstFactExchange(*args, **captures)
    second = qa.prepare_second_fact_followup(exchange, "yes")
    resumed = resume(second, tmp_path, "yes")
    final_request = qa.prepare_second_fact_scope_review(exchange, "yes", **resumed)
    assert (qa.DIRECT_FACT_REVIEW_INSTRUCTIONS in final_request["prompt"]) == direct
    final = with_review(resumed, final_request, scope_reply(final_request), tmp_path)
    assert qa.reduce_second_fact_followup(exchange, "yes", **final)["answer"] == "yes"
    review["next_fact"]["policy_clauses"] = [" ".join(AND)]
    spliced = tmp_path / "spliced"
    spliced.mkdir()
    captures = with_review(trusted, request, review, spliced)
    assert qa.reduce_fact_followup(*args, **captures)["reason"] == "followup_scope_review_invalid"
