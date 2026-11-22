"""Exercise exact metadata and unknown fields on one pinned result page."""

from datetime import date, datetime
from hashlib import sha256
from json import dumps

import pytest

from bench.answer_specific_federal_register_records import document_facts, publication_page_facts

_NUMBER = "2024-22222"
_SCOPE = "the pinned Federal Register result page for document 2024-22222"


def page(*rows):
    return dumps({"count": 2914, "total_pages": 12, "results": rows}).encode()


def row(**fields):
    return {"document_number": _NUMBER, **fields}


def lookup(raw, *, number=_NUMBER, minimum_pages=12, pin=None, publication_date=None):
    return document_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if pin is None else pin,
        document_number=number,
        scope=_SCOPE,
        minimum_pages=minimum_pages,
        publication_date=publication_date,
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


def test_dated_document_binding_excludes_prior_or_undated_metadata():
    day = date(2024, 12, 2)
    tested = lookup(
        page(row(publication_date=day.isoformat(), type="Proposed Rule", page_length=12)),
        publication_date=day,
    )
    assert replies(tested) == ("yes", "unknown", "yes")
    assert all(fact.subject == f"{_NUMBER} published {day.isoformat()}" for fact in tested)
    with pytest.raises(ValueError, match="different publication date"):
        lookup(page(row(publication_date="2024-12-01", page_length=100)), publication_date=day)
    assert replies(lookup(page(row(type="Proposed Rule")), publication_date=day)) == (
        "unknown",
        "unknown",
        "unknown",
    )
    with pytest.raises(ValueError, match="calendar date"):
        lookup(page(), publication_date=datetime(2024, 12, 2))


def test_one_page_can_supply_fields_for_two_exact_documents_in_requested_order():
    day = date(2024, 12, 2)
    another = "2024-22220"
    raw = page(
        row(
            document_number=another, publication_date=day.isoformat(), type="Notice", page_length=6
        ),
        row(publication_date=day.isoformat(), type="Proposed Rule", significant=False),
    )
    pin = sha256(raw).hexdigest()
    result = publication_page_facts(
        raw,
        snapshot_sha256=pin,
        document_numbers=(_NUMBER, another),
        scope=_SCOPE,
        minimum_pages=6,
        publication_date=day,
    )
    first, second = result
    assert replies(first) == ("yes", "no", "unknown")
    assert replies(second) == ("no", "unknown", "yes")
    assert {fact.record_scope for fields in result for fact in fields} == {first[0].record_scope}
    for number, fields in zip((_NUMBER, another), result, strict=True):
        for fact, expected in zip(
            fields, lookup(raw, number=number, minimum_pages=6, publication_date=day), strict=True
        ):
            assert fact.field == f"{number}/{expected.field}"
            assert fact.question == expected.question
            assert fact.snapshot_sha256 == pin and fact.scope == _SCOPE


def test_missing_or_wrong_day_document_in_one_page_is_not_negative_evidence():
    day = date(2024, 12, 2)
    options = {
        "document_numbers": (_NUMBER, "2024-22220"),
        "scope": _SCOPE,
        "minimum_pages": 6,
        "publication_date": day,
    }
    one = row(publication_date=day.isoformat(), type="Proposed Rule")
    raw = page(one)
    found, missing = publication_page_facts(raw, snapshot_sha256=sha256(raw).hexdigest(), **options)
    assert replies(found) == ("yes", "unknown", "unknown")
    assert replies(missing) == ("unknown", "unknown", "unknown")
    bad = page(one, row(document_number="2024-22220", publication_date="2024-12-03", type="Rule"))
    with pytest.raises(ValueError, match="different publication date"):
        publication_page_facts(bad, snapshot_sha256=sha256(bad).hexdigest(), **options)
    with pytest.raises(ValueError, match="distinct document numbers"):
        publication_page_facts(
            raw,
            snapshot_sha256=sha256(raw).hexdigest(),
            **{**options, "document_numbers": (_NUMBER, _NUMBER)},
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
