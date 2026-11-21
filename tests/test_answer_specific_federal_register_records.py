"""Exercise exact metadata and unknown fields on one pinned result page."""

from hashlib import sha256
from json import dumps

import pytest

from bench.answer_specific_federal_register_records import document_facts

_NUMBER = "2024-22222"
_SCOPE = "the pinned Federal Register result page for document 2024-22222"


def page(*rows):
    return dumps({"count": 2914, "total_pages": 12, "results": rows}).encode()


def row(**fields):
    return {"document_number": _NUMBER, **fields}


def lookup(raw, *, number=_NUMBER, minimum_pages=12, pin=None):
    return document_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if pin is None else pin,
        document_number=number,
        scope=_SCOPE,
        minimum_pages=minimum_pages,
    )


def replies(facts):
    return tuple(fact.reply for fact in facts)


def test_exact_document_independent_primitive_fields_and_inclusive_boundary():
    raw = page(
        row(type="Rule", significant=True, page_length=11, document_number="2024-22220"),
        row(type="Proposed Rule", significant=False, page_length=12),
    )
    proposed, significance, length = lookup(raw)
    assert replies((proposed, significance, length)) == ("yes", "no", "yes")
    assert (proposed.field, significance.field, length.field) == (
        "type",
        "significant",
        "page_length",
    )
    for fact in (proposed, significance, length):
        assert fact.kind == "Federal Register document record"
        assert fact.subject == _NUMBER
        assert fact.scope == _SCOPE
        assert fact.snapshot_sha256 == sha256(raw).hexdigest()
        assert _NUMBER in fact.question
    assert (
        length.question
        == "Is the recorded page count for Federal Register document 2024-22222 at least 12?"
    )
    assert replies(lookup(raw, number="2024-22220")) == ("no", "yes", "no")
    assert replies(lookup(raw, number="2024-2222")) == ("unknown", "unknown", "unknown")


def test_absent_and_null_values_remain_unknown_even_on_a_paginated_result():
    raw = page(row(type=None, significant=None))
    assert replies(lookup(raw)) == ("unknown", "unknown", "unknown")
    assert replies(lookup(page())) == ("unknown", "unknown", "unknown")
    assert replies(lookup(page(row(type="Notice", page_length=0)))) == ("no", "unknown", "no")
    assert replies(lookup(page(row(page_length=0)), minimum_pages=0)) == (
        "unknown",
        "unknown",
        "yes",
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"[]",
        b'{"results":null}',
        b'{"results":[{"document_number":"2024-22222","page_length":1,"page_length":99}]}',
        page({"type": "Proposed Rule"}),
        page(row(), row(type="Rule")),
        page(row(type=True)),
        page(row(type="proposed rule")),
        page(row(significant=1)),
        page(row(significant="false")),
        page(row(page_length=True)),
        page(row(page_length=-1)),
        page(row(page_length=12.0)),
        page(row(page_length="12")),
    ],
)
def test_malformed_or_ambiguous_publisher_rows_fail_closed(raw):
    with pytest.raises(ValueError):
        lookup(raw)


def test_invalid_evidence_pin_and_inexact_arguments_are_rejected():
    raw = page(row())
    with pytest.raises(ValueError, match="does not match"):
        lookup(raw, pin="0" * 64)
    with pytest.raises(ValueError, match="exact document number and scope"):
        lookup(raw, number=f"{_NUMBER} ")
    with pytest.raises(ValueError, match="threshold must be a nonnegative integer"):
        lookup(raw, minimum_pages=False)
