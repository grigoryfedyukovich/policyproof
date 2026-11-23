"""Bind supplemental source reviews to a pinned GOV.UK publication or guide."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
from typing import Any, Literal

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench.answer_specific_catalogue_records import load_json

_HOST = "https://www.gov.uk"
_SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_PATHS = {
    "html_publication": re.compile(rf"/government/publications/{_SLUG}/{_SLUG}"),
    "detailed_guide": re.compile(rf"/guidance/{_SLUG}"),
    "guide": re.compile(rf"/{_SLUG}"),
}
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_MAX_CACHED_BODY_LENGTH = 1_000_000


@dataclass(frozen=True)
class Publication:
    path: str
    content_id: str
    document_type: Literal["html_publication", "detailed_guide", "guide"] = "html_publication"
    chapter: str | None = None

    def __post_init__(self) -> None:
        pattern = _PATHS.get(self.document_type) if isinstance(self.document_type, str) else None
        if pattern is None or not isinstance(self.path, str) or not pattern.fullmatch(self.path):
            raise ValueError("an exact GOV.UK publication path is required for this document type")
        if not isinstance(self.content_id, str) or not _UUID.fullmatch(self.content_id):
            raise ValueError("the publication requires its exact GOV.UK content ID")
        if self.document_type == "guide":
            if not isinstance(self.chapter, str) or not re.fullmatch(_SLUG, self.chapter):
                raise ValueError("a GOV.UK guide requires an exact chapter slug")
        elif self.chapter is not None:
            raise ValueError("only a GOV.UK guide accepts a chapter slug")

    @property
    def content_url(self) -> str:
        return f"{_HOST}/api/content{self.path}"

    @property
    def page_path(self) -> str:
        return self.path if self.chapter is None else f"{self.path}/{self.chapter}"


@dataclass(frozen=True)
class PublishedBody:
    title: str
    text: str
    first_published_at: datetime
    public_updated_at: datetime
    store_updated_at: datetime


class _BodyText(HTMLParser):
    """Locate readable source characters in the original HTML offsets."""

    _NON_TEXT = frozenset({"script", "style", "template"})
    _VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                       "param", "source", "track", "wbr"})

    def __init__(self, body: str) -> None:
        super().__init__(convert_charrefs=False)
        self._body = body
        self._lines = (0, *(match.end() for match in re.finditer("\n", body)))
        self._hidden: list[str] = []
        self._ranges: list[tuple[int, int]] = []
        self._references: list[tuple[int, int]] = []
        self._hidden_ranges: list[tuple[int, int]] = []
        self.feed(body)
        self.close()

    def _offset(self) -> int:
        line, column = self.getpos()
        return self._lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self._VOID and (self._hidden or tag in self._NON_TEXT or any(
            name == "hidden" for name, _ in attrs
        )):
            self._hidden.append(tag)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._hidden) - 1, -1, -1):
            if self._hidden[index] == tag:
                del self._hidden[index:]
                break

    def handle_data(self, data: str) -> None:
        if any(char.isalnum() for char in data):
            start = self._offset()
            target = self._hidden_ranges if self._hidden else self._ranges
            target.append((start, start + len(data)))

    def handle_entityref(self, name: str) -> None:
        start = self._offset()
        end = start + 1 + len(name)
        if self._body.startswith(";", end):
            end += 1
        raw = self._body[start:end]
        decoded = unescape(raw)
        if decoded != raw and any(char.isalnum() for char in decoded):
            target = self._hidden_ranges if self._hidden else self._references
            target.append((start, end))

    def handle_charref(self, name: str) -> None:
        self.handle_entityref("#" + name)

    def contains_text(self, start: int, end: int) -> bool:
        return any(start <= left < right <= end for left, right in self._references) or any(
            left < end
            and start < right
            and any(char.isalnum() for char in self._body[max(start, left) : min(end, right)])
            for left, right in self._ranges
        )

    def contains_hidden_text(self, start: int, end: int) -> bool:
        return any(left < end and start < right for left, right in self._hidden_ranges)


@lru_cache(maxsize=8)
def _scan_body_text(body: str) -> _BodyText:
    return _BodyText(body)


def _timestamp(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"GOV.UK publication requires {label}")
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError(f"GOV.UK {label} must include a timezone")
    return timestamp


def _chapter_body(details: dict[str, Any], chapter: str) -> tuple[object, object] | None:
    parts = details.get("parts")
    if not isinstance(parts, list):
        raise ValueError("GOV.UK guide details require chapter records")
    chapters = {}
    for part in parts:
        slug = part.get("slug") if isinstance(part, dict) else None
        if not isinstance(slug, str) or not re.fullmatch(_SLUG, slug) or slug in chapters:
            raise ValueError("GOV.UK guide requires unique, valid chapter slugs")
        chapters[slug] = part
    match = chapters.get(chapter)
    return None if match is None else (match.get("title"), match.get("body"))


def read_body(
    raw: bytes,
    publication: Publication,
    *,
    snapshot_sha256: str,
    as_of: datetime | None = None,
) -> PublishedBody | None:
    """Read the exact published body from caller-verified Content API bytes.

    The API returns the current body, including possible minor edits. Its
    first-publication or last major update alone cannot date the current bytes.
    A later store update leaves an older edition unavailable in this snapshot.
    """
    if as_of is not None and (not isinstance(as_of, datetime) or as_of.utcoffset() is None):
        raise ValueError("GOV.UK publication cutoff must include a timezone")
    row = load_json(raw, snapshot_sha256)
    if not isinstance(row, dict) or (
        row.get("base_path") != publication.path
        or row.get("content_id") != publication.content_id
        or row.get("locale") != "en"
        or row.get("document_type") != publication.document_type
        or row.get("schema_name") != publication.document_type
    ):
        raise ValueError("snapshot is outside the requested GOV.UK publication scope")

    withdrawn = row.get("withdrawn_notice")
    if not isinstance(withdrawn, dict):
        raise ValueError("GOV.UK publication requires its withdrawal state")
    if withdrawn:
        return None
    first = _timestamp(row.get("first_published_at"), "first_published_at")
    major = _timestamp(row.get("public_updated_at"), "public_updated_at")
    stored = _timestamp(row.get("updated_at"), "updated_at")
    if not first <= major <= stored:
        raise ValueError("GOV.UK publication timestamps are inconsistent")
    if as_of is not None and stored > as_of:
        return None

    details = row.get("details")
    if not isinstance(details, dict):
        raise ValueError("GOV.UK publication details must be an object")
    title, text = row.get("title"), details.get("body")
    if publication.chapter is not None:
        matched = _chapter_body(details, publication.chapter)
        if matched is None:
            return None
        title, text = matched
    if text is None or (isinstance(text, str) and not text.strip()):
        return None
    if not isinstance(title, str) or not title.strip() or not isinstance(text, str):
        raise ValueError("GOV.UK publication requires its title and text body")
    return PublishedBody(title, text, first, major, stored)


def _review_request(
    public: dict[str, Any],
    raw: bytes,
    publication: Publication,
    *,
    snapshot_sha256: str,
    spans: tuple[tuple[int, int], ...],
    as_of: datetime | None,
) -> tuple[dict[str, Any], set[str]] | None:
    original = source.PublicCase.model_validate(public)
    document = read_body(raw, publication, snapshot_sha256=snapshot_sha256, as_of=as_of)
    if document is None:
        return None
    if not spans:
        raise ValueError("a supplemental review needs at least one source passage")
    text = (
        f"{original.policy_text}\n\nSupplemental GOV.UK publication\n"
        f"Title {document.title}\nSource {_HOST}{publication.page_path}\n"
        f"Content ID {publication.content_id}\nSnapshot SHA-256 {snapshot_sha256}\n"
        f"First publication {document.first_published_at.isoformat()}\n"
        f"Last public update {document.public_updated_at.isoformat()}\n"
        f"Content store timestamp {document.store_updated_at.isoformat()}\n"
        f"Evidence cutoff {as_of.isoformat() if as_of is not None else 'current snapshot'}\n"
    )
    body_text = (
        _scan_body_text(document.text)
        if len(document.text) <= _MAX_CACHED_BODY_LENGTH
        else _BodyText(document.text)
    )
    locations: list[tuple[int, int, int]] = []
    previous = 0
    for start, end in spans:
        if (
            type(start) is not int
            or type(end) is not int
            or not previous <= start < end <= len(document.text)
            or not document.text[start:end].strip()
        ):
            raise ValueError("source passage spans must be nonempty, ordered and within the body")
        if not body_text.contains_text(start, end):
            raise ValueError("source passage must contain publication body text")
        if body_text.contains_hidden_text(start, end):
            raise ValueError("source passage must exclude hidden publication text")
        text += f"\nBody characters {start}–{end}\n\n"
        offset = len(text)
        text += document.text[start:end] + "\n"
        locations.append((offset, len(text) - 1, start))
        previous = end

    request = source.prepare_source_review({**original.model_dump(), "policy_text": text})
    passage_ids = {
        row["citation_id"]
        for row in request["citation_catalog"]
        if row["source"] == "policy_text"
        and any(
            begin <= row["start"] < row["end"] <= end
            and body_text.contains_text(start + row["start"] - begin, start + row["end"] - begin)
            for begin, end, start in locations
        )
    }
    if not passage_ids:
        raise ValueError("supplemental body passages produced no source citations")
    return request, passage_ids


def prepare_review(
    public: dict[str, Any],
    raw: bytes,
    publication: Publication,
    *,
    snapshot_sha256: str,
    spans: tuple[tuple[int, int], ...],
    as_of: datetime | None = None,
) -> dict[str, Any] | None:
    """Seal cited supplemental passages while keeping the original question and facts."""
    prepared = _review_request(
        public, raw, publication, snapshot_sha256=snapshot_sha256, spans=spans, as_of=as_of
    )
    return None if prepared is None else prepared[0]


def check_review(
    public: dict[str, Any],
    raw: bytes,
    publication: Publication,
    capture: source.SourceReviewCapture,
    *,
    snapshot_sha256: str,
    spans: tuple[tuple[int, int], ...],
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Verify that a supplemental binary review cites the exact publication body."""
    prepared = _review_request(
        public, raw, publication, snapshot_sha256=snapshot_sha256, spans=spans, as_of=as_of
    )
    if prepared is None:
        raise ValueError("no GOV.UK publication body is available for this review")
    request, passage_ids = prepared
    if io._canonical(request) != capture.request_bytes:
        raise ValueError("review belongs to another publication, excerpt or case")
    result = source._check_review(capture, source.PublicCase.model_validate(request["public"]), {})
    if result["answer"] != "abstain":
        reply = source.SourceReviewReply.model_validate(qa._strict(capture.raw_reply))
        if passage_ids.isdisjoint(reply.evidence_ids):
            raise ValueError("supplemental binary review must cite a publication body passage")
    return result
