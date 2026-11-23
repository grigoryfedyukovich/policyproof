"""Apply a proposed veto only after two distinct blinded checks corroborate it."""

from __future__ import annotations

from typing import Any

from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_scope_confirmation as confirmation
from bench.answer_specific_source_audit import SourceReviewCapture

PROTOCOL = "policy-qa-scope-consensus-v1"
_CONFIRMED = "independent_source_confirms"


def confirm_with_consensus(
    prediction: SourceReviewCapture,
    verifier: SourceReviewCapture,
    first: SourceReviewCapture | None = None,
    second: SourceReviewCapture | None = None,
) -> dict[str, Any]:
    """Leave the original answer available when the evidence for a veto splits."""
    initial = confirmation.confirm_commitment(prediction, verifier, first)
    answer = initial["candidate_answer"]
    result = {"protocol": PROTOCOL, "answer": answer, "first": initial}
    if initial["reason"] != _CONFIRMED:
        if second is not None:
            raise ValueError("second source review requires a corroborated proposed veto")
        return {**result, "reason": initial["reason"]}
    if second is None:
        return {**result, "reason": "second_review_unavailable"}
    assert first is not None
    if (
        qa._strict(first.request_bytes)["public"]["id"]
        == qa._strict(second.request_bytes)["public"]["id"]
    ):
        raise ValueError("source consensus requires two distinct review identities")
    other = confirmation.confirm_commitment(prediction, verifier, second)
    if other["reason"] != _CONFIRMED or other["source_answer"] != initial["source_answer"]:
        return {**result, "second": other, "reason": "source_review_split"}
    return {**result, "second": other, "answer": "abstain", "reason": "source_consensus_confirms"}
