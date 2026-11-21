"""V9 scoped answers through the normal prediction and reducer entry points."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_review import cite, raw


@pytest.fixture
def separate_scopes():
    excerpt = "I want the rule for each separately."
    req = qa.prepare_prediction(
        {
            "id": "c-" + "9" * 24,
            "question": "Can I take this out of the library?",
            "scenario": "I have a circulating book and a reference atlas. " + excerpt,
            "policy_text": (
                "Borrowers may check out circulating books.\nReference atlases stay in the library."
            ),
        },
        protocol=qa.PREDICTION_PROTOCOL_V9,
    )
    policy = [
        row["citation_id"] for row in req["citation_catalog"] if row["source"] == "policy_text"
    ]
    context = [cite(req, "question"), cite(req, "scenario")]
    outcomes = [
        ("Circulating book", "The circulating book may leave.", "yes", "Checkout is permitted."),
        ("Reference atlas", "The reference atlas may leave.", "no", "The atlas must stay."),
    ]
    value = {
        "answer": "abstain",
        "interpretation": {
            "yes_means": "The item in each requested category may leave the library.",
            "mode": "unresolved",
            "scope": "The two items the borrower described.",
            "evidence_ids": context,
        },
        "grounds": [],
        "decisive_ground_indices": [],
        "rationale": "The rules differ by item.",
        "scoped_answers": {
            "request_excerpt": excerpt,
            "answers": [
                {
                    "scope": scope,
                    "proposition": proposition,
                    "answer": answer,
                    "reason": "The scenario asks about this item.",
                    "derivation": derivation,
                    "policy_evidence_ids": [rule],
                    "context_evidence_ids": context.copy(),
                }
                for (scope, proposition, answer, derivation), rule in zip(
                    outcomes, policy, strict=True
                )
            ],
        },
    }
    return req, value


@pytest.mark.parametrize("second_answer", ["no", "yes"])
def test_v9_returns_scoped_answers_without_overall_binary(separate_scopes, tmp_path, second_answer):
    req, value = separate_scopes
    if second_answer == "yes":
        public = {
            **req["public"],
            "policy_text": "Borrowers may check out circulating books.\nBorrowers may check out reference atlases.",
        }
        req = qa.prepare_prediction(public, protocol=qa.PREDICTION_PROTOCOL_V9)
        value["rationale"] = "Each item can be checked out."
        value["scoped_answers"]["answers"][1].update(
            answer="yes", derivation="Checkout is permitted for reference atlases."
        )
    Draft202012Validator(req["response_schema"]).validate(value)
    encoded = raw(value)
    with pytest.raises(ValueError, match="V9.*requires a trusted capture receipt"):
        qa.validate_prediction(req, encoded)
    receipt = capture(tmp_path, req, encoded)
    result = qa.validate_prediction(req, encoded, trusted_prediction_receipt=receipt)
    assert result["status"] == "valid"
    reduced = qa.reduce_answers(req, result, trusted_prediction_receipt=receipt)
    assert reduced["reason"] == "scoped_answers"
    assert reduced["scoped_answers"] == value["scoped_answers"]
    assert reduced["direct_prediction"] == reduced["challenged_prediction"] == "abstain"
    assert "clarification_question" not in reduced and not reduced["operational_failure"]


@pytest.mark.parametrize(
    ("defect", "error"),
    [
        ("single_answer", "withholding any other answer"),
        ("duplicate_scope", "distinct scopes"),
        ("duplicate_proposition", "distinct scopes"),
        ("uncited_request", "exact request"),
        ("nonpolicy", "wrong public-input domain"),
    ],
)
def test_v9_invalid_scoped_answers_are_withheld(separate_scopes, tmp_path, defect, error):
    req, value = separate_scopes
    first, second = value["scoped_answers"]["answers"]
    if defect == "single_answer":
        value["answer"] = "no"
        value["interpretation"]["mode"] = "permission"
        value["grounds"] = [
            {
                "kind": "source_rule",
                "claim": "The atlas stays in the library.",
                "evidence_ids": second["policy_evidence_ids"],
            }
        ]
        value["decisive_ground_indices"] = [0]
        assert not Draft202012Validator(req["response_schema"]).is_valid(value)
    elif defect == "duplicate_scope":
        second["scope"] = first["scope"]
    elif defect == "duplicate_proposition":
        second["proposition"] = first["proposition"]
    elif defect == "uncited_request":
        second["context_evidence_ids"] = [cite(req, "question")]
    else:
        second["policy_evidence_ids"] = [cite(req, "scenario")]
    encoded = raw(value)
    receipt = capture(tmp_path, req, encoded)
    result = qa.validate_prediction(req, encoded, trusted_prediction_receipt=receipt)
    assert result["status"] == "invalid" and error in result["error"]
    assert "scoped_answers" not in qa.reduce_answers(
        req, result, trusted_prediction_receipt=receipt
    )
