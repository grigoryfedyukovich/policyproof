"""Check for unsupported negatives caused by policy silence."""

from __future__ import annotations

from typing import Any

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_scope_confirmation as confirmation
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-negative-evidence-v1"
INTRO = b"""Independently answer the complete original question from the supplied public inputs.
A NO requires a cited prohibition, an expressly exclusive rule, or a known failed
prerequisite that rules out the exact action. A listed substitute does not establish
that the requested action is unavailable. Policy silence is a missing_rule abstention.
When the scenario establishes an applicable blocker, answer no. Preserve the requested
person, object, procedure and timing. Return one response_schema JSON object. No tools.
"""


def _parent(prediction: source.SourceReviewCapture) -> dict[str, Any]:
    parent = verification.prepare_verification(
        prediction.request_bytes, prediction.raw_reply, prediction.trusted_receipt
    )
    if parent["candidate"]["answer"] != "no":
        raise ValueError("negative evidence review requires an original NO")
    return parent


def prepare_negative_evidence(
    prediction: source.SourceReviewCapture, *, source_id: str
) -> tuple[bytes, bytes]:
    request = confirmation.prepare_scope_confirmation(_parent(prediction), source_id=source_id)
    encoded = io._canonical(request)
    return encoded, INTRO + encoded


def assess_policy_silence(
    prediction: source.SourceReviewCapture,
    first: source.SourceReviewCapture,
    second: source.SourceReviewCapture,
    *,
    first_stdin: bytes,
    second_stdin: bytes,
) -> dict[str, Any]:
    """Apply a missing-rule veto only after separate source reviews agree."""
    parent = _parent(prediction)
    original = source.PublicCase.model_validate(parent["public"])
    ids, judgments = [], []
    for capture, stdin in ((first, first_stdin), (second, second_stdin)):
        request = qa._strict(capture.request_bytes)
        alias = request["public"]["id"]
        expected = io._canonical(confirmation.prepare_scope_confirmation(parent, source_id=alias))
        if expected != capture.request_bytes or stdin != INTRO + expected:
            raise ValueError("negative evidence review must use the sealed original-input prompt")
        ids.append(alias)
        source._check_review(capture, original, {})
        judgments.append(source.SourceReviewReply.model_validate(qa._strict(capture.raw_reply)))
    if len(set(ids)) != 2:
        raise ValueError("negative evidence requires distinct source reviewers")
    catalog = qa.legacy._citation_map(parent)
    cited = set(judgments[0].evidence_ids) & set(judgments[1].evidence_ids)
    shared_policy = sorted(c for c in cited if catalog[c]["source"] == "policy_text")
    confirmed = bool(shared_policy) and all(
        reply.answer == "abstain" and reply.basis == "missing_rule" for reply in judgments
    )
    return {
        "protocol": PROTOCOL,
        "answer": "abstain" if confirmed else "no",
        "reason": "independent_reviews_confirm_missing_rule"
        if confirmed
        else "missing_rule_unconfirmed",
        "source_receipts": [first.trusted_receipt, second.trusted_receipt],
        "shared_policy_evidence_ids": shared_policy,
    }
