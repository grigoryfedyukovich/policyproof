"""Require a blinded source judgment before applying a counterexample veto."""

from __future__ import annotations

from typing import Any

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-scope-confirmation-v1"
_REQUIRED_ABSTENTION_BASIS = {
    "missing_case_fact": "missing_fact",
    "alternative_target": "ambiguous_target",
}


def prepare_scope_confirmation(
    verifier_request: dict[str, Any], *, source_id: str
) -> dict[str, Any]:
    """Prepare an independent view containing only the original case."""
    verification.verify_request(verifier_request)
    public = verifier_request["public"]
    if source_id == public["id"]:
        raise ValueError("scope confirmation requires a distinct source-review identity")
    return source.prepare_source_review({**public, "id": source_id})


def confirm_commitment(
    prediction: source.SourceReviewCapture,
    verifier: source.SourceReviewCapture,
    independent: source.SourceReviewCapture | None = None,
) -> dict[str, Any]:
    """Apply a veto only when the blind review confirms its operative dependency."""
    verifier_request = qa._strict(verifier.request_bytes)
    request = verification.prepare_verification(
        prediction.request_bytes,
        prediction.raw_reply,
        prediction.trusted_receipt,
        protocol=verifier_request.get("protocol", ""),
    )
    if io._canonical(request) != verifier.request_bytes:
        raise ValueError("verifier belongs to a different first prediction")
    io.verify_capture_receipt(
        verifier.trusted_receipt,
        request_bytes=verifier.request_bytes,
        reply_bytes=verifier.raw_reply,
    )
    reply = verification.validate_reply(request, verifier.raw_reply)
    answer = request["candidate"]["answer"]
    result = {
        "protocol": PROTOCOL,
        "candidate_answer": answer,
        "answer": answer,
        "verifier_receipt": verifier.trusted_receipt,
    }
    if (example := reply.counterexample) is None:
        if independent is not None:
            raise ValueError("source confirmation requires a withheld candidate")
        return {**result, "reason": "verifier_retained"}
    if independent is None:
        return {**result, "reason": "source_review_unavailable"}

    review_request = qa._strict(independent.request_bytes)
    if review_request != prepare_scope_confirmation(
        request, source_id=review_request["public"]["id"]
    ):
        raise ValueError("source review did not receive the blind original input")
    original = source.PublicCase.model_validate(request["public"])
    checked = source._check_review(independent, original, {})
    raw = source.SourceReviewReply.model_validate(qa._strict(independent.raw_reply))
    result.update(source_answer=checked["answer"], source_receipt=independent.trusted_receipt)
    if raw.answer == answer:
        return {**result, "reason": "source_agrees_with_candidate"}
    if raw.answer == "abstain":
        if raw.basis != _REQUIRED_ABSTENTION_BASIS[example.kind]:
            return {**result, "reason": "source_dependency_differs"}
    elif raw.answer not in {branch.outcome for branch in example.branches}:
        return {**result, "reason": "source_outcome_differs"}

    catalog = qa.legacy._citation_map(request)
    if not qa._matches_cited_policy_span(
        original.policy_text,
        example.policy_clause,
        [catalog[c] for c in raw.evidence_ids if catalog[c]["source"] == "policy_text"],
    ):
        return {**result, "reason": "operative_clause_unconfirmed"}
    return {**result, "answer": "abstain", "reason": "independent_source_confirms"}
