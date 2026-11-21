import hashlib
import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from bench.answer_specific_treasury_records import auction_facts

DAY = date(2024, 1, 2)
CUSIP = "912796Y52"
SCOPE = "the exact auction date and CUSIP together"
THRESHOLD = Decimal("30000000000")


def _row(**values):
    return {
        "auction_date": DAY.isoformat(),
        "cusip": CUSIP,
        "security_type": "Bill",
        "reopening": "No",
        "offering_amt": "29999999999.99",
        **values,
    }


def _response(*rows):
    return {
        "data": list(rows),
        "meta": {"count": len(rows), "total-count": len(rows), "total-pages": 1},
        "links": {"prev": None, "next": None},
    }


def _read(snapshot, **settings):
    raw = snapshot if isinstance(snapshot, bytes) else json.dumps(snapshot).encode()
    return auction_facts(
        raw,
        **{
            "auction_day": DAY,
            "cusip": CUSIP,
            "scope": SCOPE,
            "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
            "offering_below_usd": THRESHOLD,
            **settings,
        },
    )


def test_selects_exact_date_and_cusip_and_keeps_all_primitive_identities():
    response = _response(
        _row(auction_date="2024-01-03", security_type="Bond", reopening="Yes"),
        _row(cusip="912797GN1", security_type="Note", reopening="Yes"),
        _row(),
    )
    raw = json.dumps(response).encode()
    facts = _read(raw)
    assert tuple(fact.field for fact in facts) == ("security_type", "reopening", "offering_amt")
    assert tuple(fact.reply for fact in facts) == ("yes", "no", "yes")
    for fact in facts:
        assert fact.kind == "Treasury auction record"
        assert fact.subject == f"{DAY}/{CUSIP}"
        assert fact.scope == SCOPE
        assert fact.snapshot_sha256 == hashlib.sha256(raw).hexdigest()
        assert str(DAY) in fact.question and CUSIP in fact.question
    assert "below 30,000,000,000 US dollars?" in facts[2].question


def test_neither_matching_date_alone_nor_matching_cusip_alone_supplies_facts():
    response = _response(_row(auction_date="2024-01-03"), _row(cusip="912797GN1"))
    assert tuple(fact.reply for fact in _read(response)) == ("unknown",) * 3


@pytest.mark.parametrize("pages", [0, 1])
def test_empty_complete_archive_gives_unknown(pages):
    response = _response()
    response["meta"]["total-pages"] = pages
    assert tuple(fact.reply for fact in _read(response)) == ("unknown",) * 3


@pytest.mark.parametrize("value", [None, "", "null", "N/A"])
def test_missing_and_explicit_null_values_do_not_supply_negatives(value):
    fields = dict.fromkeys(("security_type", "reopening", "offering_amt"), value)
    assert tuple(fact.reply for fact in _read(_response(_row(**fields)))) == ("unknown",) * 3


def test_omitted_fields_do_not_suppress_a_known_reopening():
    row = {"auction_date": DAY.isoformat(), "cusip": CUSIP, "reopening": "Yes"}
    assert tuple(fact.reply for fact in _read(_response(row))) == ("unknown", "yes", "unknown")


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("29999999999.9999999999999999999", "yes"),
        ("30000000000.0000000000000000000", "no"),
        ("30000000000.0000000000000000001", "no"),
    ],
)
@pytest.mark.parametrize("numeric_json", [False, True])
def test_exact_decimal_strictly_below_threshold(amount, expected, numeric_json):
    raw = json.dumps(_response(_row(offering_amt=amount))).encode()
    if numeric_json:
        raw = raw.replace(json.dumps(amount).encode(), amount.encode())
    assert _read(raw)[-1].reply == expected


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("security_type", "BILL"),
        ("security_type", False),
        ("reopening", True),
        ("reopening", "Unknown"),
        ("offering_amt", True),
        ("offering_amt", "NaN"),
        ("offering_amt", "USD 10.50"),
        ("offering_amt", "10,000.50"),
        ("offering_amt", -1),
    ],
)
def test_invalid_exact_row_fields_are_rejected(field, value):
    with pytest.raises(ValueError, match=field):
        _read(_response(_row(**{field: value})))


def test_duplicate_exact_pair_is_ambiguous_even_when_values_agree():
    with pytest.raises(ValueError, match="ambiguous Treasury auction"):
        _read(_response(_row(), _row()))


@pytest.mark.parametrize(
    ("group", "field", "value"),
    [
        ("meta", "count", 0),
        ("meta", "count", True),
        ("meta", "total-count", 2),
        ("meta", "total-pages", 2),
        ("meta", "total-pages", 0),
        ("links", "next", "page 2"),
        ("links", "prev", "page 1"),
    ],
)
def test_incomplete_or_inconsistent_page_cannot_supply_values(group, field, value):
    response = _response(_row())
    response[group][field] = value
    with pytest.raises(ValueError, match="single complete result page"):
        _read(response)


def test_absent_next_link_is_not_an_explicit_end_of_pagination():
    response = _response(_row())
    del response["links"]["next"]
    with pytest.raises(ValueError, match="single complete result page"):
        _read(response)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"auction_day": datetime(2024, 1, 2)}, "exact Treasury auction date and CUSIP"),
        ({"cusip": CUSIP.lower()}, "exact Treasury auction date and CUSIP"),
        ({"scope": " "}, "exact Treasury auction scope"),
        ({"offering_below_usd": 30000000000}, "requires a finite Decimal"),
        ({"offering_below_usd": Decimal("Infinity")}, "requires a finite Decimal"),
        ({"snapshot_sha256": "0" * 64}, "does not match its SHA-256 pin"),
    ],
)
def test_requires_pinned_exact_query(settings, message):
    with pytest.raises(ValueError, match=message):
        _read(_response(_row()), **settings)
