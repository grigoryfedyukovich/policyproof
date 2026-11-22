"""Verify and read a House of Commons sessional paper for one written question."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa

_BASE = "https://www.ourcommons.ca/written-questions"
_MAX_HTML_BYTES = 3_000_000
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_BLOCKS = frozenset(("br", "div", "h1", "h2", "h3", "h4", "h5", "li", "p", "tr"))
_INVISIBLE = frozenset(("script", "style", "svg", "template"))
_UNIT = re.compile(r"^\(?([a-z])\)\s+", re.IGNORECASE)


def _date(value: str) -> date:
    match = re.fullmatch(r"([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})", value)
    if not match or match[1] not in _MONTHS:
        raise ValueError("Canadian written record requires a printed English date")
    return date(int(match[3]), 1 + _MONTHS.index(match[1]), int(match[2]))


def _normal(text: str) -> str:
    return " ".join(text.split())


def _literal(text: str) -> str:
    return _normal(text.translate(str.maketrans("’‘“”", "''\"\""))).casefold()


@dataclass(frozen=True)
class CanadianWrittenQuestion:
    parliament: int
    session: int
    number: int
    asked_on: date
    question_unit: str

    def __post_init__(self) -> None:
        if (
            type(self.parliament) is not int
            or self.parliament < 1
            or type(self.session) is not int
            or not 1 <= self.session <= 9
            or type(self.number) is not int
            or self.number < 1
            or type(self.asked_on) is not date
            or not self.question_unit.strip()
        ):
            raise ValueError("exact Canadian written question identity, date and text required")

    @property
    def url(self) -> str:
        return f"{_BASE}/{self.parliament}-{self.session}/q-{self.number}"

    @property
    def paper_reference(self) -> str:
        return f"8555-{self.parliament}{self.session}-{self.number}"


@dataclass(frozen=True)
class CanadianCapture:
    url: str
    raw: bytes
    sha256: str

    def text(self) -> str:
        if len(self.raw) > _MAX_HTML_BYTES or io._digest(self.raw) != self.sha256:
            raise ValueError("Canadian capture exceeds its size or SHA-256 pin")
        return self.raw.decode("utf-8")


@dataclass
class _Section:
    code: str
    content: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)

    @property
    def lines(self) -> tuple[str, ...]:
        return tuple(line for text in "".join(self.content).splitlines() if (line := _normal(text)))


class _ReplyHTML(HTMLParser):
    """Keep literal visible text bounded by first-party department containers."""

    def __init__(self, text: str) -> None:
        self.sections: list[_Section] = []
        self._hidden: list[str] = []
        self.result = _Section("")
        self._active = self.result
        self._depth = 0
        self._section_depth = 0
        self._row_depth = 0
        super().__init__()
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _INVISIBLE:
            self._hidden.append(tag)
        if self._hidden:
            return
        values = dict(attrs)
        section = values.get("data-section-code")
        if tag == "div":
            self._depth += 1
            if (
                section
                and not self._section_depth
                and "section-content" in (values.get("class") or "").split()
            ):
                self._active = _Section(section)
                self.sections.append(self._active)
                self._section_depth = self._depth
        if tag == "tr":
            if not self._row_depth:
                self._active.content.append("\n")
            self._row_depth += 1
        elif tag in _BLOCKS:
            self._active.content.append(" " if self._row_depth else "\n")
        if tag in ("td", "th"):
            self._active.content.append(" | ")
        if tag == "div" and (table := values.get("data-id")) and table.startswith("spinner-table-"):
            name = table.removeprefix("spinner-table-")
            self._active.tables.append(name)
            self._active.content.append(f"\n[Table {name}]\n")

    def handle_endtag(self, tag: str) -> None:
        if self._hidden:
            if tag == self._hidden[-1]:
                self._hidden.pop()
            return
        if tag == "tr" and self._row_depth:
            self._row_depth -= 1
            if not self._row_depth:
                self._active.content.append("\n")
        elif tag in _BLOCKS:
            self._active.content.append(" " if self._row_depth else "\n")
        if tag == "div" and self._depth > 0:
            if self._depth == self._section_depth:
                self._active = self.result
                self._section_depth = 0
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self._active.content.append(re.sub(r"\s+", " ", data) if self._row_depth else data)


@dataclass(frozen=True)
class CanadianReplySection:
    department_code: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class CanadianTableFragment:
    name: str
    part: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class CanadianWrittenReply:
    question: CanadianWrittenQuestion
    tabled_on: date
    response_url: str
    sections: tuple[CanadianReplySection, ...]
    table_fragments: tuple[CanadianTableFragment, ...]
    missing_tables: tuple[str, ...]
    original_sha256: str
    response_sha256: str


def _after(rows: tuple[str, ...], label: str) -> str:
    if rows.count(label) != 1 or rows[-1] == label:
        raise ValueError(f"Canadian sessional paper requires one {label} field")
    return rows[rows.index(label) + 1]


def _source_routes(
    question: CanadianWrittenQuestion, original: CanadianCapture, response: CanadianCapture
) -> None:
    if original.url != question.url:
        raise ValueError("original Canadian capture belongs to a different question route")
    text = original.text()
    original_units = re.findall(
        r'<div class="question-text">.*?<div class="text">([^<]+)</div>', text, re.DOTALL
    )
    if len(original_units) != 1:
        raise ValueError("Canadian original lacks one written question body")
    original_question = _literal(" ".join(_ReplyHTML(original_units[0]).result.lines))
    if _literal(question.question_unit).rstrip("?") not in original_question:
        raise ValueError("question unit is absent from the original Canadian record")
    links = re.findall(r'id="full-text-sessional-paper-preview"[^>]*href="([^"]+)"', text)
    if len(links) != 1 or not re.fullmatch(
        rf"/written-questions/{question.parliament}-{question.session}/q-{question.number}/[1-9][0-9]*",
        links[0],
    ):
        raise ValueError("Canadian original lacks one exact sessional paper link")
    if response.url != "https://www.ourcommons.ca" + links[0] + "/ajax/file-content?section=all":
        raise ValueError("Canadian response route does not match its published link")


def _parse_fragments(text: str) -> dict[str, str]:
    fragments: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        item = qa._strict(line.encode())
        key, body = item.get("key"), item.get("content")
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"main|[a-z0-9]+-[1-9][0-9]*\.[1-9][0-9]*", key)
            or key in fragments
            or not isinstance(body, str)
            or not body.strip()
        ):
            raise ValueError("invalid or duplicate Canadian response fragment")
        fragments[key] = body
    if not fragments or next(iter(fragments)) != "main":
        raise ValueError("Canadian response stream lacks its main sessional paper")
    return fragments


def read_written_reply(
    question: CanadianWrittenQuestion,
    *,
    original: CanadianCapture,
    response: CanadianCapture,
) -> CanadianWrittenReply:
    """Bind the paper, dates and attachment availability without judging the answer."""
    _source_routes(question, original, response)
    fragments = _parse_fragments(response.text())
    parser = _ReplyHTML(fragments.pop("main"))
    covers = [section for section in parser.sections if section.code == "cov"]
    if len(covers) != 1:
        raise ValueError("Canadian response stream requires one official cover")
    cover = covers[0].lines
    if (
        _after(cover, "Sessional Paper") != question.paper_reference
        or f"Q-{question.number}" not in cover
        or _date(_after(cover, "Date asked")) != question.asked_on
    ):
        raise ValueError("Canadian sessional paper identity or asking date does not match")
    tabled = _date(_after(cover, "Tabled on"))
    if tabled < question.asked_on:
        raise ValueError("Canadian paper predates its original question")

    table_parts: dict[str, set[int]] = {}
    table_fragments = []
    for key, html in fragments.items():
        table, _, part = key.partition(".")
        part_number = int(part)
        table_parts.setdefault(table, set()).add(part_number)
        table_fragments.append(
            CanadianTableFragment(table, part_number, _ReplyHTML(html).result.lines)
        )
    declared = {table for section in parser.sections for table in section.tables}
    if table_parts.keys() - declared:
        raise ValueError("Canadian response contains undeclared table fragments")
    missing = tuple(
        sorted(table for table in declared if not _parts_present(table_parts.get(table, set())))
    )
    sections = tuple(
        CanadianReplySection(section.code, section.lines)
        for section in parser.sections
        if section.code not in ("cov", "instr") and section.lines
    )
    if not sections:
        raise ValueError("Canadian paper does not contain a substantive department section")
    return CanadianWrittenReply(
        question,
        tabled,
        response.url,
        sections,
        tuple(table_fragments),
        missing,
        original.sha256,
        response.sha256,
    )


def _parts_present(parts: set[int]) -> bool:
    return bool(parts) and max(parts) == len(parts)


def exact_unit_sections(
    reply: CanadianWrittenReply, unit_label: str
) -> tuple[CanadianReplySection, ...]:
    """Return verbatim matching response blocks, using explicit nearby unit boundaries."""
    if not re.fullmatch(r"[a-z]", unit_label):
        raise ValueError("Canadian response unit requires its published letter")
    target = _literal(reply.question.question_unit).rstrip("?")
    matches = []
    for section in reply.sections:
        lines = section.lines
        units = [i for i, line in enumerate(lines) if _UNIT.match(line)]
        for left, right in zip(units, [*units[1:], len(lines)], strict=False):
            match = _UNIT.match(lines[left])
            assert match is not None
            content = _literal(lines[left][match.end() :])
            suffix = content.removeprefix(target)
            if (
                match[1].lower() == unit_label
                and suffix != content
                and (not suffix or suffix.startswith(("?", ",", " and, if ", ":")))
                and right > left + 1
            ):
                matches.append(CanadianReplySection(section.department_code, lines[left:right]))
    return tuple(matches)
