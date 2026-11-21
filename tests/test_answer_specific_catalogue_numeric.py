"""Check exact catalogue bindings and independently evaluated numeric fields."""

from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256

import pytest

from bench.answer_specific_catalogue_numeric import event_facts, planet_facts

_NASA_SCOPE = "the captured NASA PSCompPars table"
_USGS_SCOPE = "the captured USGS catalog for event day 2022-05-01 UTC"


def planet(raw, *, name="Kepler-10 b", digest=None, max_period=Decimal("10")):
    return planet_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if digest is None else digest,
        name=name,
        scope=_NASA_SCOPE,
        max_period_days=max_period,
        max_radius_earth=Decimal("2.00"),
    )


def feature(*, millis="1651363200000", mag="5.5", coords="[1,2,40]", event_id="us0000abc"):
    return (
        f'{{"type":"Feature","id":"{event_id}","properties":{{"time":{millis},"mag":{mag}}},'
        f'"geometry":{{"type":"Point","coordinates":{coords}}}}}'
    )


def events(*features):
    return ('{"type":"FeatureCollection","features":[' + ",".join(features) + "]}").encode()


def event(raw, *, day=date(2022, 5, 1), event_id="us0000abc", digest=None):
    return event_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if digest is None else digest,
        event_id=event_id,
        event_day=day,
        scope=_USGS_SCOPE,
        min_magnitude=Decimal("5.5"),
        max_depth_km=Decimal("40"),
    )


def replies(facts):
    return tuple(fact.reply for fact in facts)


def test_planet_facts_preserve_exact_decimal_comparison_and_binding():
    raw = b"""[
        {"pl_name":"Kepler-10 c","pl_orbper":1,"pl_rade":1},
        {"pl_name":"Kepler-10 b","pl_orbper":10,"pl_rade":2.000000000000000000001}
    ]"""
    period, radius = planet(raw)
    assert period.reply == "yes"
    assert radius.reply == "no"
    assert (period.field, radius.field) == ("orbital period", "planet radius")
    assert radius.question == "Is Kepler-10 b's recorded radius at most 2 Earth radii?"
    for fact in (period, radius):
        assert fact.kind == "Exoplanet composite record"
        assert fact.subject == "Kepler-10 b"
        assert fact.scope == _NASA_SCOPE
        assert fact.snapshot_sha256 == sha256(raw).hexdigest()
    assert replies(planet(raw, name="kepler-10 b")) == ("unknown", "unknown")


def test_nasa_missing_value_stays_unknown_independently():
    assert replies(planet(b'[{"pl_name":"Kepler-10 b","pl_orbper":null}]')) == (
        "unknown",
        "unknown",
    )
    assert replies(planet(b'[{"pl_name":"Kepler-10 b","pl_rade":3}]')) == ("unknown", "no")


@pytest.mark.parametrize(
    "raw",
    [
        b'[{"pl_name":"Kepler-10 b","pl_orbper":true}]',
        b'[{"pl_name":"Kepler-10 b","pl_rade":"1"}]',
        b'[{"pl_name":"Kepler-10 b","pl_rade":1,"pl_rade":3}]',
        b'[{"pl_name":"Kepler-10 b"},{"pl_name":"Kepler-10 b"}]',
        b'[{"pl_name":null,"pl_orbper":1}]',
        b'{"pl_name":"Kepler-10 b","pl_orbper":1}',
    ],
)
def test_nasa_invalid_or_ambiguous_records_fail_closed(raw):
    with pytest.raises(ValueError):
        planet(raw)


def test_nasa_checks_hash_and_requires_a_finite_decimal_cutoff():
    with pytest.raises(ValueError):
        planet(b"[]", digest="a" * 64)
    with pytest.raises(ValueError):
        planet(b"[]", max_period=Decimal("NaN"))


def test_usgs_inclusive_cutoffs_and_exact_utc_day():
    raw = events(feature(), feature(event_id="us0000abd", mag="6", coords="[1,2,30]"))
    magnitude, depth = event(raw)
    assert (magnitude.reply, depth.reply) == ("yes", "yes")
    assert (magnitude.field, depth.field) == ("preferred magnitude", "depth")
    assert magnitude.question == "Is event us0000abc's preferred magnitude at least 5.5?"
    for fact in (magnitude, depth):
        assert fact.kind == "Archived event record"
        assert fact.subject == "us0000abc"
        assert fact.scope == _USGS_SCOPE
        assert fact.snapshot_sha256 == sha256(raw).hexdigest()
    assert replies(event(raw, day=date(2022, 4, 30))) == ("unknown", "unknown")
    assert replies(event(raw, event_id="US0000ABC")) == ("unknown", "unknown")
    previous_day = events(feature(millis="1651363199999"))
    assert replies(event(previous_day)) == ("unknown", "unknown")
    assert replies(event(previous_day, day=date(2022, 4, 30))) == ("yes", "yes")


def test_usgs_independent_numeric_precision_and_missing_data():
    assert replies(event(events(feature(mag="5.499999999999999999999")))) == ("no", "yes")
    assert replies(event(events(feature(coords="[1,2,40.000000000000000000001]")))) == ("yes", "no")
    assert replies(event(events(feature(mag="null")))) == ("unknown", "yes")
    assert replies(event(events(feature(coords="[1,2]")))) == ("yes", "unknown")
    assert replies(event(events(feature(coords="[1,2,null]")))) == ("yes", "unknown")
    assert replies(event(events(feature(millis="null")))) == ("unknown", "unknown")


@pytest.mark.parametrize(
    "raw",
    [
        events(feature(millis="true")),
        events(feature(millis="1651363200000.0")),
        events(feature(millis="10000000000000000000000000000000")),
        events(feature(mag="false")),
        events(feature(coords='[1,2,"1"]')),
        events(feature(coords="[1,null,25]")),
        events(feature()).replace(b'"Point"', b'"MultiPoint"'),
        events(feature(), feature(mag="6")),
    ],
)
def test_usgs_invalid_or_ambiguous_records_fail_closed(raw):
    with pytest.raises(ValueError):
        event(raw)


def test_usgs_checks_hash_and_requires_a_calendar_date():
    raw = events(feature())
    with pytest.raises(ValueError):
        event(raw, digest="a" * 64)
    with pytest.raises(ValueError):
        event(raw, day=datetime(2022, 5, 1, 14, 2))
