"""Bind a European Parliament written answer to its original question text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from bench import answer_specific_experiment_io as io

_DISTRIBUTION = "https://data.europarl.europa.eu/distribution/"
_MIRROR = "https://redmapl3.europarl.europa.eu/RedmapFront/media/"
_ID = re.compile(r"E-([1-9][0-9]?)-(20[0-9]{2})-([0-9]{6})")
_HEADER_ID = r"E-([0-9]{6})/(20[0-9]{2})"
_HEADER = re.compile(rf"(?:EN\s*)?(?:{_HEADER_ID}\s*)+")
_DATE = r"[0-9]{1,2}\.[0-9]{1,2}\.20[0-9]{2}"
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCX_BYTES = 2_000_000
_MAX_XML_BYTES = 1_000_000


@dataclass(frozen=True)
class EuropeanWrittenQuestion:
    reference: str
    submitted_on: date
    question_unit: str

    def __post_init__(self) -> None:
        match = _ID.fullmatch(self.reference)
        if (
            not match
            or int(match[3]) == 0
            or type(self.submitted_on) is not date
            or int(match[2]) != self.submitted_on.year
            or not self.question_unit.strip()
        ):
            raise ValueError("exact European Parliament question identity, date and text required")

    @property
    def document_reference(self) -> str:
        _, _, year, number = self.reference.split("-")
        return f"E-{number}/{year}"

    @property
    def question_url(self) -> str:
        ref = self.reference
        return f"{_DISTRIBUTION}reds_iMaQp/{ref}/{ref}_en.docx"

    @property
    def answer_url(self) -> str:
        ref = f"{self.reference}-ASW"
        return f"{_DISTRIBUTION}reds_iMaQp_Asw/{ref}/{ref}_en.docx"


@dataclass(frozen=True)
class EuropeanDocumentCapture:
    requested_url: str
    effective_url: str
    raw: bytes
    sha256: str

    def open(self, expected_url: str) -> ZipFile:
        mirror = expected_url.replace(_DISTRIBUTION, _MIRROR, 1)
        if self.requested_url != expected_url or self.effective_url not in (expected_url, mirror):
            raise ValueError("European Parliament capture belongs to a different document route")
        if len(self.raw) > _MAX_DOCX_BYTES or io._digest(self.raw) != self.sha256:
            raise ValueError("European Parliament document exceeds its size or SHA-256 pin")
        try:
            return ZipFile(BytesIO(self.raw))
        except BadZipFile as error:
            raise ValueError("invalid European Parliament Word document") from error


@dataclass(frozen=True)
class EuropeanWrittenReply:
    question: EuropeanWrittenQuestion
    question_references: tuple[str, ...]
    signed_on: date
    signer: str | None
    paragraphs: tuple[str, ...]
    footnotes: tuple[str, ...]
    question_sha256: str
    answer_sha256: str


def _xml(document: ZipFile, member: str) -> ET.Element:
    entries = [entry for entry in document.infolist() if entry.filename == member]
    if len(entries) != 1 or entries[0].file_size > _MAX_XML_BYTES:
        raise ValueError("invalid or oversized European Parliament Word content")
    try:
        return ET.fromstring(document.read(entries[0]))
    except (ET.ParseError, BadZipFile) as error:
        raise ValueError("invalid European Parliament Word text") from error


def _normalize(text: str) -> str:
    return " ".join(text.split())


def _paragraphs(element: ET.Element, *, show_notes: bool = False) -> tuple[str, ...]:
    rows = []
    for paragraph in element.iter(_WORD + "p"):
        parts = []
        for node in paragraph.iter():
            if node.tag == _WORD + "t":
                parts.append(node.text or "")
            elif node.tag in (_WORD + "br", _WORD + "tab", _WORD + "cr"):
                parts.append(" ")
            elif show_notes and node.tag == _WORD + "footnoteReference":
                parts.append(f" [{node.attrib.get(_WORD + 'id', '')}]")
        if row := _normalize("".join(parts)):
            rows.append(row)
    return tuple(rows)


def _footnotes(doc: ZipFile) -> tuple[str, ...]:
    path = "word/footnotes.xml"
    if path not in doc.namelist():
        return ()
    notes = []
    seen = set()
    for element in _xml(doc, path).findall(_WORD + "footnote"):
        ident = element.attrib.get(_WORD + "id", "")
        if not re.fullmatch(r"[1-9][0-9]*", ident):
            continue
        if ident in seen:
            raise ValueError("duplicate European Parliament footnote ID")
        seen.add(ident)
        if text := " ".join(_paragraphs(element)):
            notes.append(f"[{ident}] {text}")
    return tuple(notes)


def _read_date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()


def _signed_header(lines: tuple[str, ...], recipient: str) -> tuple[str, date, str | None, int]:
    if recipient == "to the Council":
        for index, line in enumerate(lines[:5]):
            if line == "Reply" and index + 1 < len(lines):
                dated = re.fullmatch(rf"\(({_DATE})\)", lines[index + 1])
                if dated:
                    return " ".join(lines[:index]), _read_date(dated[1]), None, index + 2
        raise ValueError("European Parliament Council reply lacks its dated heading")

    for index, line in enumerate(lines[:5]):
        lead, separator, first = line.partition("Answer given by ")
        if not separator:
            continue
        signing_lines = (first, *lines[index + 1 : index + 3])
        for end in range(1, len(signing_lines) + 1):
            signing = " ".join(signing_lines[:end]).strip()
            if match := re.fullmatch(rf"(.+?)\s*\(({_DATE})\)", signing):
                heading = " ".join((*lines[:index], lead)).strip()
                return heading, _read_date(match[2]), match[1], index + end
        raise ValueError("European Parliament answer lacks a signed date")
    raise ValueError("European Parliament answer lacks an exact written-answer heading")


def read_written_reply(
    question: EuropeanWrittenQuestion,
    *,
    original: EuropeanDocumentCapture,
    answer: EuropeanDocumentCapture,
) -> EuropeanWrittenReply:
    """Read a signed reply, including group membership and literal notes.

    The signature date describes the answer document. Availability by a past
    cutoff requires separate publication evidence.
    """
    with original.open(question.question_url) as document:
        question_lines = _paragraphs(_xml(document, "word/document.xml"))
    title = rf"Question for written answer {re.escape(question.document_reference)}(?:/rev\.[1-9][0-9]*)?"
    if len(question_lines) < 3 or not re.fullmatch(title, question_lines[0]):
        raise ValueError("European Parliament question header does not match")
    dates = [
        match[1]
        for line in question_lines
        if (match := re.fullmatch(rf"Submitted:\s*({_DATE})", line))
    ]
    if len(dates) != 1 or _read_date(dates[0]) != question.submitted_on:
        raise ValueError("European Parliament question submission date does not match")
    unit = _normalize(question.question_unit)
    if not any(unit in line for line in question_lines[1:-1]):
        raise ValueError("question unit is absent from the original European Parliament document")

    with answer.open(question.answer_url) as document:
        lines = _paragraphs(_xml(document, "word/document.xml"), show_notes=True)
        notes = _footnotes(document)
    heading, signed, signer, body_start = _signed_header(lines, question_lines[1])
    ids = tuple(match.group(0) for match in re.finditer(_HEADER_ID, heading))
    if (
        not _HEADER.fullmatch(heading)
        or question.document_reference not in ids
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("original question is outside the European Parliament answer header")

    body = lines[body_start:]
    if signed < question.submitted_on or not body:
        raise ValueError("European Parliament answer predates its question or has no body")
    return EuropeanWrittenReply(
        question, ids, signed, signer, body, notes, original.sha256, answer.sha256
    )
