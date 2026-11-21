"""Test exact annual World Bank lookups and complete response validation."""

from decimal import Decimal
from hashlib import sha256
from json import dumps

import pytest

from bench.answer_specific_world_bank_records import indicator_facts

_SCOPE = "the pinned World Bank entry for Brazil (BRA) in 2023"
_INTERNET = "IT.NET.USER.ZS"
_ELECTRICITY = "EG.ELC.ACCS.ZS"
_GDP = "NY.GDP.PCAP.CD"


def row(indicator, value, *, country="BRA", year="2023"):
    identity = dumps({"indicator": {"id": indicator}, "countryiso3code": country, "date": year})
    return identity if value is None else f'{identity[:-1]}, "value": {value}}}'


def archive(*rows, **meta):
    header = {"page": 1, "pages": 1, "per_page": 1800, "total": len(rows), **meta}
    return f"[{dumps(header)}, [{','.join(rows)}]]".encode()


def lookup(raw, *, country="BRA", year=2023, gdp=Decimal("25000"), pin=None):
    return indicator_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if pin is None else pin,
        country_code=country,
        year=year,
        scope=_SCOPE,
        min_internet_percent=Decimal("80"),
        min_electricity_percent=Decimal("95.00"),
        min_gdp_usd=gdp,
    )


def replies(facts):
    return tuple(fact.reply for fact in facts)


def test_exact_entity_year_indicator_and_decimal_precision():
    raw = archive(
        row(_INTERNET, "99", country="ARG"),
        row(_ELECTRICITY, "0", year="2022"),
        row("NY.GDP.MKTP.CD", "100000"),
        row(_INTERNET, "79.999999999999999999999"),
        row(_ELECTRICITY, "95"),
        row(_GDP, "25000.000000000000000000001"),
    )
    internet, electricity, gdp = lookup(raw)
    assert replies((internet, electricity, gdp)) == ("no", "yes", "yes")
    assert tuple(fact.field for fact in (internet, electricity, gdp)) == (
        _INTERNET,
        _ELECTRICITY,
        _GDP,
    )
    assert (
        electricity.question
        == "Does the World Bank entry for BRA in 2023 report that electricity access is at least 95 percent?"
    )
    assert (
        gdp.question
        == "Does the World Bank entry for BRA in 2023 report that GDP per person is at least 25,000 current US dollars?"
    )
    for fact in (internet, electricity, gdp):
        assert fact.kind == "World Bank entity-year record"
        assert fact.subject == "BRA/2023"
        assert fact.scope == _SCOPE
        assert fact.snapshot_sha256 == sha256(raw).hexdigest()
    assert replies(lookup(raw, country="ARG")) == ("yes", "unknown", "unknown")
    assert replies(lookup(raw, year=2022)) == ("unknown", "no", "unknown")


def test_missing_and_null_values_are_distinct_from_zero():
    raw = archive(row(_INTERNET, None), row(_ELECTRICITY, "null"), row(_GDP, "0"))
    assert replies(lookup(raw)) == ("unknown", "unknown", "no")
    assert replies(lookup(archive())) == ("unknown", "unknown", "unknown")
    assert replies(lookup(raw, country="MEX")) == ("unknown", "unknown", "unknown")


def test_publisher_aggregates_with_blank_codes_are_not_exact_entity_records():
    raw = archive(row(_INTERNET, "98", country=""), row(_INTERNET, "5", country=""))
    assert replies(lookup(raw)) == ("unknown", "unknown", "unknown")
    with pytest.raises(ValueError, match="exact three-letter entity code"):
        lookup(raw, country="")


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"[{}, null]",
        b"[{}, [], []]",
        archive(row(_INTERNET, "true")),
        archive(row(_ELECTRICITY, '"95"')),
        archive(row(_GDP, "NaN")),
        archive(row(_GDP, "25000"), row(_GDP, "25000")),
        archive(row(_INTERNET, "80", country="bra")),
        archive(row(_INTERNET, "80", year="2023Q1")),
        archive(row(_INTERNET, "80", year=2023)),
        archive(row(_INTERNET, "80"), pages=2),
        archive(row(_INTERNET, "80"), page=2),
        archive(row(_INTERNET, "80"), total=2),
        archive(row(_INTERNET, "80"), per_page=0),
        archive(row(_INTERNET, "80"), page=True),
    ],
)
def test_invalid_or_partial_response_fails_closed(raw):
    with pytest.raises(ValueError):
        lookup(raw)


def test_lookup_requires_pinned_bytes_and_exact_parameters():
    raw = archive(row(_INTERNET, "80"))
    assert replies(lookup(raw)) == ("yes", "unknown", "unknown")
    with pytest.raises(ValueError, match="does not match"):
        lookup(raw, pin="a" * 64)
    with pytest.raises(ValueError, match="annual year"):
        lookup(raw, year=True)
    with pytest.raises(ValueError, match="finite Decimal"):
        lookup(raw, gdp=Decimal("Infinity"))
