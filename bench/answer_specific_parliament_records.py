"""Bind a UK Parliament written answer to its exact published question and edition."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review_v3 as review
from bench import answer_specific_source_audit as source
from bench.answer_specific_catalogue_records import load_json

House = Literal["Commons", "Lords"]
_UIN = {"Commons": r"[1-9][0-9]*", "Lords": r"HL[1-9][0-9]*"}
_QUESTION_URL = "https://questions-statements.parliament.uk/written-questions/detail"


@dataclass(frozen=True)
class WrittenQuestion:
    house: House
    tabled_date: date
    uin: str
    text: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.house, str)
            or self.house not in _UIN
            or not isinstance(self.uin, str)
            or not re.fullmatch(_UIN[self.house], self.uin)
        ):
            raise ValueError("written question UIN must match its house")
        if (
            type(self.tabled_date) is not date
            or not isinstance(self.text, str)
            or not self.text.strip()
        ):
            raise ValueError("written question requires its tabling date and full text")

    @property
    def url(self) -> str:
        return f"{_QUESTION_URL}/{self.tabled_date.isoformat()}/{self.uin}"


@dataclass(frozen=True)
class WrittenAnswer:
    answering_body: str
    published_date: date
    text: str
    corrected: bool


AnswerStatus = Literal[
    "available",
    "withdrawn",
    "interim",
    "unanswered",
    "before_publication",
    "missing_text",
    "missing_original_edition",
]


@dataclass(frozen=True)
class AnswerAvailability:
    status: AnswerStatus
    answer: WrittenAnswer | None = None


def _published_date(value: object) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("invalid date in written question record")
    return datetime.fromisoformat(value).date()


def inspect_answer(
    raw: bytes,
    question: WrittenQuestion,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
) -> AnswerAvailability:
    """Distinguish publisher reply states after checking the exact question.

    If a cutoff predates the correction, use the archived original answer
    within that cutoff. Withdrawal and interim flags describe the snapshot.
    """
    if as_of is not None and type(as_of) is not date:
        raise ValueError("written answer cutoff must be a calendar date")
    payload = load_json(raw, snapshot_sha256)
    row = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(row, dict):
        raise ValueError("written answer requires a question detail response")
    if (
        row.get("house") != question.house
        or row.get("uin") != question.uin
        or _published_date(row.get("dateTabled")) != question.tabled_date
        or row.get("questionText") != question.text
    ):
        raise ValueError("written answer belongs to a different question")

    unpublished = all(
        field in row and row[field] is None
        for field in ("dateAnswered", "dateAnswerCorrected", "answerText")
    )
    for flag in ("isWithdrawn", "answerIsHolding", "answerIsCorrection"):
        if unpublished and flag != "isWithdrawn" and flag in row and row[flag] is None:
            continue
        if type(row.get(flag)) is not bool:
            raise ValueError(f"written question requires a Boolean {flag}")
    if row["isWithdrawn"]:
        return AnswerAvailability("withdrawn")
    if row["answerIsHolding"]:
        return AnswerAvailability("interim")

    answered = _published_date(row.get("dateAnswered"))
    revised = _published_date(row.get("dateAnswerCorrected"))
    if (row["answerIsCorrection"] is True) != (revised is not None) or (
        revised is not None and (answered is None or revised < answered)
    ):
        raise ValueError("written answer correction has inconsistent dates")
    if answered is None:
        return AnswerAvailability("unanswered")
    if answered < question.tabled_date:
        raise ValueError("written answer predates its question")
    if as_of is not None and as_of < answered:
        return AnswerAvailability("before_publication")

    text = row.get("answerText")
    correction = revised is not None
    published = revised or answered
    earlier_edition = revised is not None and as_of is not None and as_of < revised
    if earlier_edition:
        text, published, correction = row.get("originalAnswerText"), answered, False
    if text is None or (isinstance(text, str) and not text.strip()):
        return AnswerAvailability("missing_original_edition" if earlier_edition else "missing_text")
    body = row.get("answeringBodyName")
    if not isinstance(text, str) or not isinstance(body, str) or not body.strip():
        raise ValueError("written answer requires answer text and the issuing department")
    return AnswerAvailability("available", WrittenAnswer(body, published, text, correction))


def read_answer(
    raw: bytes,
    question: WrittenQuestion,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
) -> WrittenAnswer | None:
    """Extract a substantive answer from one caller-verified detail response."""
    return inspect_answer(raw, question, snapshot_sha256=snapshot_sha256, as_of=as_of).answer


def _review_context(
    public: dict[str, Any],
    question: WrittenQuestion,
    raw: bytes,
    *,
    snapshot_sha256: str,
    as_of: date | None,
) -> tuple[dict[str, Any], int] | None:
    original = source.PublicCase.model_validate(public)
    if original.question != question.text:
        raise ValueError("source review must retain the complete written question")
    answer = read_answer(raw, question, snapshot_sha256=snapshot_sha256, as_of=as_of)
    if answer is None:
        return None
    edition = "corrected" if answer.corrected else "original"
    prefix = (
        f"{original.policy_text}\n\n"
        f"UK Parliament written answer {question.uin} ({question.house})\n"
        f"Question tabled {question.tabled_date.isoformat()}\n"
        f"{edition.capitalize()} answer published {answer.published_date.isoformat()}\n"
        f"Answering body {answer.answering_body}\n"
        f"Source {question.url}\n"
        f"Snapshot SHA-256 {snapshot_sha256}\n\n"
    )
    return {**original.model_dump(), "policy_text": prefix + answer.text}, len(prefix)


def prepare_review(
    public: dict[str, Any],
    question: WrittenQuestion,
    raw: bytes,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
) -> dict[str, Any] | None:
    """Prepare a source-only review with the exact answer as additional evidence."""
    context = _review_context(public, question, raw, snapshot_sha256=snapshot_sha256, as_of=as_of)
    return None if context is None else source.prepare_source_review(context[0])


def _body_citations(request: dict[str, Any], body_start: int) -> set[str]:
    return {
        row["citation_id"]
        for row in request["citation_catalog"]
        if row["source"] == "policy_text" and row["start"] >= body_start
    }


def check_review(
    public: dict[str, Any],
    question: WrittenQuestion,
    raw: bytes,
    capture: source.SourceReviewCapture,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Verify that a binary source review cites the actual answer body.

    The cited content still needs semantic assessment against the original
    question. An abstention may cite the missing context or source limitation.
    """
    context = _review_context(public, question, raw, snapshot_sha256=snapshot_sha256, as_of=as_of)
    if context is None:
        raise ValueError("no written answer edition available for this review")
    expanded, body_start = context
    request = source.prepare_source_review(expanded)
    if io._canonical(request) != capture.request_bytes:
        raise ValueError("review belongs to a different question or written answer edition")
    result = source._check_review(capture, source.PublicCase.model_validate(expanded), {})
    if result["answer"] == "abstain":
        return result
    reply = source.SourceReviewReply.model_validate(qa._strict(capture.raw_reply))
    if _body_citations(request, body_start).isdisjoint(reply.evidence_ids):
        raise ValueError("binary source review must cite the written answer body")
    return result


def _proposal_request(
    expanded: dict[str, Any], snapshot_sha256: str, as_of: date | None
) -> dict[str, Any]:
    snapshot = {
        "kind": "parliament-written-answer-snapshot-v1",
        "sha256": snapshot_sha256,
        "as_of": as_of.isoformat() if as_of is not None else None,
    }
    request = review.prepare_proposal(
        expanded, source_snapshot_identity=io._digest(io._canonical(snapshot))
    )
    io.check_model_request(request)
    return request


def prepare_proposal(
    public: dict[str, Any],
    question: WrittenQuestion,
    raw: bytes,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
) -> dict[str, Any] | None:
    """Use the exact published answer to prepare an independently reviewable proposal."""
    context = _review_context(public, question, raw, snapshot_sha256=snapshot_sha256, as_of=as_of)
    return None if context is None else _proposal_request(context[0], snapshot_sha256, as_of)


def check_proposal(
    public: dict[str, Any],
    question: WrittenQuestion,
    raw: bytes,
    *,
    snapshot_sha256: str,
    as_of: date | None = None,
    request_bytes: bytes,
    reply_bytes: bytes,
    trusted_receipt: dict[str, Any],
) -> dict[str, Any]:
    """Bind a V3 first reply and require a binary's decisive grounds to cite the answer."""
    context = _review_context(public, question, raw, snapshot_sha256=snapshot_sha256, as_of=as_of)
    if context is None:
        raise ValueError("no written answer edition available for this proposal")
    expanded, body_start = context
    request = _proposal_request(expanded, snapshot_sha256, as_of)
    if io._canonical(request) != request_bytes:
        raise ValueError("proposal belongs to a different question or written answer edition")
    io.verify_capture_receipt(trusted_receipt, request_bytes=request_bytes, reply_bytes=reply_bytes)
    result = review.validate_proposal(request, reply_bytes)
    if result["status"] == "valid":
        proposal = result["proposal"]
        if proposal["answer"] in {"yes", "no"}:
            decisive_citations = {
                citation_id
                for index in proposal["decisive_ground_indices"]
                for citation_id in proposal["grounds"][index]["evidence_ids"]
            }
            if _body_citations(request, body_start).isdisjoint(decisive_citations):
                raise ValueError("binary proposal must cite the written answer body in its support")
    return result
