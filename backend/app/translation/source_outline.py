"""Heading scope over original source bytes; no whitespace or HTML rewriting."""
from __future__ import annotations

import re

from app.translation.decision import Citation


def source_outline(text: str) -> list[dict]:
    matches = []
    for m in re.finditer(r"<h([1-6])(?:\s[^>]*)?>.*?</h\1\s*>", text, re.I | re.S):
        matches.append((m.start(), m.end(), int(m[1])))
    for m in re.finditer(r"(?m)^[ \t]{0,3}(#{1,6})[ \t]+[^\n]+", text):
        # Markdown-looking text inside an HTML heading is not another heading.
        if not any(a <= m.start() < b for a, b, _ in matches):
            matches.append((m.start(), m.end(), len(m[1])))
    ordered = sorted(matches)
    result = []
    stack = []
    for i, (start, end, level) in enumerate(ordered):
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        stop = next((a for a, _, n in ordered[i + 1:] if n <= level), len(text))
        item = {"level": level, "citation": Citation(start=start, end=end, quote=text[start:end]),
                "section_end": stop, "parent_starts": [x["citation"].start for x in stack]}
        result.append(item)
        stack.append(item)
    return result


def governing_headings(text: str, citations: tuple[Citation, ...]) -> tuple[Citation, ...]:
    """Every section touched by a passage, including its parent section chain."""
    return tuple(h["citation"] for h in source_outline(text) if any(
        c.start < h["section_end"] and c.end > h["citation"].start for c in citations
    ))


def outline_payload(text: str) -> list[dict]:
    return [{**h, "citation": h["citation"].model_dump(mode="json")} for h in source_outline(text)]
