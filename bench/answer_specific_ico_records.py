"""Corroborate an ICO notice's published disposition against its linked ruling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from html import unescape
from io import BytesIO
from typing import Any, Literal

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

_HOST = "https://ico.org.uk"
_NOTICE = r"IC-[0-9]+-[A-Z0-9]{4}"
_LOCATOR = r"[0-9]+(?:\s*\([0-9A-Za-z]+\))*"
_DETAIL = re.compile(
    rf"https://ico\.org\.uk/action-weve-taken/decision-notices/"
    rf"[0-9]{{4}}/(?:0[1-9]|1[0-2])/({_NOTICE.lower()})/"
)
_PATH_TAG = r'<further-Reading\b[^>]*\bx-href="(/media2/[a-z0-9]+/[^"/]+\.pdf)"'
_TAGS: dict[str, source.Answer] = {
    "Upheld": "yes",
    "Not upheld": "no",
    "Partly upheld": "abstain",
}
DispositionScope = Literal["unspecified", "any_part", "entire"]
_PARTLY_UPHELD: dict[DispositionScope, source.Answer] = {
    "unspecified": "abstain",
    "any_part": "yes",
    "entire": "no",
}


@dataclass(frozen=True)
class NoticeSection:
    notice_id: str
    decision_date: date
    section: str
    url: str
    disposition_scope: DispositionScope = "unspecified"

    def __post_init__(self) -> None:
        path = _DETAIL.fullmatch(self.url)
        if path is None or path[1].upper() != self.notice_id or type(self.decision_date) is not date:
            raise ValueError("exact ICO notice identity, date and publisher route required")
        if not re.fullmatch(rf"(?:FOI|EIR) {_LOCATOR}", self.section):
            raise ValueError("exact ICO section locator required")
        if self.disposition_scope not in ("unspecified", "any_part", "entire"):
            raise ValueError("invalid ICO disposition scope")

    @property
    def question(self) -> str:
        regime, locator = self.section.split(" ", 1)
        law = (
            f"section {locator} of the Freedom of Information Act"
            if regime == "FOI"
            else f"regulation {locator} of the Environmental Information Regulations"
        )
        extent = {
            "unspecified": "the complaint",
            "any_part": "any part of the complaint",
            "entire": "the complaint in full",
        }[self.disposition_scope]
        return (
            f"In decision notice {self.notice_id} dated {self.decision_date.isoformat()}, "
            f"did the Information Commissioner uphold {extent} under {law}?"
        )


@dataclass(frozen=True)
class NoticeCapture:
    """Caller-pinned bytes from the official detail page and linked attachment."""

    detail: bytes
    detail_sha256: str
    ruling: bytes | None = None
    ruling_sha256: str | None = None
    ruling_url: str | None = None


EvidenceState = Literal[
    "eligible",
    "section_unlisted",
    "partly_upheld",
    "ruling_missing",
    "notice_identity_conflict",
    "decision_date_conflict",
    "ruling_section_unmatched",
]


@dataclass(frozen=True)
class NoticeEvidence:
    state: EvidenceState
    tag_answer: source.Answer | None
    ruling_text: str = ""


@dataclass(frozen=True)
class NoticeDisposition:
    answer: source.Answer
    status: str


def _unique(pattern: str, text: str, *, field: str) -> str:
    values = [match[1] for match in re.finditer(pattern, text, re.MULTILINE | re.DOTALL)]
    if len(values) != 1:
        raise ValueError(f"ICO source requires exactly one {field}")
    return unescape(values[0]).strip()


def _date(text: str) -> date:
    return datetime.strptime(text, "%d %B %Y").date()


def _check_pin(raw: bytes, pin: str | None, *, field: str) -> None:
    if not isinstance(raw, bytes) or io._digest(raw) != pin:
        raise ValueError(f"ICO {field} bytes do not match their SHA-256 pin")


def _tag(target: NoticeSection, html: str) -> source.Answer | None:
    tags = _unique(
        r'<span>Decision\(s\)</span>\s*<strong[^>]*>(.*?)</strong>',
        html,
        field="decision tag block",
    )
    fields = {}
    for item in tags.split(","):
        section, _, status = item.strip().partition(": ")
        if not section or status not in _TAGS or section in fields:
            raise ValueError("ICO decision tag block contains an invalid or duplicate row")
        fields[section] = _TAGS[status]
    answer = fields.get(target.section)
    if answer == "abstain":
        return _PARTLY_UPHELD[target.disposition_scope]
    return answer


def _matching_section(text: str, target: NoticeSection) -> bool:
    family, locator = target.section.split(" ", 1)
    term = "sections?" if family == "FOI" else "regulations?"
    separator = r"(?:\s*,\s*|\s+and\s+|\s+or\s+)"
    pattern = rf"\b{term}\s+({_LOCATOR}(?:{separator}{_LOCATOR})*)"
    normalized = re.sub(r"\s+", "", locator).casefold()
    return any(
        token == normalized or token.startswith(normalized + "(")
        for group in re.findall(pattern, text, re.IGNORECASE)
        for raw in re.findall(_LOCATOR, group)
        for token in (re.sub(r"\s+", "", raw).casefold(),)
    )


def inspect_evidence(target: NoticeSection, capture: NoticeCapture) -> NoticeEvidence:
    """Check exact identity and section presence without inferring a PDF finding."""
    _check_pin(capture.detail, capture.detail_sha256, field="detail")
    html = capture.detail.decode()
    url = _unique(r'<meta property="og:url" content="([^"]+)"', html, field="canonical URL")
    dated = _date(
        _unique(r"<span>Date</span>\s*<strong[^>]*>(.*?)</strong>", html, field="decision date")
    )
    if (url, dated) != (target.url, target.decision_date):
        raise ValueError("ICO detail belongs to a different notice or decision date")
    tag = _tag(target, html)
    if tag is None:
        return NoticeEvidence("section_unlisted", None)
    if tag == "abstain":
        return NoticeEvidence("partly_upheld", tag)
    if capture.ruling is None:
        return NoticeEvidence("ruling_missing", tag)

    path = _unique(_PATH_TAG, html, field="ruling link")
    if (
        not path.endswith(f"/{target.notice_id.lower()}.pdf")
        or capture.ruling_url != _HOST + path
    ):
        raise ValueError("ICO ruling URL does not match the attached notice")
    _check_pin(capture.ruling, capture.ruling_sha256, field="ruling")
    from pypdf import PdfReader

    pages = [page.extract_text() for page in PdfReader(BytesIO(capture.ruling)).pages]
    if not pages:
        raise ValueError("ICO ruling has no readable decision page")
    reference = _unique(
        rf"(?i)^[ \t]*Reference:[ \t]+({_NOTICE})[ \t]*$", pages[0], field="ruling ID"
    ).upper()
    if reference != target.notice_id:
        return NoticeEvidence("notice_identity_conflict", tag)
    ruling_day = _date(
        _unique(r"^[ \t]*Date:[ \t]+([^\n]+)", pages[0], field="ruling date")
    )
    if ruling_day != target.decision_date:
        return NoticeEvidence("decision_date_conflict", tag)
    text = "\n\n".join(pages)
    if not _matching_section(text, target):
        return NoticeEvidence("ruling_section_unmatched", tag)
    return NoticeEvidence("eligible", tag, text)


def _review_request(
    target: NoticeSection, capture: NoticeCapture, evidence: NoticeEvidence, review_id: str
) -> tuple[dict[str, Any], set[str]]:
    prefix = (
        f"ICO decision notice {target.notice_id}\n"
        f"Decision date {target.decision_date.isoformat()}\n"
        f"Ruling {capture.ruling_url}\n"
        f"Ruling SHA-256 {capture.ruling_sha256}\n\n"
    )
    request = source.prepare_source_review(
        {
            "id": review_id,
            "question": target.question,
            "scenario": (
                "Determine the Commissioner's published decision for the named provision. "
                "Cite the ruling's discussion of that exact provision and its disposition."
            ),
            "policy_text": prefix + evidence.ruling_text,
        }
    )
    ruling_citations = {
        row["citation_id"]
        for row in request["citation_catalog"]
        if row["source"] == "policy_text"
        and row["start"] >= len(prefix)
        and _matching_section(row["quote"], target)
    }
    return request, ruling_citations


def prepare_ruling_review(
    target: NoticeSection, capture: NoticeCapture, *, review_id: str
) -> dict[str, Any] | None:
    """Seal a PDF-only source review without showing the index tag."""
    evidence = inspect_evidence(target, capture)
    if evidence.state != "eligible":
        return None
    return _review_request(target, capture, evidence, review_id)[0]


def corroborate_disposition(
    target: NoticeSection,
    capture: NoticeCapture,
    *,
    review_id: str,
    review: source.SourceReviewCapture | None = None,
    scope: source.ScopeAssessment | None = None,
) -> NoticeDisposition:
    """Release the publisher's tag only with matching whole-section evidence."""
    evidence = inspect_evidence(target, capture)
    if evidence.state != "eligible":
        return NoticeDisposition("abstain", evidence.state)
    if review is None or scope is None:
        return NoticeDisposition("abstain", "ruling_review_missing")
    request, ruling_citations = _review_request(target, capture, evidence, review_id)
    if io._canonical(request) != review.request_bytes:
        raise ValueError("ICO ruling review belongs to a different notice, section or snapshot")
    if scope.request_sha256 != review.trusted_receipt["request_sha256"]:
        raise ValueError("ICO scope assessment belongs to a different ruling review")
    checked = source._check_review(
        review, source.PublicCase.model_validate(request["public"]), {scope.request_sha256: scope}
    )
    if scope.scope != "full_question":
        return NoticeDisposition("abstain", "ruling_review_scope_unresolved")
    if checked["answer"] == "abstain":
        return NoticeDisposition("abstain", "ruling_review_abstained")
    reply = source.SourceReviewReply.model_validate(qa._strict(review.raw_reply))
    if ruling_citations.isdisjoint(reply.evidence_ids) or ruling_citations.isdisjoint(
        scope.evidence_ids
    ):
        raise ValueError("ICO binary corroboration must cite the ruling body for this section")
    if reply.answer != evidence.tag_answer:
        return NoticeDisposition("abstain", "ruling_tag_conflict")
    return NoticeDisposition(reply.answer, "corroborated")
