"""Corroborate a negative answer's alternative reading left open by the source."""

from __future__ import annotations

from typing import Any

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_scope_confirmation as confirmation
from bench.answer_specific_source_audit import SourceReviewCapture, SourceReviewReply

PROTOCOL = "policy-qa-unresolved-negative-confirmation-v1"


def confirm_unresolved_negative(
    prediction: SourceReviewCapture,
    verifier: SourceReviewCapture,
    first: SourceReviewCapture,
    second: SourceReviewCapture,
) -> dict[str, Any]:
    """Admit a source gap only for an explicit NO-versus-unresolved reading pair."""
    request = qa._strict(verifier.request_bytes)
    result = confirmation.confirm_commitment(prediction, verifier, first)
    keep = {"protocol": PROTOCOL, "answer": result["candidate_answer"], "confirmed": False}
    if result["candidate_answer"] != "no" or result["reason"] != "source_dependency_differs":
        return keep
    witness = verification.validate_reply(request, verifier.raw_reply).counterexample
    if (
        witness is None
        or witness.kind != "alternative_target"
        or {branch.outcome for branch in witness.branches} != {"no", "unresolved"}
    ):
        return keep

    other = confirmation.confirm_commitment(prediction, verifier, second)
    if other["reason"] != "source_dependency_differs":
        return keep
    ids = {qa._strict(capture.request_bytes)["public"]["id"] for capture in (first, second)}
    if len(ids) != 2:
        raise ValueError("unresolved negative requires two distinct source review identities")
    catalog = qa.legacy._citation_map(request)
    for capture in (first, second):
        reply = SourceReviewReply.model_validate(qa._strict(capture.raw_reply))
        if reply.basis != "missing_rule" or not qa._matches_cited_policy_span(
            request["public"]["policy_text"],
            witness.policy_clause,
            [catalog[c] for c in reply.evidence_ids if catalog[c]["source"] == "policy_text"],
        ):
            return keep
    return {
        **keep,
        "answer": "abstain",
        "confirmed": True,
        "source_receipts": [first.trusted_receipt, second.trusted_receipt],
    }
