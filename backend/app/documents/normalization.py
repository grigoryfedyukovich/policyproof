from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from app.documents.models import NormalizedDocument, SourceSpan, SpanKind, TextPosition

_BLANK_BLOCK = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+\S")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)\S")
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_CODE_FENCE = re.compile(r"^\s*```")


@dataclass(frozen=True)
class _Block:
    start: int
    end: int
    text: str
    kind: SpanKind


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_text(raw_text: str) -> str:
    """Produce deterministic text for hashing, segmentation, and provenance.

    The normalized representation is the source of truth for all span offsets.
    It deliberately avoids sentence rewriting or whitespace folding inside lines.
    """
    text = unicodedata.normalize("NFKC", raw_text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    text = "\n".join(lines).strip("\n")
    text = _BLANK_BLOCK.sub("\n\n", text)
    return text


def _position(text: str, offset: int) -> TextPosition:
    if offset < 0 or offset > len(text):
        raise ValueError("offset outside normalized text")
    line = text.count("\n", 0, offset) + 1
    last_newline = text.rfind("\n", 0, offset)
    column = offset + 1 if last_newline < 0 else offset - last_newline
    return TextPosition(line=line, column=column)


def _classify_block(block_text: str, *, inside_code: bool = False) -> SpanKind:
    first = block_text.splitlines()[0] if block_text else ""
    if inside_code or _CODE_FENCE.match(first):
        return SpanKind.CODE_BLOCK
    if _HEADING.match(first):
        return SpanKind.HEADING
    if _LIST_ITEM.match(first):
        return SpanKind.LIST_ITEM
    if all(_TABLE_ROW.match(line) for line in block_text.splitlines() if line.strip()):
        return SpanKind.TABLE_ROW
    return SpanKind.PARAGRAPH


def _segment_blocks(text: str) -> list[_Block]:
    if not text:
        return []

    blocks: list[_Block] = []
    index = 0
    in_code = False
    block_start: int | None = None
    block_lines: list[str] = []

    lines = text.splitlines(keepends=True)
    for line in lines:
        content = line[:-1] if line.endswith("\n") else line
        line_start = index
        line_end = index + len(content)
        stripped = content.strip()

        if _CODE_FENCE.match(content):
            if block_start is None:
                block_start = line_start
            block_lines.append(content)
            in_code = not in_code
            index += len(line)
            if not in_code:
                block_text = "\n".join(block_lines)
                blocks.append(_Block(block_start, line_end, block_text, SpanKind.CODE_BLOCK))
                block_start = None
                block_lines = []
            continue

        if in_code:
            if block_start is None:
                block_start = line_start
            block_lines.append(content)
            index += len(line)
            continue

        if not stripped:
            if block_start is not None:
                block_text = "\n".join(block_lines)
                blocks.append(
                    _Block(
                        block_start,
                        line_start - 1 if line_start > block_start else line_start,
                        block_text,
                        _classify_block(block_text),
                    )
                )
                block_start = None
                block_lines = []
            index += len(line)
            continue

        is_single_line_block = bool(
            _HEADING.match(content) or _LIST_ITEM.match(content) or _TABLE_ROW.match(content)
        )
        if is_single_line_block:
            if block_start is not None:
                block_text = "\n".join(block_lines)
                prior_end = line_start - 1 if line_start > block_start else line_start
                blocks.append(
                    _Block(block_start, prior_end, block_text, _classify_block(block_text))
                )
                block_start = None
                block_lines = []
            blocks.append(_Block(line_start, line_end, content, _classify_block(content)))
        else:
            if block_start is None:
                block_start = line_start
            block_lines.append(content)
        index += len(line)

    if block_start is not None:
        block_text = "\n".join(block_lines)
        blocks.append(
            _Block(
                block_start, len(text), block_text, _classify_block(block_text, inside_code=in_code)
            )
        )

    # Defensive reconstruction check. Offsets must always select exactly the text.
    clean: list[_Block] = []
    for block in blocks:
        selected = text[block.start : block.end]
        if selected != block.text:
            # The only expected difference is a separator newline trimmed at block end.
            end = block.start + len(block.text)
            selected = text[block.start : end]
            if selected != block.text:
                raise AssertionError("deterministic segmentation produced inconsistent offsets")
            block = _Block(block.start, end, block.text, block.kind)
        clean.append(block)
    return clean


def normalize_document(
    raw_text: str,
    *,
    source_name: str,
    media_type: str = "text/plain",
    document_id: str | None = None,
    metadata: dict | None = None,
) -> NormalizedDocument:
    normalized = normalize_text(raw_text)
    raw_hash = sha256_text(raw_text)
    normalized_hash = sha256_text(normalized)
    resolved_document_id = document_id or f"doc_{normalized_hash[:20]}"

    spans: list[SourceSpan] = []
    for ordinal, block in enumerate(_segment_blocks(normalized)):
        content_hash = sha256_text(block.text)
        stable_material = f"{resolved_document_id}:{block.start}:{block.end}:{content_hash}"
        span_hash = sha256_text(stable_material)
        spans.append(
            SourceSpan(
                span_id=f"span_{span_hash[:24]}",
                document_id=resolved_document_id,
                ordinal=ordinal,
                kind=block.kind,
                text=block.text,
                normalized_start=block.start,
                normalized_end=block.end,
                start_position=_position(normalized, block.start),
                end_position=_position(normalized, block.end),
                content_sha256=content_hash,
            )
        )

    return NormalizedDocument(
        document_id=resolved_document_id,
        source_name=source_name,
        media_type=media_type,
        raw_sha256=raw_hash,
        normalized_sha256=normalized_hash,
        normalized_text=normalized,
        spans=tuple(spans),
        metadata=metadata or {},
    )
