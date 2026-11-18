"""Controls for the optional binary V7 clarification review."""

import copy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_clarification as clarification
from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_review import raw


def receipt(request, encoded):
    return io._capture_receipt(io._digest(io._canonical(request)), encoded)


def parent(scenario, *, use_default=True):
    request = qa.prepare_prediction(
        {
            "id": "c-" + "1" * 24,
            "question": "Does that count as liquid waste?",
            "scenario": scenario,
            "policy_text": "Liquid waste includes contaminated water.\nDry scraps are excluded.",
        }
    )
    cites = request["citation_catalog"]
    question = [row["citation_id"] for row in cites if row["source"] == "question"]
    exclusion = next(row["citation_id"] for row in cites if "excluded" in row["quote"])
    encoded = raw(
        {
            "answer": "no",
            "interpretation": {
                "yes_means": "The scraps on their own count as liquid waste.",
                "mode": "guidance",
                "scope": "Whether the named scraps count as liquid waste.",
                "evidence_ids": question,
            },
            "grounds": [
                {
                    "kind": "source_rule",
                    "claim": "Dry scraps are excluded from liquid waste.",
                    "evidence_ids": [exclusion],
                }
            ],
            "decisive_ground_indices": [0],
            "assumptions": [
                {
                    "kind": "ordinary_language_interpretation",
                    "description": "Read 'that' as the named scraps.",
                    "reason": "The scenario mentions scraps.",
                    "policy_evidence_ids": [exclusion],
                    "context_evidence_ids": question,
                    "affected_ground_indices": [0],
                }
            ]
            if use_default
            else [],
            "rationale": "The exclusion covers the named scraps on their own.",
        }
    )
    trusted = receipt(request, encoded)
    checked = qa.validate_prediction(request, encoded, trusted_prediction_receipt=trusted)
    assert checked["status"] == "valid"
    return request, checked, trusted


@pytest.fixture(params=[clarification.PROTOCOL, clarification.PROTOCOL_V2])
def ambiguous(request):
    req, prediction, base_receipt = parent("I'm asking about the vegetable scraps from washing.")
    review = clarification.prepare_clarification(
        req, prediction, trusted_prediction_receipt=base_receipt, protocol=request.param
    )
    assert review is not None
    io.check_model_request(review)
    question = next(
        row["citation_id"] for row in req["citation_catalog"] if row["source"] == "question"
    )
    policy = [
        row["citation_id"] for row in req["citation_catalog"] if row["source"] == "policy_text"
    ]
    finding = {
        "default_id": "d000",
        "question_excerpt": "that",
        "interpretations": [
            {
                "proposition": "The scraps on their own count as liquid waste.",
                "answer": "no",
                "option": "the scraps themselves",
                "reason": "The scenario names scraps.",
                "derivation": "Dry scraps are excluded.",
                "context_evidence_ids": [question],
                "policy_evidence_ids": [policy[1]],
            },
            {
                "proposition": "The water contaminated by the scraps counts as liquid waste.",
                "answer": "yes",
                "option": "the wash water containing the scraps",
                "reason": "The scenario describes scraps from washing.",
                "derivation": "Contaminated wash water meets the policy definition.",
                "context_evidence_ids": [question],
                "policy_evidence_ids": [policy[0]],
            },
        ],
    }
    return req, prediction, base_receipt, review, finding


def response(review, body):
    if review["protocol"] == clarification.PROTOCOL_V2:
        return {"review_rationale": "The decision turns on the intended referent.", **body}
    return body


def validate(ambiguous, body):
    req, prediction, base_receipt, review, _ = ambiguous
    encoded = raw(response(review, body))
    return clarification.validate_clarification(
        req,
        prediction,
        review,
        encoded,
        trusted_prediction_receipt=base_receipt,
        trusted_clarification_receipt=receipt(review, encoded),
    )


def test_opposing_readings_ask_once_without_releasing_a_binary(ambiguous):
    _, prediction, _, review, finding = ambiguous
    Draft202012Validator(review["response_schema"]).validate(response(review, {"finding": finding}))
    result = validate(ambiguous, {"finding": finding})
    assert result["status"] == "clarify"
    assert result["question"] == (
        "By “that”, do you mean the scraps themselves or the wash water containing the scraps?"
    )
    assert result["answer"] == "abstain"
    assert prediction["proposal"]["answer"] == "no"


def test_clear_reading_retains_original_binary(ambiguous):
    result = validate(ambiguous, {"finding": None})
    assert (result["status"], result["answer"]) == ("retain", "no")
    assert "question" not in result
    if ambiguous[3]["protocol"] == clarification.PROTOCOL_V2:
        assert result["review_rationale"] == "The decision turns on the intended referent."


def test_v2_requires_retention_rationale():
    with pytest.raises(ValueError, match="review_rationale"):
        clarification.ClarificationReviewV2.model_validate({"finding": None})


def test_prediction_without_a_language_default_skips_review():
    req, prediction, trusted = parent("I mean only the dry scraps.", use_default=False)
    assert (
        clarification.prepare_clarification(req, prediction, trusted_prediction_receipt=trusted)
        is None
    )


@pytest.mark.parametrize(
    ("key", "value", "error"),
    [
        ("answer", "no", "opposite answers"),
        ("answer", "unresolved", "Input should be"),
        ("option", "the scraps themselves", "opposite answers"),
        ("context_evidence_ids", ["c002"], "exact ambiguous question wording"),
        ("policy_evidence_ids", ["c002"], "wrong public-input domain"),
    ],
)
def test_incomplete_or_nondecisive_alternative_does_not_release(ambiguous, key, value, error):
    finding = copy.deepcopy(ambiguous[-1])
    finding["interpretations"][1][key] = value
    result = validate(ambiguous, {"finding": finding})
    assert result["status"] == "invalid" and error in result["error"]
    assert "answer" not in result


def test_review_requires_its_original_capture(ambiguous):
    req, prediction, base_receipt, review, finding = ambiguous
    encoded = raw({"finding": finding})
    with pytest.raises(ValueError, match="does not bind"):
        clarification.validate_clarification(
            req,
            prediction,
            review,
            encoded,
            trusted_prediction_receipt=base_receipt,
            trusted_clarification_receipt=receipt(review, raw({"finding": None})),
        )
