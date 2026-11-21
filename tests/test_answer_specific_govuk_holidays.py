"""Exercise regional scope and independent annual holiday calendars."""

from datetime import date, datetime
from hashlib import sha256
from json import dumps

import pytest

from bench.answer_specific_govuk_holidays import holiday_fact

_DAY = date(2027, 4, 2)


def holidays(*days, region="scotland", division=None):
    return dumps(
        {
            region: {
                "division": region if division is None else division,
                "events": [{"date": day, "title": "Holiday"} for day in days],
            }
        }
    ).encode()


def calendar(*events):
    return (
        "\r\n".join(
            ("BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//uk.gov//EN", *events, "END:VCALENDAR")
        )
        + "\r\n"
    ).encode()


def event(start, *properties):
    return "\r\n".join(("BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{start}", *properties, "END:VEVENT"))


def lookup(raw, cal, *, region="scotland", day=_DAY, pin=None, cal_pin=None):
    return holiday_fact(
        raw,
        snapshot_sha256=sha256(raw).hexdigest() if pin is None else pin,
        region=region,
        day=day,
        scope=f"official list for {day.year}",
        calendar_raw=cal,
        calendar_sha256=sha256(cal).hexdigest() if cal_pin is None else cal_pin,
    )


def test_scoped_holiday_fact_requires_agreement_for_present_year():
    raw = holidays("2027-04-02", "2027-04-05")
    cal = calendar(event("20270402", "DTEND;VALUE=DATE:20270403"), event("20270405"))
    fact = lookup(raw, cal)
    assert fact.kind == "GOV.UK bank-holiday calendar"
    assert fact.subject == "Scotland"
    assert fact.field == "event date 2027-04-02"
    assert fact.scope == "official list for 2027"
    assert (
        fact.question == "Does the GOV.UK calendar for Scotland list a bank holiday on 2027-04-02?"
    )
    assert fact.snapshot_sha256 == sha256(raw).hexdigest()
    assert fact.reply == "yes"
    assert lookup(raw, cal, day=date(2027, 4, 3)).reply == "no"
    assert lookup(raw, cal, day=date(2033, 6, 13)).reply == "unknown"


def test_year_agreement_requires_the_entire_regional_date_set():
    raw = holidays("2027-04-02", "2027-04-05")
    with pytest.raises(ValueError, match="date sets disagree"):
        lookup(raw, calendar(event("20270402"), event("20270406")))
    with pytest.raises(ValueError, match="date sets disagree"):
        lookup(raw, calendar(event("20260402")))
    with pytest.raises(ValueError, match="date sets disagree"):
        lookup(holidays("2026-04-02"), calendar(event("20270402")))


def test_exact_regional_division_and_both_pins_are_required():
    raw = holidays("2027-04-02")
    cal = calendar(event("20270402"))
    with pytest.raises(ValueError, match="supported exact region"):
        lookup(raw, cal, region="Scotland")
    with pytest.raises(ValueError, match="bind the requested division"):
        lookup(raw, cal, region="northern-ireland")
    with pytest.raises(ValueError, match="bind the requested division"):
        lookup(holidays("2027-04-02", division="england-and-wales"), cal)
    with pytest.raises(ValueError, match="does not match"):
        lookup(raw, cal, pin="a" * 64)
    with pytest.raises(ValueError, match="does not match"):
        lookup(raw, cal, cal_pin="a" * 64)
    with pytest.raises(ValueError, match="exact date"):
        lookup(raw, cal, day=datetime(2027, 4, 2, 10))


def test_i_calendar_folds_before_interpreting_date_and_utf8():
    raw = holidays("2027-04-02")
    original = calendar(event("20270402", "SUMMARY:Fête"))
    folded = original.replace(b"20270402", b"2027\r\n 0402").replace(b"\xc3\xaa", b"\xc3\r\n\t\xaa")
    assert lookup(raw, folded).reply == "yes"


@pytest.mark.parametrize(
    "cal",
    [
        calendar("BEGIN:VEVENT\r\nEND:VEVENT"),
        calendar(event("20270402").replace("DTSTART;VALUE=DATE", "DTSTART;TZID=Europe/London")),
        calendar(event("20270402T080000Z")),
        calendar(event("20270402", "DTEND;VALUE=DATE:20270404")),
        calendar(event("20270402", "DTEND:20270403T000000Z")),
        calendar(event("20270402", "DURATION:P2D")),
        calendar(event("20270402", "RRULE:FREQ=YEARLY")),
        calendar(event("20270402", "RDATE;VALUE=DATE:20270403")),
        calendar(event("20270402", "EXDATE;VALUE=DATE:20270402")),
        calendar(event("20270402", "RECURRENCE-ID;VALUE=DATE:20270402")),
        calendar(event("20270402", "DTSTART;VALUE=DATE:20270403")),
        calendar(event("20270402"), event("20270402")),
        calendar(event("20270402").replace("END:VEVENT", "")),
        calendar(event("20270402")) * 2,
    ],
)
def test_unsupported_calendar_events_cannot_establish_a_definite_reply(cal):
    with pytest.raises(ValueError):
        lookup(holidays("2027-04-02"), cal)


@pytest.mark.parametrize(
    "raw", [holidays("2027-04-02", "2027-04-02"), holidays("20270402"), holidays(None)]
)
def test_invalid_holiday_json_dates_fail_closed(raw):
    with pytest.raises(ValueError):
        lookup(raw, calendar(event("20270402")))
