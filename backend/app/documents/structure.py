from __future__ import annotations

import base64
import hashlib
import io
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.documents.models import NormalizedDocument, SourceSpan, SpanKind
from app.documents.normalization import normalize_document, normalize_text, sha256_text

_HEADING_TEXT = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\s*[.):-]?\s+(.+)$")
_SECTION_REFERENCE = re.compile(r"\b(?:section|sec\.?|clause)\s+(\d+(?:\.\d+)*)\b", re.I)
_MARKDOWN_REFERENCE = re.compile(r"\[([^\]]+)\]\(#([^)]+)\)")
_FOOTNOTE_REFERENCE = re.compile(r"\[\^([^\]]+)\]")
_TABLE_SEPARATOR = re.compile(r"^:?-{3,}:?$")


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StructureParser(StrEnum):
    PLAIN_TEXT = "PLAIN_TEXT"
    MARKDOWN = "MARKDOWN"
    PDF_TEXT = "PDF_TEXT"
    PDF_HYBRID = "PDF_HYBRID"


class ReferenceKind(StrEnum):
    SECTION = "SECTION"
    ANCHOR = "ANCHOR"
    FOOTNOTE = "FOOTNOTE"


class GapKind(StrEnum):
    EMPTY_PDF_PAGE = "EMPTY_PDF_PAGE"
    PDF_EXTRACTION_WARNING = "PDF_EXTRACTION_WARNING"
    UNRESOLVED_REFERENCE = "UNRESOLVED_REFERENCE"
    MALFORMED_TABLE = "MALFORMED_TABLE"
    OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
    OCR_LOW_CONFIDENCE = "OCR_LOW_CONFIDENCE"


class SectionNode(FrozenModel):
    section_id: str
    title: str
    level: int = Field(ge=1, le=12)
    ordinal: int = Field(ge=0)
    heading_span_id: str | None = None
    parent_section_id: str | None = None
    span_ids: tuple[str, ...] = ()
    number: str | None = None
    anchor: str


class TableCell(FrozenModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    text: str
    span_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    is_header: bool = False


class TableBlock(FrozenModel):
    table_id: str
    span_ids: tuple[str, ...]
    column_count: int = Field(ge=1)
    headers: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    cells: tuple[TableCell, ...] = ()
    malformed: bool = False


class CrossReference(FrozenModel):
    reference_id: str
    source_span_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    kind: ReferenceKind
    label: str
    target: str
    resolved_section_id: str | None = None


class ExtractionGap(FrozenModel):
    gap_id: str
    kind: GapKind
    message: str
    blocking: bool = False
    page_number: int | None = Field(default=None, ge=1)
    source_span_id: str | None = None


class BoundingBox(FrozenModel):
    x: float
    y: float
    width: float = Field(ge=0)
    height: float = Field(ge=0)
    coordinate_system: str = "PDF_POINTS_BOTTOM_LEFT"


class VisualTextFragment(FrozenModel):
    fragment_id: str
    page_number: int = Field(ge=1)
    text: str
    box: BoundingBox
    source: str
    confidence: float | None = Field(default=None, ge=0, le=1)


class OCRPageResult(FrozenModel):
    page_number: int = Field(ge=1)
    text: str
    confidence: float = Field(ge=0, le=1)
    fragments: tuple[VisualTextFragment, ...] = ()
    provider: str
    model: str | None = None


class OCRProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    def recognize_pdf_page(self, content: bytes, page_number: int) -> OCRPageResult: ...


class FixtureOCRProvider:
    def __init__(self, pages: Mapping[int, OCRPageResult]) -> None:
        self.pages = dict(pages)

    @property
    def provider_name(self) -> str:
        return "fixture-ocr"

    def recognize_pdf_page(self, content: bytes, page_number: int) -> OCRPageResult:
        del content
        try:
            return self.pages[page_number]
        except KeyError as error:
            raise ValueError(f"fixture OCR has no page {page_number}") from error


class StructuredDocument(FrozenModel):
    document: NormalizedDocument
    parser: StructureParser
    parser_version: str = "structure-v0.5"
    sections: tuple[SectionNode, ...] = ()
    tables: tuple[TableBlock, ...] = ()
    cross_references: tuple[CrossReference, ...] = ()
    gaps: tuple[ExtractionGap, ...] = ()
    page_ranges: tuple[tuple[int, int, int], ...] = ()
    visual_fragments: tuple[VisualTextFragment, ...] = ()

    @model_validator(mode="after")
    def references_are_source_bound(self) -> StructuredDocument:
        span_ids = {span.span_id for span in self.document.spans}
        for reference in self.cross_references:
            if reference.source_span_id not in span_ids:
                raise ValueError("cross-reference points to an unknown source span")
        for section in self.sections:
            if section.heading_span_id is not None and section.heading_span_id not in span_ids:
                raise ValueError("section heading points to an unknown source span")
            if any(span_id not in span_ids for span_id in section.span_ids):
                raise ValueError("section contains an unknown source span")
        return self


class SourcePayload(FrozenModel):
    source_name: str
    media_type: str
    text: str | None = None
    content_base64: str | None = None
    document_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def exactly_one_content_source(self) -> SourcePayload:
        supplied = int(self.text is not None) + int(self.content_base64 is not None)
        if supplied != 1:
            raise ValueError("exactly one of text or content_base64 must be supplied")
        return self


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return normalized or "section"


def _heading(span: SourceSpan) -> tuple[int, str, str | None] | None:
    if span.kind != SpanKind.HEADING:
        return None
    match = _HEADING_TEXT.match(span.text)
    if match:
        level = len(match.group(1))
        title = match.group(2).strip()
    else:
        level = 1
        title = span.text.strip()
    numbered = _NUMBERED_HEADING.match(title)
    if numbered:
        return level, numbered.group(2).strip(), numbered.group(1)
    return level, title, None


def _build_sections(document: NormalizedDocument) -> tuple[SectionNode, ...]:
    mutable: list[dict[str, Any]] = []
    stack: list[int] = []
    root_span_ids: list[str] = []
    for span in document.spans:
        parsed = _heading(span)
        if parsed is None:
            if stack:
                mutable[stack[-1]]["span_ids"].append(span.span_id)
            else:
                root_span_ids.append(span.span_id)
            continue
        level, title, number = parsed
        while stack and int(mutable[stack[-1]]["level"]) >= level:
            stack.pop()
        parent = None if not stack else str(mutable[stack[-1]]["section_id"])
        stable = sha256_text(f"{document.document_id}:{span.span_id}:{title}:{level}")
        record: dict[str, Any] = {
            "section_id": f"sec_{stable[:20]}",
            "title": title,
            "level": level,
            "ordinal": len(mutable),
            "heading_span_id": span.span_id,
            "parent_section_id": parent,
            "span_ids": [span.span_id],
            "number": number,
            "anchor": _slug(title if number is None else f"{number}-{title}"),
        }
        mutable.append(record)
        stack.append(len(mutable) - 1)
    if root_span_ids:
        mutable.insert(
            0,
            {
                "section_id": f"sec_{sha256_text(document.document_id + ':root')[:20]}",
                "title": document.source_name,
                "level": 1,
                "ordinal": 0,
                "heading_span_id": None,
                "parent_section_id": None,
                "span_ids": root_span_ids,
                "number": None,
                "anchor": "document-root",
            },
        )
        for index, item in enumerate(mutable):
            item["ordinal"] = index
    return tuple(SectionNode.model_validate(item) for item in mutable)


def _split_table_row(text: str) -> list[tuple[str, int, int]]:
    left_trim = len(text) - len(text.lstrip())
    core = text.strip()
    if core.startswith("|"):
        core = core[1:]
        left_trim += 1
    if core.endswith("|"):
        core = core[:-1]
    pieces: list[tuple[str, int, int]] = []
    cursor = 0
    for raw in core.split("|"):
        leading = len(raw) - len(raw.lstrip())
        stripped = raw.strip()
        start = left_trim + cursor + leading
        end = start + len(stripped)
        pieces.append((stripped, start, end))
        cursor += len(raw) + 1
    return pieces


def _build_tables(
    document: NormalizedDocument,
) -> tuple[tuple[TableBlock, ...], tuple[ExtractionGap, ...]]:
    tables: list[TableBlock] = []
    gaps: list[ExtractionGap] = []
    groups: list[list[SourceSpan]] = []
    active: list[SourceSpan] = []
    previous_ordinal: int | None = None
    for span in document.spans:
        if span.kind == SpanKind.TABLE_ROW and (
            previous_ordinal is None or span.ordinal == previous_ordinal + 1
        ):
            active.append(span)
        else:
            if active:
                groups.append(active)
            active = [span] if span.kind == SpanKind.TABLE_ROW else []
        previous_ordinal = span.ordinal
    if active:
        groups.append(active)

    for group in groups:
        parsed_rows = [_split_table_row(span.text) for span in group]
        widths = [len(row) for row in parsed_rows]
        column_count = max(widths, default=0)
        malformed = column_count == 0 or any(width != column_count for width in widths)
        separator_index = next(
            (
                index
                for index, row in enumerate(parsed_rows)
                if row and all(_TABLE_SEPARATOR.match(cell[0]) for cell in row)
            ),
            None,
        )
        header_index = 0 if separator_index == 1 else None
        data_rows: list[tuple[str, ...]] = []
        cells: list[TableCell] = []
        headers: tuple[str, ...] = ()
        for row_index, (span, row) in enumerate(zip(group, parsed_rows, strict=True)):
            if row_index == separator_index:
                continue
            values = tuple(cell[0] for cell in row)
            if row_index == header_index:
                headers = values
            else:
                data_rows.append(values)
            logical_row = len(data_rows) - 1 if row_index != header_index else 0
            for column_index, (text, start, end) in enumerate(row):
                cells.append(
                    TableCell(
                        row_index=max(logical_row, 0),
                        column_index=column_index,
                        text=text,
                        span_id=span.span_id,
                        start=start,
                        end=end,
                        is_header=row_index == header_index,
                    )
                )
        stable = sha256_text(f"{document.document_id}:{':'.join(span.span_id for span in group)}")
        table = TableBlock(
            table_id=f"table_{stable[:20]}",
            span_ids=tuple(span.span_id for span in group),
            column_count=max(column_count, 1),
            headers=headers,
            rows=tuple(data_rows),
            cells=tuple(cells),
            malformed=malformed,
        )
        tables.append(table)
        if malformed:
            gaps.append(
                ExtractionGap(
                    gap_id=f"gap_{sha256_text(table.table_id + ':malformed')[:20]}",
                    kind=GapKind.MALFORMED_TABLE,
                    message="Table rows have inconsistent column counts.",
                    blocking=False,
                    source_span_id=group[0].span_id,
                )
            )
    return tuple(tables), tuple(gaps)


def _build_references(
    document: NormalizedDocument,
    sections: tuple[SectionNode, ...],
) -> tuple[tuple[CrossReference, ...], tuple[ExtractionGap, ...]]:
    by_number = {section.number: section.section_id for section in sections if section.number}
    by_anchor = {section.anchor: section.section_id for section in sections}
    references: list[CrossReference] = []
    gaps: list[ExtractionGap] = []

    def add_reference(
        span: SourceSpan,
        *,
        start: int,
        end: int,
        kind: ReferenceKind,
        label: str,
        target: str,
        resolved: str | None,
    ) -> None:
        material = f"{span.span_id}:{start}:{end}:{kind}:{target}"
        reference_id = f"ref_{sha256_text(material)[:20]}"
        references.append(
            CrossReference(
                reference_id=reference_id,
                source_span_id=span.span_id,
                start=start,
                end=end,
                kind=kind,
                label=label,
                target=target,
                resolved_section_id=resolved,
            )
        )
        if resolved is None and kind != ReferenceKind.FOOTNOTE:
            gaps.append(
                ExtractionGap(
                    gap_id=f"gap_{sha256_text(reference_id + ':unresolved')[:20]}",
                    kind=GapKind.UNRESOLVED_REFERENCE,
                    message=f"Could not resolve cross-reference {label!r}.",
                    source_span_id=span.span_id,
                )
            )

    for span in document.spans:
        for match in _SECTION_REFERENCE.finditer(span.text):
            target = match.group(1)
            add_reference(
                span,
                start=match.start(),
                end=match.end(),
                kind=ReferenceKind.SECTION,
                label=match.group(0),
                target=target,
                resolved=by_number.get(target),
            )
        for match in _MARKDOWN_REFERENCE.finditer(span.text):
            target = _slug(match.group(2))
            add_reference(
                span,
                start=match.start(),
                end=match.end(),
                kind=ReferenceKind.ANCHOR,
                label=match.group(1),
                target=target,
                resolved=by_anchor.get(target),
            )
        for match in _FOOTNOTE_REFERENCE.finditer(span.text):
            add_reference(
                span,
                start=match.start(),
                end=match.end(),
                kind=ReferenceKind.FOOTNOTE,
                label=match.group(0),
                target=match.group(1),
                resolved=None,
            )
    return tuple(references), tuple(gaps)


def structure_document(
    document: NormalizedDocument,
    *,
    parser: StructureParser | None = None,
    page_ranges: tuple[tuple[int, int, int], ...] = (),
    initial_gaps: tuple[ExtractionGap, ...] = (),
    visual_fragments: tuple[VisualTextFragment, ...] = (),
) -> StructuredDocument:
    resolved_parser = parser or (
        StructureParser.MARKDOWN
        if document.media_type in {"text/markdown", "text/x-markdown"}
        or document.source_name.casefold().endswith((".md", ".markdown"))
        else StructureParser.PLAIN_TEXT
    )
    sections = _build_sections(document)
    tables, table_gaps = _build_tables(document)
    references, reference_gaps = _build_references(document, sections)
    return StructuredDocument(
        document=document,
        parser=resolved_parser,
        sections=sections,
        tables=tables,
        cross_references=references,
        gaps=(*initial_gaps, *table_gaps, *reference_gaps),
        page_ranges=page_ranges,
        visual_fragments=visual_fragments,
    )


def parse_text_source(
    text: str,
    *,
    source_name: str,
    media_type: str = "text/plain",
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> StructuredDocument:
    document = normalize_document(
        text,
        source_name=source_name,
        media_type=media_type,
        document_id=document_id,
        metadata=metadata,
    )
    return structure_document(document)


def parse_pdf_bytes(
    content: bytes,
    *,
    source_name: str,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    max_pages: int = 500,
    max_bytes: int = 25_000_000,
    ocr_provider: OCRProvider | None = None,
    min_ocr_confidence: float = 0.75,
    extract_visual_layout: bool = True,
) -> StructuredDocument:
    if len(content) > max_bytes:
        raise ValueError(f"PDF exceeds {max_bytes} byte limit")
    if min_ocr_confidence < 0 or min_ocr_confidence > 1:
        raise ValueError("min_ocr_confidence must be between 0 and 1")
    try:
        from pypdf import PdfReader
    except ImportError as error:  # pragma: no cover - dependency is required in packaged build
        raise RuntimeError("pypdf is required for PDF text extraction") from error
    reader = PdfReader(io.BytesIO(content), strict=False)
    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as error:
            raise ValueError("encrypted PDF could not be opened") from error
        if not unlocked:
            raise ValueError("password-protected PDF is not supported")
    if len(reader.pages) > max_pages:
        raise ValueError(f"PDF exceeds {max_pages} page limit")

    parts: list[str] = []
    gaps: list[ExtractionGap] = []
    page_numbers: list[int] = []
    visual_fragments: list[VisualTextFragment] = []
    ocr_page_count = 0
    for page_number, page in enumerate(reader.pages, start=1):
        page_fragments: list[VisualTextFragment] = []

        def visitor(
            text: str,
            _cm: Any,
            text_matrix: Any,
            _font: Any,
            font_size: float,
            _page_number: int = page_number,
            _page_fragments: list[VisualTextFragment] = page_fragments,
        ) -> None:
            cleaned = text.strip()
            if not cleaned or not extract_visual_layout:
                return
            try:
                x = float(text_matrix[4])
                y = float(text_matrix[5])
                size = max(float(font_size), 1.0)
            except (IndexError, TypeError, ValueError):
                return
            material = f"{source_name}:{_page_number}:{x:.3f}:{y:.3f}:{cleaned}"
            _page_fragments.append(
                VisualTextFragment(
                    fragment_id=f"vfrag_{sha256_text(material)[:20]}",
                    page_number=_page_number,
                    text=cleaned,
                    box=BoundingBox(
                        x=x,
                        y=y,
                        width=max(size * 0.45 * len(cleaned), 1.0),
                        height=size,
                    ),
                    source="PDF_TEXT",
                    confidence=1.0,
                )
            )

        try:
            if extract_visual_layout:
                extracted = page.extract_text(visitor_text=visitor) or ""
            else:
                extracted = page.extract_text() or ""
        except Exception as error:
            extracted = ""
            gaps.append(
                ExtractionGap(
                    gap_id=f"gap_{sha256_text(f'{source_name}:{page_number}:error')[:20]}",
                    kind=GapKind.PDF_EXTRACTION_WARNING,
                    message=f"Text extraction failed on page {page_number}: {type(error).__name__}",
                    blocking=False,
                    page_number=page_number,
                )
            )
        extracted = extracted.strip()
        if not extracted and ocr_provider is not None:
            try:
                ocr = ocr_provider.recognize_pdf_page(content, page_number)
            except Exception as error:
                gaps.append(
                    ExtractionGap(
                        gap_id=f"gap_{sha256_text(f'{source_name}:{page_number}:ocr-error')[:20]}",
                        kind=GapKind.OCR_UNAVAILABLE,
                        message=f"OCR failed on page {page_number}: {type(error).__name__}",
                        blocking=True,
                        page_number=page_number,
                    )
                )
            else:
                if ocr.page_number != page_number:
                    raise ValueError("OCR provider returned the wrong page number")
                if ocr.confidence < min_ocr_confidence:
                    gaps.append(
                        ExtractionGap(
                            gap_id=f"gap_{sha256_text(f'{source_name}:{page_number}:ocr-confidence')[:20]}",
                            kind=GapKind.OCR_LOW_CONFIDENCE,
                            message=(
                                f"OCR confidence {ocr.confidence:.3f} is below the "
                                f"required {min_ocr_confidence:.3f}."
                            ),
                            blocking=True,
                            page_number=page_number,
                        )
                    )
                elif ocr.text.strip():
                    extracted = ocr.text.strip()
                    ocr_page_count += 1
                    page_fragments.extend(ocr.fragments)
        if not extracted:
            gaps.append(
                ExtractionGap(
                    gap_id=f"gap_{sha256_text(f'{source_name}:{page_number}:empty')[:20]}",
                    kind=GapKind.EMPTY_PDF_PAGE,
                    message=f"Page {page_number} produced no extractable text.",
                    blocking=ocr_provider is None,
                    page_number=page_number,
                )
            )
            continue
        visual_fragments.extend(page_fragments)
        normalized_page = normalize_text(extracted)
        if not normalized_page:
            continue
        parts.append(normalized_page)
        page_numbers.append(page_number)
    text = "\n\n".join(parts)
    page_ranges: list[tuple[int, int, int]] = []
    cursor = 0
    for index, (page_number, normalized_page) in enumerate(zip(page_numbers, parts, strict=True)):
        if index:
            cursor += 2
        start = cursor
        cursor += len(normalized_page)
        page_ranges.append((page_number, start, cursor))
    resolved_metadata = dict(metadata or {})
    resolved_metadata.update(
        {
            "pdf_page_count": len(reader.pages),
            "pdf_text_page_count": len(page_ranges) - ocr_page_count,
            "pdf_ocr_page_count": ocr_page_count,
            "pdf_visual_fragment_count": len(visual_fragments),
            "source_bytes_sha256": hashlib.sha256(content).hexdigest(),
        }
    )
    document = normalize_document(
        text,
        source_name=source_name,
        media_type="application/pdf",
        document_id=document_id,
        metadata=resolved_metadata,
    )
    return structure_document(
        document,
        parser=StructureParser.PDF_HYBRID if ocr_page_count else StructureParser.PDF_TEXT,
        page_ranges=tuple(page_ranges),
        initial_gaps=tuple(gaps),
        visual_fragments=tuple(visual_fragments),
    )


def parse_source_payload(
    payload: SourcePayload,
    *,
    ocr_provider: OCRProvider | None = None,
) -> StructuredDocument:
    if payload.text is not None:
        return parse_text_source(
            payload.text,
            source_name=payload.source_name,
            media_type=payload.media_type,
            document_id=payload.document_id,
            metadata=payload.metadata,
        )
    assert payload.content_base64 is not None
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except ValueError as error:
        raise ValueError("content_base64 is not valid base64") from error
    if payload.media_type != "application/pdf":
        raise ValueError("binary ingestion currently supports application/pdf only")
    return parse_pdf_bytes(
        content,
        source_name=payload.source_name,
        document_id=payload.document_id,
        metadata=payload.metadata,
        ocr_provider=ocr_provider,
    )
