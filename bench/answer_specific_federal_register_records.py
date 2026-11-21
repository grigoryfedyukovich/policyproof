"""Literal metadata from a pinned Federal Register API result page."""

from __future__ import annotations

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_DOCUMENT_TYPES = {"Notice", "Presidential Document", "Proposed Rule", "Rule"}


def _label(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _document(payload: object, document_number: str) -> dict[str, object]:
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Federal Register response requires a results array")
    selected: dict[str, object] = {}
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not _label(row.get("document_number")):
            raise ValueError("Federal Register rows require exact document numbers")
        number = row["document_number"]
        if number in seen:
            raise ValueError(f"ambiguous Federal Register document number {number!r}")
        seen.add(number)
        if number == document_number:
            selected = row
    return selected


def _proposed(value: object) -> FactReply:
    if value is None:
        return "unknown"
    if not isinstance(value, str) or value not in _DOCUMENT_TYPES:
        raise ValueError("invalid Federal Register document type")
    return "yes" if value == "Proposed Rule" else "no"


def _significant(value: object) -> FactReply:
    if value is None:
        return "unknown"
    if type(value) is not bool:
        raise ValueError("Federal Register significance must be Boolean or null")
    return "yes" if value else "no"


def _long_enough(value: object, minimum_pages: int) -> FactReply:
    if value is None:
        return "unknown"
    if type(value) is not int or value < 0:
        raise ValueError("Federal Register page length must be a nonnegative integer or null")
    return "yes" if value >= minimum_pages else "no"


def document_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    document_number: str,
    scope: str,
    minimum_pages: int,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    """Check three published fields for one exact document on the pinned page."""
    if not _label(document_number) or not _label(scope):
        raise ValueError("Federal Register lookup requires an exact document number and scope")
    if type(minimum_pages) is not int or minimum_pages < 0:
        raise ValueError("Federal Register page threshold must be a nonnegative integer")
    row = _document(load_json(raw, snapshot_sha256), document_number)
    description = f"Federal Register document {document_number}"

    def fact(field: str, question: str, reply: FactReply) -> CatalogueFact:
        return CatalogueFact(
            "Federal Register document record",
            document_number,
            field,
            scope,
            question,
            snapshot_sha256,
            reply,
        )

    return (
        fact(
            "type",
            f"Does {description} have document type Proposed Rule?",
            _proposed(row.get("type")),
        ),
        fact(
            "significant",
            f"Is the significance flag for {description} true?",
            _significant(row.get("significant")),
        ),
        fact(
            "page_length",
            f"Is the recorded page count for {description} at least {minimum_pages}?",
            _long_enough(row.get("page_length"), minimum_pages),
        ),
    )
