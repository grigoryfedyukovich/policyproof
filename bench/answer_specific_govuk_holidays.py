"""Corroborate a scoped GOV.UK holiday date with pinned JSON and iCalendar."""

from __future__ import annotations

import re
from datetime import date

from bench.answer_specific_catalogue_records import CatalogueFact, load_json, verify_snapshot
from bench.answer_specific_policy_qa_v1 import FactReply

_REGIONS = {
    "northern-ireland": "Northern Ireland",
    "england-and-wales": "England and Wales",
    "scotland": "Scotland",
}
_EVENT_METADATA = {"DESCRIPTION", "DTSTAMP", "SEQUENCE", "SUMMARY", "UID"}
_CALENDAR_HEADERS = {"VERSION": "2.0", "METHOD": "PUBLISH", "CALSCALE": "GREGORIAN"}


def _json_days(data: object, region: str) -> set[date]:
    division = data.get(region) if isinstance(data, dict) else None
    if not isinstance(division, dict) or division.get("division") != region:
        raise ValueError("GOV.UK holiday JSON must bind the requested division")
    events = division.get("events")
    if not isinstance(events, list):
        raise ValueError("GOV.UK holiday division must contain an events array")
    days: set[date] = set()
    for entry in events:
        value = entry.get("date") if isinstance(entry, dict) else None
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise ValueError("GOV.UK holiday events require exact ISO dates")
        day = date.fromisoformat(value)
        if day in days:
            raise ValueError("duplicate GOV.UK holiday JSON date")
        days.add(day)
    return days


def _unfold(raw: bytes) -> list[str]:
    lines: list[bytes] = []
    for line in raw.splitlines():
        if line.startswith((b" ", b"\t")):
            if not lines:
                raise ValueError("iCalendar fold has no preceding content line")
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return [line.decode("utf-8") for line in lines]


def _ics_days(raw: bytes) -> set[date]:
    lines = _unfold(raw)
    if (
        len(lines) < 2
        or lines[0].upper() != "BEGIN:VCALENDAR"
        or lines[-1].upper() != "END:VCALENDAR"
    ):
        raise ValueError("expected one GOV.UK iCalendar document")
    headers: set[str] = set()
    days: set[date] = set()
    event: dict[str, date] | None = None
    for line in lines[1:-1]:
        field, colon, value = line.partition(":")
        field = field.upper()
        name = field.partition(";")[0]
        if not colon or not name:
            raise ValueError("invalid GOV.UK iCalendar content line")
        if name == "BEGIN":
            if field != "BEGIN" or value.upper() != "VEVENT" or event is not None:
                raise ValueError("expected one flat GOV.UK VEVENT component")
            event = {}
        elif name == "END":
            if (
                field != "END"
                or value.upper() != "VEVENT"
                or event is None
                or "DTSTART" not in event
            ):
                raise ValueError("incomplete GOV.UK iCalendar event")
            start = event["DTSTART"]
            if "DTEND" in event and (event["DTEND"] - start).days != 1:
                raise ValueError("GOV.UK iCalendar event must span one day")
            if start in days:
                raise ValueError("duplicate GOV.UK iCalendar date")
            days.add(start)
            event = None
        elif event is not None:
            if name in _EVENT_METADATA:
                continue
            if (
                name not in {"DTSTART", "DTEND"}
                or field != f"{name};VALUE=DATE"
                or name in event
                or re.fullmatch(r"[0-9]{8}", value) is None
            ):
                raise ValueError("unsupported or ambiguous GOV.UK iCalendar event property")
            event[name] = date.fromisoformat(value)
        else:
            expected = _CALENDAR_HEADERS.get(name)
            if (
                field != name
                or name in headers
                or (name == "PRODID" and not value)
                or (name != "PRODID" and value.upper() != expected)
            ):
                raise ValueError("unsupported or ambiguous GOV.UK iCalendar header")
            headers.add(name)
    if event is not None or "VERSION" not in headers:
        raise ValueError("incomplete GOV.UK iCalendar document")
    return days


def holiday_fact(
    raw: bytes,
    *,
    snapshot_sha256: str,
    region: str,
    day: date,
    scope: str,
    calendar_raw: bytes,
    calendar_sha256: str,
) -> CatalogueFact:
    """Check a date in the exact region after the pinned yearly date sets agree.

    The caller supplies the ICS pin associated with the official regional URL.
    The fact carries the primary JSON digest.
    """
    if not isinstance(region, str) or region not in _REGIONS:
        raise ValueError("GOV.UK holiday lookup requires a supported exact region")
    if type(day) is not date or not isinstance(scope, str) or not scope.strip():
        raise ValueError("GOV.UK holiday lookup requires an exact date and nonempty scope")
    data = load_json(raw, snapshot_sha256)
    verify_snapshot(calendar_raw, calendar_sha256)
    json_year = {event for event in _json_days(data, region) if event.year == day.year}
    ics_year = {event for event in _ics_days(calendar_raw) if event.year == day.year}
    if json_year != ics_year:
        raise ValueError("GOV.UK holiday date sets disagree in the requested year")

    reply: FactReply = "unknown" if not json_year else "yes" if day in json_year else "no"
    name = _REGIONS[region]
    exact = day.isoformat()
    return CatalogueFact(
        "GOV.UK bank-holiday calendar",
        name,
        f"event date {exact}",
        scope,
        f"Does the GOV.UK calendar for {name} list a bank holiday on {exact}?",
        snapshot_sha256,
        reply,
    )
