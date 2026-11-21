"""Contracts for the capture-bound, single-request V8 clarification path."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw


@pytest.fixture
def ambiguous():
    request = qa.prepare_prediction(
        {
            "id": "c-" + "8" * 24,
            "question": "Can I take this inside?",
            "scenario": "I brought a notebook in a large backpack.",
            "policy_text": "Notebooks may enter the reading room.\nLarge backpacks must remain outside.",
        },
        protocol=qa.PREDICTION_PROTOCOL_V8,
    )
    context = [cite(request, "question"), cite(request, "scenario")]
    rules = [
        row["citation_id"] for row in request["citation_catalog"] if row["source"] == "policy_text"
    ]
    body = {
        "answer": "abstain",
        "interpretation": {
            "mode": "unresolved",
            "scope": "What the visitor may carry into the reading room.",
            "yes_means": "The object the visitor means may enter the reading room.",
            "evidence_ids": context,
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The rules distinguish the two items.",
                "evidence_ids": rules,
            }
        ],
        "decisive_ground_indices": [],
        "rationale": "The answer depends on whether the visitor means the notebook or the backpack.",
        "clarification": {
            "question_excerpt": "this",
            "interpretations": [
                {
                    "option": "the notebook by itself",
                    "proposition": "The notebook may enter the reading room.",
                    "answer": "yes",
                    "reason": "The scenario reports a notebook.",
                    "derivation": "Notebooks are permitted.",
                    "context_evidence_ids": context.copy(),
                    "policy_evidence_ids": [rules[0]],
                },
                {
                    "option": "the large backpack containing the notebook",
                    "proposition": "The large backpack may enter the reading room.",
                    "answer": "no",
                    "reason": "The scenario says the notebook is in a large backpack.",
                    "derivation": "The backpack must remain outside.",
                    "context_evidence_ids": context.copy(),
                    "policy_evidence_ids": [rules[1]],
                },
            ],
        },
    }
    return request, body


def test_first_reply_asks_once_through_the_normal_reducer(ambiguous, tmp_path):
    request, body = ambiguous
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    with pytest.raises(ValueError, match="V8.*requires a trusted capture receipt"):
        qa.validate_prediction(request, encoded)
    receipt = capture(tmp_path, request, encoded)
    checked = qa.validate_prediction(request, encoded, trusted_prediction_receipt=receipt)
    assert checked["status"] == "valid"
    outcome = qa.reduce_answers(request, checked, trusted_prediction_receipt=receipt)
    assert outcome["reason"] == "clarification_required"
    assert outcome["direct_prediction"] == outcome["challenged_prediction"] == "abstain"
    assert outcome["clarification_question"] == (
        "By “this”, do you mean the notebook by itself or the large backpack containing the notebook?"
    )
    assert outcome["operational_failure"] is False
    with pytest.raises(ValueError, match="does not bind"):
        qa.validate_prediction(
            request, raw({**body, "rationale": "Changed."}), trusted_prediction_receipt=receipt
        )


@pytest.mark.parametrize("answer", ["yes", "no", "abstain"])
def test_v8_preserves_ordinary_answers_and_abstentions(answer, tmp_path):
    req = qa.prepare_prediction(
        {**PUBLIC, "id": "c-" + "7" * 24}, protocol=qa.PREDICTION_PROTOCOL_V8
    )
    encoded = raw(proposal(req, answer=answer))
    receipt = capture(tmp_path, req, encoded)
    result = qa.validate_prediction(req, encoded, trusted_prediction_receipt=receipt)
    assert result["status"] == "valid"
    assert result["proposal"]["answer"] == answer
    assert "clarification_question" not in result


@pytest.mark.parametrize("answer", ["yes", "no", "abstain"])
@pytest.mark.parametrize(
    "protocol", [qa.PREDICTION_PROTOCOL_V9_ROUTE, qa.PREDICTION_PROTOCOL_V9_ROUTE_V2]
)
def test_v9_route_changes_instruction_without_weakening_capture_or_schema(
    answer, protocol, tmp_path
):
    public = {**PUBLIC, "id": "c-" + "9" * 24}
    original = qa.prepare_prediction(public, protocol=qa.PREDICTION_PROTOCOL_V9)
    route = qa.prepare_prediction(public, protocol=protocol)
    assert {key for key in route if original[key] != route[key]} == {
        "protocol",
        "prompt",
        "request_sha256",
    }
    assert route["prompt"].startswith(original["prompt"])
    assert "necessary for the requested step" in route["prompt"]
    encoded = raw(proposal(route, answer=answer))
    Draft202012Validator(route["response_schema"]).validate(qa._strict(encoded))
    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.validate_prediction(route, encoded)
    old_receipt = capture(tmp_path, original, encoded)
    with pytest.raises(ValueError, match="does not bind"):
        qa.validate_prediction(route, encoded, trusted_prediction_receipt=old_receipt)
    receipt = capture(tmp_path, route, encoded)
    checked = qa.validate_prediction(route, encoded, trusted_prediction_receipt=receipt)
    assert checked["status"] == "valid" and checked["proposal"]["answer"] == answer
    qa.verify_prediction_result(route, checked, trusted_prediction_receipt=receipt)


@pytest.mark.parametrize(
    ("defect", "message"),
    [
        ("binary", "requires an abstention"),
        ("subanswer", "requires an abstention"),
        ("same_polarity", "opposite answers"),
        ("same_meaning", "distinct readings"),
        ("foreign_policy", "wrong public-input domain"),
        ("uncited_excerpt", "exact ambiguous question wording"),
    ],
)
def test_invalid_clarification_releases_no_action(ambiguous, tmp_path, defect, message):
    request, body = ambiguous
    choice = body["clarification"]
    first, second = choice["interpretations"]
    if defect == "binary":
        body["answer"] = "yes"
        body["interpretation"]["mode"] = "permission"
        body["decisive_ground_indices"] = [0]
    elif defect == "subanswer":
        body["settled_subanswer"] = {
            "yes_means": first["proposition"],
            "answer": "yes",
            "reason": first["derivation"],
            "context_evidence_ids": first["context_evidence_ids"],
            "policy_evidence_ids": first["policy_evidence_ids"],
        }
    elif defect == "same_polarity":
        second["answer"] = "yes"
    elif defect == "same_meaning":
        second["proposition"] = first["proposition"]
    elif defect == "foreign_policy":
        second["policy_evidence_ids"] = [cite(request, "scenario")]
    else:
        choice["question_excerpt"] = "that"
    schema = Draft202012Validator(request["response_schema"])
    if defect in {"binary", "subanswer", "same_polarity", "foreign_policy"}:
        assert not schema.is_valid(body)
    encoded = raw(body)
    receipt = capture(tmp_path, request, encoded)
    checked = qa.validate_prediction(request, encoded, trusted_prediction_receipt=receipt)
    assert checked["status"] == "invalid"
    assert message in checked["error"]
    assert "clarification_question" not in checked
