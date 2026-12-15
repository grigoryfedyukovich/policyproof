"""Independent case records for the journal-backed portfolio runner."""

import re
from collections.abc import Iterable
from typing import Any

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_corpus_journal import parse_batch

INSTRUCTION = (
    b"REPLY FRAMING (overrides all envelope instructions): Emit one plain-text line "
    b"per requested ID, exactly CASE <id> <one complete JSON response object>. "
    b"Use the exact ID, no JSON envelope, no indentation, no Markdown fences, and no commentary. "
    b"Keep JSON on one physical line with any internal newlines escaped. "
    b"Keep every response field required by its case instructions.\n\n"
)
PACKED_INSTRUCTION = (
    "Resolve each request's $ref values from the supplied dictionaries before evaluation. "
    "Apply the supplied schema directly to the response object in each case record."
)
_LINE = re.compile(rb"CASE ([A-Za-z0-9_-]+) (.*)")
_ESCAPED_REVIEW_FOOTER = rb"\n\nNext step test"
_INLINE_REPLY_FOOTERS = (b"**Next step** test.", b"**Next step** test")
_STRING = rb'"(?:[^"\\]|\\.)*"'
_OBJECT_TOKEN = re.compile(_STRING + rb'|[{}"]')
_DIRECT_KEY = re.compile(rb"\s*" + _STRING + rb"\s*:\s*")
_ROW_ID = re.compile(rb'\{\s*"id"\s*:\s*"([A-Za-z0-9_-]+)"')


def _object(raw: bytes) -> dict[str, Any] | None:
    try:
        return _strict(raw)
    except (ValueError, RecursionError):
        return None


def parse_records(expected: Iterable[str], raw: bytes, *, allow_escaped_review_footer: bool = False,
                  allow_inline_reply_footer: bool = False, allow_surplus_final_brace: bool = False) -> dict:
    """Quarantine bad frames while retaining every unique, valid sibling."""
    rows = []
    lines = [line for line in raw.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        match = _LINE.fullmatch(line)
        if match is None:
            rows.append(None)
            continue
        identity, value = match.groups()
        response = _object(value)
        if (response is None and allow_escaped_review_footer and index == len(lines) - 1
                and value.endswith(_ESCAPED_REVIEW_FOOTER)):
            response = _object(value.removesuffix(_ESCAPED_REVIEW_FOOTER))
        row = {"id": identity.decode("ascii"), "response": response}
        if response is None and allow_inline_reply_footer and index == len(lines) - 1:
            for footer in _INLINE_REPLY_FOOTERS:
                if value.endswith(footer) and (body := _object(value.removesuffix(footer))) is not None:
                    row.update(response=body, framing_repair="inline_reply_footer")
                    break
        if row["response"] is None and allow_surplus_final_brace:
            trimmed = value.rstrip(b" \t")
            if trimmed.endswith(b"}") and (body := _object(trimmed[:-1])) is not None:
                row.update(response=body, framing_repair="surplus_final_brace")
        rows.append(row)
    result = parse_batch(list(expected), {"rows": rows})
    for item in result["cases"]:
        if item["status"] == "present" and item["row"]["response"] is None:
            item["status"] = "invalid"
    return result


def replay_legacy_records(expected: Iterable[str], raw: bytes, *, direct: bool) -> dict:
    """Recover literal object slices from the demonstrated legacy envelopes.

    Walk sibling objects from the declared root. Braces inside strings never
    determine a boundary. A malformed object is quarantined at its closing
    brace, and replay stops when no unambiguous sibling boundary exists.
    """
    root = re.match(rb'\s*\{\s*"results"\s*:\s*\{' if direct else rb'\s*\{\s*"rows"\s*:\s*\[', raw)
    rows = []
    cursor = root.end() if root else len(raw)
    while cursor < len(raw):
        cursor += len(raw[cursor:]) - len(raw[cursor:].lstrip())
        if direct:
            key = _DIRECT_KEY.match(raw, cursor)
            if key is None:
                break
            envelope = _object(b"{" + key.group().rstrip() + b"null}")
            identity = next(iter(envelope), None) if envelope else None
            cursor = key.end()
        else:
            key = _ROW_ID.match(raw, cursor)
            identity = key[1].decode("ascii") if key else None
        if raw[cursor:cursor + 1] != b"{":
            break
        depth, end = 0, None
        for token in _OBJECT_TOKEN.finditer(raw, cursor):
            if token[0] == b'"':
                break
            if token[0] == b"{":
                depth += 1
            elif token[0] == b"}":
                depth -= 1
                if not depth:
                    end = token.end()
                    break
        if end is None:
            rows.append({"id": identity, "response": None})
            break
        obj = _object(raw[cursor:end])
        tail = raw[end:].lstrip()
        if tail and tail[:1] not in {b",", b"}" if direct else b"]"}:
            obj = None
        if not direct and obj is not None:
            identity = obj.get("id")
            obj = obj["response"] if set(obj) == {"id", "response"} else None
        rows.append({"id": identity, "response": obj})
        if not tail.startswith(b","):
            break
        cursor = len(raw) - len(tail) + 1
    result = parse_batch(list(expected), {"rows": rows})
    for item in result["cases"]:
        if item["status"] == "present" and not isinstance(item["row"]["response"], dict):
            item["status"] = "invalid"
    return result
