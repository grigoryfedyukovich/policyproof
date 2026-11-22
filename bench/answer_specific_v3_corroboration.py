"""Qualify a V3 first polarity using two independently scoped source reviews."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from bench import answer_specific_challenge_v31 as atomic
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_audit as source

PROTOCOL = "answer-specific-v3-source-corroboration-v1"
SOURCE_ANSWER_PROTOCOL = "answer-specific-scoped-source-answer-v1"


@dataclass(frozen=True)
class GuardedProposalCapture:
    """The captured first proposal and its bound atomic challenge."""

    proposal_request: bytes
    proposal_reply: bytes
    proposal_receipt: dict[str, Any]
    challenge_request: bytes
    challenge_reply: bytes
    challenge_receipt: dict[str, Any]


@dataclass(frozen=True)
class SourceReviewTimeout:
    """A closed no-reply slot and its trusted registration and terminal pins."""

    request_bytes: bytes
    terminal_bytes: bytes
    event_bytes: bytes
    request_sha256: str
    terminal_sha256: str


def _audit_reviews(
    public: source.PublicCase,
    reviews: tuple[source.SourceReviewCapture | None, source.SourceReviewCapture | None],
    assessments: Sequence[source.ScopeAssessment],
) -> tuple[dict[str, Any], dict[str, set[str]]]:
    policy_evidence = {}
    for capture in reviews:
        if capture is None:
            continue
        request = qa._strict(capture.request_bytes)
        source.verify_source_review_request(request)
        if request["public"]["id"] == public.id:
            raise ValueError("source corroboration requires a separate review identity")
        policy_evidence[io._digest(capture.request_bytes)] = {
            entry["citation_id"]
            for entry in request["citation_catalog"]
            if entry["source"] == "policy_text"
        }
    audit = source.score_source_audit(
        [source.SourceAuditCase(public, "source corroboration", {}, reviews)],
        list(assessments),
        expected_case_ids=(public.id,),
        collection_closed=True,
    )["cases"][public.id]
    return audit, policy_evidence


def _has_whole_policy_support(
    review: dict[str, Any], policy_evidence: dict[str, set[str]]
) -> bool:
    assessment = review["assessment"]
    return (
        assessment is not None
        and assessment["scope"] == "full_question"
        and not policy_evidence[review["receipt"]["request_sha256"]].isdisjoint(
            assessment["evidence_ids"]
        )
    )


def _guarded_answer(
    public: source.PublicCase, capture: GuardedProposalCapture
) -> dict[str, Any]:
    io.verify_capture_receipt(
        capture.proposal_receipt,
        request_bytes=capture.proposal_request,
        reply_bytes=capture.proposal_reply,
    )
    request = qa._strict(capture.proposal_request)
    if request["public"] != public.model_dump(mode="json"):
        raise ValueError("guarded proposal belongs to a different original case")
    proposal = v3.validate_proposal(request, capture.proposal_reply)
    if proposal["status"] != "valid" or proposal["proposal"]["answer"] == "abstain":
        return v3.reduce_answer(proposal)
    io.verify_capture_receipt(
        capture.challenge_receipt,
        request_bytes=capture.challenge_request,
        reply_bytes=capture.challenge_reply,
    )
    challenge = qa._strict(capture.challenge_request)
    expected = atomic.prepare_challenge(request, proposal, protocol=challenge["protocol"])
    if io._canonical(expected) != capture.challenge_request:
        raise ValueError("challenge does not bind the exact guarded proposal")
    return v3.reduce_answer(proposal, atomic.validate_challenge(challenge, capture.challenge_reply))


def _is_response_free_timeout(
    public: source.PublicCase, review_id: str, timeout: SourceReviewTimeout
) -> bool:
    if (
        io._digest(timeout.request_bytes) != timeout.request_sha256
        or io._digest(timeout.terminal_bytes) != timeout.terminal_sha256
    ):
        raise ValueError("timeout capture differs from the frozen source slot")
    request = qa._strict(timeout.request_bytes)
    source.verify_source_review_request(request)
    opaque_id = request["public"]["id"]
    if opaque_id in (public.id, review_id) or request["public"] != {
        **public.model_dump(mode="json"),
        "id": opaque_id,
    }:
        raise ValueError("timeout needs a distinct source review of the exact original case")
    terminal = qa._strict(timeout.terminal_bytes)
    if io._digest(timeout.event_bytes) != terminal["event_sha256"]:
        raise ValueError("timeout events differ from the terminal pin")
    return (
        terminal.get("status") == "failure"
        and terminal.get("error") == "request_timeout"
        and terminal.get("accepted_transport") is False
        and terminal.get("quota") is False
        and terminal.get("tool_activity") == []
        and "receipt" not in terminal
        and "exit_code" in terminal
        and terminal["exit_code"] is None
        and [qa._strict(line)["type"] for line in timeout.event_bytes.splitlines()]
        == ["thread.started", "turn.started"]
    )


def qualify_source_answer(
    public: source.PublicCase,
    *,
    reviews: tuple[source.SourceReviewCapture | None, source.SourceReviewCapture | None],
    assessments: Sequence[source.ScopeAssessment],
    guarded: GuardedProposalCapture | None = None,
    timeout: SourceReviewTimeout | None = None,
) -> dict[str, Any]:
    """Derive a source answer from scoped first captures, independent of the proposal.

    A registered response-free timeout allows the remaining scoped binary
    to be confirmed by a separately captured proposal and exact challenge.
    A disagreement or scope failure leaves the question open.
    """
    audit, policy_evidence = _audit_reviews(public, reviews, assessments)
    classification = audit["classification"]
    result = {
        "protocol": SOURCE_ANSWER_PROTOCOL,
        "public_sha256": io._digest(io._canonical(public.model_dump(mode="json"))),
        "answer": "abstain",
        "reason": "source_scope_unresolved",
        "source_classification": classification,
        "source_reviews": audit["reviews"],
    }
    if classification in ("yes", "no"):
        if all(_has_whole_policy_support(item, policy_evidence) for item in audit["reviews"]):
            return {**result, "answer": classification, "reason": "source_consensus"}
        return {**result, "reason": "policy_evidence_unverified"}
    if (
        classification != "failure"
        or guarded is None
        or timeout is None
        or len(audit["reviews"]) != 1
    ):
        return result
    (review,) = audit["reviews"]
    polarity = review["answer"]
    if polarity == "abstain" or not _has_whole_policy_support(review, policy_evidence):
        return result
    if not _is_response_free_timeout(public, review["review_id"], timeout):
        return {**result, "reason": "source_failure_unqualified"}
    guard = _guarded_answer(public, guarded)
    if guard["primary_reason"] != "retained" or guard["empirical_answer"] != polarity:
        return {**result, "reason": "guarded_answer_unconfirmed"}
    return {
        **result,
        "answer": polarity,
        "reason": "one_source_and_bound_challenge",
        "guarded_proposal_receipt": guarded.proposal_receipt,
        "guarded_challenge_receipt": guarded.challenge_receipt,
        "source_timeout_request_sha256": timeout.request_sha256,
        "source_timeout_terminal_sha256": timeout.terminal_sha256,
    }


def corroborate_proposal(
    request_bytes: bytes,
    reply_bytes: bytes,
    trusted_proposal_receipt: dict[str, Any],
    *,
    reviews: tuple[source.SourceReviewCapture | None, source.SourceReviewCapture | None],
    assessments: Sequence[source.ScopeAssessment],
) -> dict[str, Any]:
    """Confirm the first polarity with two whole-question source assessments.

    Each independent reviewer receives the exact original inputs under a
    separate ID. The evaluator binds its scope judgments to the actual first
    replies and operative policy citations. The result describes independent
    evidence for the same polarity and leaves the original challenge result
    available to callers.
    """
    io.verify_capture_receipt(
        trusted_proposal_receipt, request_bytes=request_bytes, reply_bytes=reply_bytes
    )
    request = qa._strict(request_bytes)
    checked = v3.validate_proposal(request, reply_bytes)
    result: dict[str, Any] = {
        "protocol": PROTOCOL,
        "proposal_request_sha256": trusted_proposal_receipt["request_sha256"],
        "proposal_raw_sha256": trusted_proposal_receipt["raw_sha256"],
        "answer": "abstain",
    }
    if checked["status"] != "valid":
        return {**result, "reason": "proposal_invalid"}
    polarity = checked["proposal"]["answer"]
    if polarity == "abstain":
        return {**result, "reason": "proposal_abstained"}

    public = source.PublicCase.model_validate(request["public"])
    audit, policy_evidence = _audit_reviews(public, reviews, assessments)
    classification = audit["classification"]
    result.update(source_classification=classification, source_reviews=audit["reviews"])
    if classification not in ("yes", "no"):
        return {**result, "reason": "source_scope_unresolved"}
    if polarity != classification:
        return {**result, "reason": "source_disagrees"}
    if not all(_has_whole_policy_support(item, policy_evidence) for item in audit["reviews"]):
        return {**result, "reason": "policy_evidence_unverified"}
    return {**result, "answer": polarity, "reason": "source_corroborated"}
