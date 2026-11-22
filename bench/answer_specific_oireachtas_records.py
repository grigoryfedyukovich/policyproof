"""Read an exact Dáil written question and its recorded reply from the public API."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

from bench.answer_specific_catalogue_records import load_json

_API = "https://api.oireachtas.ie/v1/questions"
_DATA = "https://data.oireachtas.ie"
_SECTION = re.compile(r"dbsect_[1-9][0-9]*")


@dataclass(frozen=True)
class DailWrittenQuestion:
    sitting_date: date
    number: int
    text: str

    def __post_init__(self) -> None:
        if (
            type(self.sitting_date) is not date
            or type(self.number) is not int
            or self.number < 1
            or not isinstance(self.text, str)
            or not self.text.strip()
        ):
            raise ValueError("Dáil written question requires its sitting, exact number and text")

    @property
    def uri(self) -> str:
        return f"{_DATA}{self.question_path}"

    @property
    def question_path(self) -> str:
        return f"/ie/oireachtas/question/{self.sitting_date.isoformat()}/pq_{self.number}"

    @property
    def answer_url(self) -> str:
        query = urlencode({"question_id": self.question_path, "show_answers": "true"})
        return f"{_API}?{query}"

    def index_url(self, *, skip: int = 0) -> str:
        if type(skip) is not int or skip < 0:
            raise ValueError("question index offset must be a nonnegative integer")
        day = self.sitting_date.isoformat()
        args: dict[str, str | int] = {
            "date_start": day,
            "date_end": day,
            "qtype": "written",
            "show_answers": "false",
            "limit": 1000,
        }
        if skip:
            args["skip"] = skip
        return f"{_API}?{urlencode(args)}"


@dataclass(frozen=True)
class DailCapture:
    url: str
    raw: bytes
    sha256: str

    def rows(self, expected_url: str) -> list[dict[str, Any]]:
        if self.url != expected_url:
            raise ValueError("Dáil capture belongs to a different publisher route")
        decoded = load_json(self.raw, self.sha256)
        if not isinstance(decoded, dict) or not isinstance(decoded.get("results"), list):
            raise ValueError("Dáil capture requires a question results list")
        rows = []
        for item in decoded["results"]:
            if not isinstance(item, dict) or not isinstance(item.get("question"), dict):
                raise ValueError("invalid question results row")
            rows.append(item["question"])
        return rows


@dataclass(frozen=True)
class DailWrittenReply:
    """Exact archived text and record identity. The sitting date is the question date."""

    question: DailWrittenQuestion
    section_url: str
    text: str
    index_sha256: str
    reply_sha256: str


def _question_section(row: dict[str, Any], question: DailWrittenQuestion) -> str:
    house = row.get("house")
    if (
        row.get("uri") != question.uri
        or row.get("date") != question.sitting_date.isoformat()
        or type(row.get("questionNumber")) is not int
        or row["questionNumber"] != question.number
        or row.get("questionType") != "written"
        or not isinstance(house, dict)
        or house.get("houseCode") != "dail"
        or not isinstance(row.get("showAs"), str)
        or row["showAs"].strip() != question.text
    ):
        raise ValueError("Dáil reply requires the exact written question")
    section = row.get("debateSection")
    if not isinstance(section, dict):
        raise ValueError("Dáil question requires its written debate section")
    section_id = section.get("debateSectionId")
    if not isinstance(section_id, str) or _SECTION.fullmatch(section_id) is None:
        raise ValueError("invalid Dáil written debate section ID")
    expected = (
        f"{_DATA}/akn/ie/debateRecord/dail/{question.sitting_date.isoformat()}/writtens/{section_id}"
    )
    if section.get("uri") != expected:
        raise ValueError("written debate section has a different sitting or section identity")
    return expected


def read_written_reply(
    question: DailWrittenQuestion,
    *,
    index: DailCapture,
    answer: DailCapture,
    skip: int = 0,
) -> DailWrittenReply | None:
    """Read retrospective evidence without inferring that it was published by a cutoff."""
    entries = index.rows(question.index_url(skip=skip))
    matches = [row for row in entries if row.get("uri") == question.uri]
    if len(matches) != 1 or "answerText" in matches[0]:
        raise ValueError("question-only index must contain one exact question and no reply")
    (original,) = matches
    section = _question_section(original, question)
    returned = answer.rows(question.answer_url)
    if not returned:
        return None
    if len(returned) != 1:
        raise ValueError("exact reply endpoint returned multiple question records")
    (found,) = returned
    if {key: value for key, value in found.items() if key != "answerText"} != original:
        raise ValueError("reply payload changed the enrolled question or debate metadata")
    text = found.get("answerText")
    if text is None or text == "":
        return None
    if not isinstance(text, str):
        raise ValueError("Dáil reply requires literal text")
    normalized = " ".join(text.split())
    if not normalized:
        return None
    return DailWrittenReply(question, section, normalized, index.sha256, answer.sha256)
