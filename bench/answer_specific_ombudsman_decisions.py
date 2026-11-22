"""Read exact final European Ombudsman findings from matched publisher renditions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from typing import Literal

from bench import answer_specific_experiment_io as io
from bench.answer_specific_source_audit import Answer

_BASE = "https://www.ombudsman.europa.eu"
_CASE = r"(?:OI/)?[1-9][0-9]*/20[0-9]{2}/[A-Z]+"
_DMY = r"[0-9]{2}/[0-9]{2}/20[0-9]{2}"
_MAX_BYTES = 4_000_000
_CONCLUSION = re.compile(r"(?im)^\s*(?:#{1,6}\s+)?Conclusion(?:s|\(s\))?\s*$")
_SIGNATURE = re.compile(rf"(?m)^Strasbourg,\s*({_DMY})\s*$")
_RECORD = re.compile(
    rf"\bCase (?P<case>{_CASE}) - Opened on (?P<opened>{_DMY})"
    rf"(?: - Recommendation on (?P<recommended>{_DMY}))? - Decision on (?P<decided>{_DMY})"
    r" - Institution concerned (?P<metadata>.{1,240}?) - Country\b"
)
_FINDING_TAGS = {"no maladministration found": "no", "maladministration found": "yes"}
_NO = re.compile(
    r"(?:Based on the information provided in the complaint, )?"
    r"There (?:was|is|has been) no maladministration(?: by [^.!?]+)?[.]?",
    re.I,
)
_YES = re.compile(
    r"\b(?:(?:constitut(?:ed|es)|amount(?:ed|s) to(?: an instance of)?|was an instance of|"
    r"was a case of|and hence an instance of) maladministration|"
    r"the Ombudsman confirms (?:her|his) finding of maladministration in this case)[.]?$",
    re.I,
)
_CLOSE = re.compile(
    r"Based on the inquiry, the Ombudsman closes this case with the following (?:conclusions?|findings?)\b",
    re.I,
)
_LETTER_CLOSE = re.compile(
    r"(?:After careful analysis of all the information you provided with your complaint|"
    r"In view of the above),.{0,220}\bwe have decided to close the inquiry"
    r".{0,120}\bwith the following conclusion:$",
    re.I,
)


@dataclass(frozen=True)
class OmbudsmanDecision:
    identifier: int
    case_reference: str
    published_on: date

    def __post_init__(self) -> None:
        if (
            type(self.identifier) is not int
            or self.identifier < 1
            or not re.fullmatch(_CASE, self.case_reference)
            or type(self.published_on) is not date
        ):
            raise ValueError("exact Ombudsman document, case and publication date required")

    @property
    def url(self) -> str:
        return f"{_BASE}/en/decision/en/{self.identifier}"

    @property
    def pdf_url(self) -> str:
        return f"{_BASE}/export-pdf/en/{self.identifier}"


@dataclass(frozen=True)
class OmbudsmanCapture:
    url: str
    raw: bytes
    sha256: str

    def matching_bytes(self, expected_url: str) -> bytes:
        if self.url != expected_url:
            raise ValueError("Ombudsman capture belongs to a different document route")
        if len(self.raw) > _MAX_BYTES or io._digest(self.raw) != self.sha256:
            raise ValueError("Ombudsman capture exceeds size or SHA-256 pin")
        return self.raw


State = Literal[
    "explicit_finding",
    "source_missing",
    "unbound_case_header",
    "source_identity_conflict",
    "no_explicit_finding_tag",
    "conclusion_unresolved",
]


@dataclass(frozen=True)
class Finding:
    state: State
    answer: Answer = "abstain"
    decided_on: date | None = None
    exact_conclusion: str | None = None


def _day(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y").date()


def _normalize_title(text: str) -> str:
    return "".join(text.translate(str.maketrans("’‘“”", "''\"\"")).split())


def _pdf_record(raw: bytes) -> tuple[str, date, date, str, str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(BytesIO(raw))
        if not reader.pages:
            raise ValueError("missing Ombudsman PDF first page")
        text = " ".join(reader.pages[0].extract_text().split())
    except PdfReadError as error:
        raise ValueError("invalid Ombudsman decision PDF") from error
    matches = list(_RECORD.finditer(text))
    if len(matches) != 1:
        raise ValueError("Ombudsman PDF requires one current decision record")
    found = matches[0]
    heading = text[: found.start()].rstrip()
    if not heading.endswith(" Decision"):
        raise ValueError("Ombudsman PDF lacks its exact decision title")
    opened, decided = _day(found["opened"]), _day(found["decided"])
    if found["recommended"] and not opened <= _day(found["recommended"]) <= decided:
        raise ValueError("Ombudsman recommendation date is outside its inquiry")
    metadata = re.sub(r"\s+", " ", found["metadata"].replace("(", " ").replace(")", " ")).casefold()
    return (
        found["case"],
        opened,
        decided,
        metadata.strip(),
        heading.removesuffix(" Decision"),
    )


def _disposition(body: str, *, letter: bool) -> tuple[Answer, str] | None:
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", body) if p.strip()]
    closing = _LETTER_CLOSE if letter else _CLOSE
    starts = [index for index, row in enumerate(paragraphs) if closing.match(row)]
    if len(starts) != 1:
        return None
    findings: list[tuple[Answer, str]] = []
    for finding in paragraphs[starts[0] + 1 :]:
        if not (finding.startswith("**") and finding.endswith("**")):
            break
        text = finding.replace("**", "")
        if _NO.fullmatch(text):
            findings.append(("no", text))
        elif _YES.search(text) and not re.search(
            r"\b(?:alleg(?:ed|es)|argu(?:ed|es)|whether|might have|could have|not establish)\b",
            text,
            re.I,
        ):
            findings.append(("yes", text))
    if len({answer for answer, _ in findings}) != 1:
        return None
    return findings[0][0], " ".join(text for _, text in findings)


def read_finding(
    decision: OmbudsmanDecision, *, markdown: OmbudsmanCapture | None, pdf: OmbudsmanCapture | None
) -> Finding:
    """Release only a matching explicit disposition of the exact final decision."""
    if markdown is None or pdf is None:
        return Finding("source_missing")
    text = markdown.matching_bytes(decision.url + ".md").decode("utf-8")
    pdf_bytes = pdf.matching_bytes(decision.pdf_url)
    prologue, separator, body = text.partition("\n---\n")
    lines = prologue.splitlines()
    if (
        not separator
        or len(lines) != 4
        or not lines[0].startswith("# ")
        or lines[1] != "- Author: European Ombudsman"
        or lines[3] != f"- [URL]({decision.url})"
    ):
        raise ValueError("Ombudsman Markdown requires exact publication metadata")
    publication = re.fullmatch(r"- Date: (20[0-9]{2}-[0-9]{2}-[0-9]{2})T[^\n]+", lines[2])
    if publication is None or date.fromisoformat(publication[1]) != decision.published_on:
        return Finding("source_identity_conflict")
    if not re.search(rf"\(case {re.escape(decision.case_reference)}\)$", lines[0], re.I):
        return Finding("unbound_case_header")

    case, opened, decided, metadata, pdf_title = _pdf_record(pdf_bytes)
    if (
        case != decision.case_reference
        or not opened <= decided <= decision.published_on
        or _normalize_title(pdf_title) != _normalize_title(lines[0].removeprefix("# "))
    ):
        return Finding("source_identity_conflict")
    # The negative label ends in the positive label's suffix. Check it first.
    tag = next(
        (value for label, value in _FINDING_TAGS.items() if metadata.endswith(" " + label)), None
    )
    if tag is None:
        return Finding("no_explicit_finding_tag", decided_on=decided)

    conclusions = list(_CONCLUSION.finditer(body))
    signatures = list(_SIGNATURE.finditer(body))
    if len(signatures) != 1 or _day(signatures[0][1]) != decided:
        return Finding("source_identity_conflict")
    start = conclusions[0].end() if conclusions else 0
    if len(conclusions) > 1 or start >= signatures[0].start():
        return Finding("conclusion_unresolved", decided_on=decided)
    found = _disposition(body[start : signatures[0].start()], letter=not conclusions)
    if found is None or found[0] != tag:
        return Finding("conclusion_unresolved", decided_on=decided)
    return Finding("explicit_finding", found[0], decided, found[1])
