"""Resolve a V3 modality veto against a separate source-only first response."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_audit as source
from bench.answer_specific_v3_corroboration import GuardedProposalCapture

PROTOCOL = "answer-specific-v3-veto-confirmation-v1"


class VetoAssessment(source.Record):
    """An evaluator judgment bound to the two actual first replies."""

    challenge_request_sha256: source.Sha256
    challenge_raw_sha256: source.Sha256
    source_request_sha256: source.Sha256
    source_raw_sha256: source.Sha256
    verdict: Literal["same_dependency", "supports_candidate"]
    reason: source.Nonblank
    evidence_ids: tuple[str, ...] = Field(min_length=1)


def prepare_source_confirmation(
    proposal_request: dict[str, Any], *, review_id: str
) -> dict[str, Any]:
    v3.verify_proposal_request(proposal_request)
    if proposal_request["semantic_target"] is not None:
        raise ValueError("blind veto confirmation needs the literal original target")
    public = proposal_request["public"]
    if review_id == public["id"]:
        raise ValueError("blind veto confirmation requires a distinct review identity")
    return source.prepare_source_review({**public, "id": review_id})


def _veto_evidence(review: dict[str, Any], reason: str) -> set[str]:
    if reason in ("original_scope_narrowed", "original_scope_unresolved"):
        return set(review["scope_check"]["evidence_ids"])
    reply = review["challenge"]
    effects = {
        "answer_material_counterexample": "defeating_completion",
        "decisive_source_gap": "decisive_source_gap",
    }
    if reason in effects:
        return {
            citation
            for blocker in reply["blocker_assessments"]
            if blocker["effect"] == effects[reason]
            for citation in (
                blocker["evidence_ids"]
                + (blocker["defeating_completion"] or {}).get("evidence_ids", [])
            )
        }
    scope, kind = {
        "target_mismatch": ("target_alignment", "defect"),
        "target_unresolved": ("target_alignment", "concern"),
        "answer_defect": ("scenario_derivation", "defect"),
    }[reason]
    judgment = review["derived_judgments"][scope]
    issue_ids = set(judgment[f"{kind}_issue_ids"])
    blocker_ids = set(judgment["blocker_ids"]) if kind == "concern" else set()
    return {
        citation
        for entries, identity, ids in (
            (reply["issues"], "issue_id", issue_ids),
            (reply["blocker_assessments"], "blocker_id", blocker_ids),
        )
        for entry in entries
        if entry[identity] in ids
        for citation in entry["evidence_ids"]
    }


def confirm_veto(
    capture: GuardedProposalCapture,
    *,
    independent: source.SourceReviewCapture | None = None,
    assessment: VetoAssessment | None = None,
) -> dict[str, Any]:
    """Confirm the cited veto or restore the parent with whole-question support.

    Unresolved evidence leaves the hold pending. An assessment never flips
    the polarity. The original decision and both capture identities remain
    available for scoring and audit.
    """
    parent_request = qa._strict(capture.proposal_request)
    challenge = qa._strict(capture.challenge_request)
    expected = native.V3ChallengeInputs(
        capture.proposal_request,
        capture.proposal_reply,
        capture.proposal_receipt,
        v3.MODALITY_PROTOCOL,
    ).prepare()
    if io._canonical(expected) != capture.challenge_request:
        raise ValueError("veto confirmation needs the exact bound V3 modality challenge")
    native._check_reply_schema(
        challenge, capture.challenge_reply, capture.challenge_receipt, capture.challenge_request
    )
    proposal = v3.validate_proposal(parent_request, capture.proposal_reply)
    review = v3.validate_challenge(challenge, capture.challenge_reply)
    original = v3.reduce_answer(proposal, review)
    result = {
        "protocol": PROTOCOL,
        "answer": original["empirical_answer"],
        "original_decision": original,
        "challenge_receipt": capture.challenge_receipt,
    }
    if review["status"] != "valid" or original["empirical_answer"] != "abstain":
        if independent is not None or assessment is not None:
            raise ValueError("confirmation requires a valid semantic veto")
        return {**result, "reason": original["primary_reason"]}
    if independent is None:
        if assessment is not None:
            raise ValueError("assessment requires the bound source capture")
        return {**result, "reason": "source_review_unavailable"}

    request = qa._strict(independent.request_bytes)
    expected_source = prepare_source_confirmation(parent_request, review_id=request["public"]["id"])
    if io._canonical(expected_source) != independent.request_bytes:
        raise ValueError("confirmation requires a blind review of the exact original case")
    public = source.PublicCase.model_validate(challenge["public"])
    checked = source._check_review(independent, public, {})
    raw = source.SourceReviewReply.model_validate(qa._strict(independent.raw_reply))
    result.update(
        source_receipt=checked["receipt"], source_answer=raw.answer, source_basis=raw.basis
    )
    if assessment is None:
        return {**result, "reason": "dependency_unresolved"}
    if (
        assessment.source_request_sha256 != checked["receipt"]["request_sha256"]
        or assessment.source_raw_sha256 != checked["receipt"]["raw_sha256"]
        or assessment.challenge_request_sha256 != capture.challenge_receipt["request_sha256"]
        or assessment.challenge_raw_sha256 != capture.challenge_receipt["raw_sha256"]
    ):
        raise ValueError("dependency assessment belongs to different first captures")
    citations = set(assessment.evidence_ids)
    policy_citations = {
        entry["citation_id"]
        for entry in request["citation_catalog"]
        if entry["source"] == "policy_text"
    }
    if len(citations) != len(assessment.evidence_ids) or not citations <= (
        set(raw.evidence_ids) & policy_citations
    ):
        raise ValueError("assessment needs unique policy citations used by the source review")

    result["assessment"] = assessment.model_dump(mode="json")
    polarity = original["proposed_answer"]
    if assessment.verdict == "supports_candidate":
        if raw.answer != polarity:
            raise ValueError("the source review must independently support the original polarity")
        return {**result, "answer": polarity, "reason": "veto_rebutted"}
    if raw.answer == polarity or raw.basis == "unresolved_other":
        raise ValueError("the source review must independently identify a material dependency")
    if not citations <= _veto_evidence(review, original["primary_reason"]):
        raise ValueError("operative policy must also be cited for the proposed veto")
    return {**result, "reason": "veto_confirmed"}
