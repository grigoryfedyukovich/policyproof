"""Literal metadata from a pinned Federal Register API result page."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_DOCUMENT_TYPES = {"Notice", "Presidential Document", "Proposed Rule", "Rule"}


def _label(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _documents(payload: object) -> dict[str, dict[str, object]]:
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Federal Register response requires a results array")
    indexed: dict[str, dict[str, object]] = {}
    for row in rows:
        if not isinstance(row, dict) or not _label(row.get("document_number")):
            raise ValueError("Federal Register rows require exact document numbers")
        number = row["document_number"]
        if number in indexed:
            raise ValueError(f"ambiguous Federal Register document number {number!r}")
        indexed[number] = row
    return indexed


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
    publication_date: date | None = None,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    """Check fields for the exact document, with an optional publication-date binding."""
    if not _label(document_number) or not _label(scope):
        raise ValueError("Federal Register lookup requires an exact document number and scope")
    if type(minimum_pages) is not int or minimum_pages < 0:
        raise ValueError("Federal Register page threshold must be a nonnegative integer")
    if publication_date is not None and type(publication_date) is not date:
        raise ValueError("Federal Register publication date must be a calendar date")
    row = _documents(load_json(raw, snapshot_sha256)).get(document_number, {})
    return _bound_facts(
        row, document_number, scope, minimum_pages, publication_date, snapshot_sha256
    )


def publication_page_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    document_numbers: tuple[str, ...],
    scope: str,
    minimum_pages: int,
    publication_date: date,
) -> tuple[tuple[CatalogueFact, CatalogueFact, CatalogueFact], ...]:
    """Read ordered document fields that can share one captured publisher page.

    Each field retains its exact document number. An absent or undated row
    supplies unknown fields, including on a partial result page.
    """
    if (
        not isinstance(document_numbers, tuple)
        or not document_numbers
        or any(not _label(number) for number in document_numbers)
        or len(set(document_numbers)) != len(document_numbers)
        or not _label(scope)
    ):
        raise ValueError(
            "Federal Register page lookup requires distinct document numbers and scope"
        )
    if type(minimum_pages) is not int or minimum_pages < 0:
        raise ValueError("Federal Register page threshold must be a nonnegative integer")
    if type(publication_date) is not date:
        raise ValueError("Federal Register publication date must be a calendar date")
    indexed = _documents(load_json(raw, snapshot_sha256))
    subject = publication_date.isoformat()

    def in_page(document_number: str, fact: CatalogueFact) -> CatalogueFact:
        return replace(
            fact,
            kind="Federal Register exact dated page",
            subject=subject,
            field=f"{document_number}/{fact.field}",
        )

    documents = []
    for number in document_numbers:
        proposed, significant, length = _bound_facts(
            indexed.get(number, {}), number, scope, minimum_pages, publication_date, snapshot_sha256
        )
        documents.append(
            (in_page(number, proposed), in_page(number, significant), in_page(number, length))
        )
    return tuple(documents)


def _bound_facts(
    row: dict[str, object],
    document_number: str,
    scope: str,
    minimum_pages: int,
    publication_date: date | None,
    snapshot_sha256: str,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    description = f"Federal Register document {document_number}"
    subject = document_number
    if publication_date is not None:
        expected = publication_date.isoformat()
        observed = row.get("publication_date")
        if observed is None:
            row = {}
        elif observed != expected:
            raise ValueError("Federal Register document has a different publication date")
        subject += f" published {expected}"
        description += f" published on {expected}"

    def fact(field: str, question: str, reply: FactReply) -> CatalogueFact:
        return CatalogueFact(
            "Federal Register document record",
            subject,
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
