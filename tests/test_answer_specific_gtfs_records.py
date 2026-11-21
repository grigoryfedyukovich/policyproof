"""Validate archived GTFS scope, exact service identity and date exceptions."""

from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from bench.answer_specific_gtfs_records import service_facts

_DAY = date(2026, 8, 22)
_SCOPE = "the archived BART GTFS version 72"
_FEED = "feed_version,feed_start_date,feed_end_date\n72,20260112,20260830\n"
_TRIPS = "route_id,service_id,trip_id\n1,weekend,0001\n1,substitute,0002\n"
_CALENDAR = (
    "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
    "weekend,0,0,0,0,0,1,0,20260801,20260930\n"
    "substitute,0,0,0,0,0,1,0,20260801,20260930\n"
)
_EXCEPTIONS = "service_id,date,exception_type\n"


def make_zip(*, feed=_FEED, trips=_TRIPS, calendar=_CALENDAR, exceptions=_EXCEPTIONS, extra=()):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        files = (
            ("feed_info.txt", feed),
            ("trips.txt", trips),
            ("calendar.txt", calendar),
            ("calendar_dates.txt", exceptions),
            *extra,
        )
        for name, body in files:
            if body is not None:
                archive.writestr(name, body)
    return stream.getvalue()


def lookup(raw, *, version="72", trip="0001", day=_DAY, pin=None):
    return service_facts(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if pin is None else pin,
        feed_version=version,
        trip_id=trip,
        day=day,
        scope=_SCOPE,
    )


def replies(facts):
    return tuple(fact.reply for fact in facts)


def test_exact_trip_and_service_override_identity():
    raw = make_zip(exceptions=_EXCEPTIONS + "weekend,20260822,2\nsubstitute,20260823,2\n")
    regular, removed = lookup(raw)
    assert (regular.reply, removed.reply) == ("yes", "yes")
    assert (regular.field, removed.field) == (
        "regular calendar service",
        "date-specific service removal",
    )
    for fact in (regular, removed):
        assert fact.kind == "GTFS trip service record"
        assert fact.subject == "trip 0001 on 2026-08-22 in GTFS feed version 72"
        assert fact.scope == _SCOPE
        assert fact.snapshot_sha256 == sha256(raw).hexdigest()
        assert fact.subject in fact.question
    assert replies(lookup(raw, trip="0002")) == ("yes", "no")
    assert replies(lookup(raw, trip="1")) == ("unknown", "unknown")
    assert replies(lookup(raw, version="072")) == ("unknown", "unknown")


def test_addition_is_explicit_on_its_day_and_leaves_regular_calendar_separate():
    raw = make_zip(exceptions=_EXCEPTIONS + "weekend,20260823,1\n")
    assert replies(lookup(raw, day=date(2026, 8, 23))) == ("no", "no")
    assert replies(lookup(raw)) == ("yes", "no")
    additions_only = make_zip(calendar=None, exceptions=_EXCEPTIONS + "weekend,20260823,1\n")
    assert replies(lookup(additions_only, day=date(2026, 8, 23))) == ("unknown", "no")
    assert replies(lookup(additions_only, trip="0002")) == ("unknown", "unknown")


def test_absence_requires_covered_version_exact_service_and_an_exceptions_table():
    assert replies(lookup(make_zip(exceptions=None))) == ("yes", "unknown")
    assert replies(lookup(make_zip())) == ("yes", "no")
    assert replies(lookup(make_zip(calendar=None))) == ("unknown", "unknown")
    assert replies(lookup(make_zip(trips=None))) == ("unknown", "unknown")
    assert replies(lookup(make_zip(feed=None))) == ("unknown", "unknown")
    assert replies(lookup(make_zip(feed=_FEED.replace("20260830", "")))) == ("unknown", "unknown")
    missing_exact_calendar = make_zip(calendar=_CALENDAR.replace("weekend,", "foreign,"))
    assert replies(lookup(missing_exact_calendar)) == ("unknown", "unknown")


def test_explicit_date_override_beyond_documented_coverage_is_unknown():
    raw = make_zip(exceptions=_EXCEPTIONS + "weekend,20260905,2\n")
    assert replies(lookup(raw, day=date(2026, 9, 5))) == ("unknown", "unknown")
    assert replies(lookup(raw, day=date(2026, 8, 30))) == ("no", "no")
    assert replies(lookup(raw, day=date(2026, 1, 12))) == ("no", "no")
    assert replies(lookup(raw, day=date(2026, 1, 11))) == ("unknown", "unknown")


def test_zip_member_selection_stays_at_the_exact_root_filename():
    raw = make_zip(
        exceptions=None,
        extra=(("nested/calendar_dates.txt", _EXCEPTIONS + "weekend,20260822,2\n"),),
    )
    assert replies(lookup(raw)) == ("yes", "unknown")
    with pytest.warns(UserWarning, match="Duplicate name"):
        duplicate = make_zip(extra=(("calendar_dates.txt", _EXCEPTIONS),))
    with pytest.raises(ValueError, match="ambiguous GTFS archive member"):
        lookup(duplicate)


@pytest.mark.parametrize(
    "raw",
    [
        b"not a ZIP",
        make_zip(feed=_FEED + "72,20260112,20260830\n"),
        make_zip(trips=_TRIPS + "1,substitute,0001\n"),
        make_zip(calendar=_CALENDAR + _CALENDAR.splitlines()[1] + "\n"),
        make_zip(calendar=_CALENDAR.replace(",1,0,", ",2,0,")),
        make_zip(exceptions=_EXCEPTIONS + "weekend,20260822,2\nweekend,20260822,1\n"),
        make_zip(exceptions=_EXCEPTIONS + "weekend,20260822\n"),
        make_zip(exceptions=_EXCEPTIONS + "weekend,2026-08-22,2\n"),
        make_zip(exceptions=_EXCEPTIONS + "weekend,20260822,3\n"),
        make_zip(exceptions="service_id,date,exception_type,date\n"),
    ],
)
def test_malformed_or_ambiguous_sources_cannot_establish_definite_facts(raw):
    with pytest.raises(ValueError):
        lookup(raw)


def test_requests_require_a_pinned_archive_and_exact_calendar_date():
    raw = make_zip()
    with pytest.raises(ValueError, match="does not match"):
        lookup(raw, pin="a" * 64)
    with pytest.raises(ValueError, match="exact feed version, trip, date and scope"):
        lookup(raw, day=datetime(2026, 8, 22, 11, 0))
