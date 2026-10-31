"""ConditionalQA loading and HTML-to-text helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

from . import bench_errors

# ── HTML helpers ──────────────────────────────────────────────────────────────

def strip_html(text: str) -> str:
    """HTML -> plain text, preserving block-level structure as newlines.

    Block-level elements (headings, paragraphs, list containers, table
    rows) become a BLANK line; list items and <br> become a single
    newline. Every other tag (inline formatting: <a>, <strong>, <em>,
    <span>, ...) is replaced with a space, same as before this function
    tracked structure at all.

    This matters because discourse.py's own sentence/paragraph/list-item
    segmentation depends on exactly this signal: split_sentences()
    splits paragraphs on a BLANK line, and _join_soft_linebreaks() only
    recognizes a list-item boundary (vs. a plain word-wrap) via a real
    "\\n" between lines. Before this fix, strip_html() replaced every
    HTML tag -- headings, paragraph breaks, list items alike -- with a
    single space and then collapsed ALL whitespace (including any
    newlines) down to one space, so an entire multi-heading,
    multi-paragraph, multi-bullet section of a real document collapsed
    into one run-on string with no periods or newlines anywhere,
    reproducibly: a synthetic heading+paragraph+list-item HTML fragment,
    run through the old version, showed a heading's last word running
    directly into the next paragraph's first word and one bullet's last
    word running into the next bullet's first, with no separator of any
    kind. With no boundaries left to find, several logically independent
    eligibility rules from a source document could get merged into one
    discourse tree and composed into one materially incoherent rule.
    """
    text = re.sub(r"</?(?:h[1-6]|p|div|tr|table|ul|ol)(?:\s[^>]*)?>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<(?:li|br)(?:\s[^>]*)?/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    # Collapse horizontal whitespace only -- a plain \s+ collapse (the
    # pre-fix behavior) would erase the newlines just inserted above right
    # back out.
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def doc_plain_text(contents: list[str]) -> str:
    return "\n".join(strip_html(c) for c in contents if strip_html(c))


# ── ConditionalQA loading ─────────────────────────────────────────────────────

def load_split(base: str, split: str) -> list[dict[str, Any]]:
    path = Path(base) / f"{split}.json"
    if not path.exists():
        raise bench_errors.BenchConfigError(f"ERROR: file not found: {path}")
    with open(path, encoding="utf-8") as f:
        return cast(list[dict[str, Any]], json.load(f))


def load_docs(base: str) -> dict[str, dict[str, Any]]:
    path = Path(base) / "documents.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {d["url"]: d for d in raw}


def find_item(items: list[dict[str, Any]], item_id: str) -> dict[str, Any]:
    matches = [i for i in items if i["id"] == item_id]
    if not matches:
        raise bench_errors.BenchConfigError(f"ERROR: no item with id '{item_id}'")
    return matches[0]
