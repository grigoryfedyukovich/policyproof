"""Exact regular-service and removal facts from pinned GTFS ZIP bytes."""

from __future__ import annotations

import csv
import re
import stat
from datetime import date
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile

from bench.answer_specific_catalogue_records import CatalogueFact, verify_snapshot
from bench.answer_specific_policy_qa_v1 import FactReply

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MAX_MEMBER_BYTES = 16 * 1024 * 1024


def _label(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _rows(
    archive: ZipFile, filename: str, required: tuple[str, ...] = ()
) -> list[dict[str, str]] | None:
    entries = [entry for entry in archive.infolist() if entry.orig_filename == filename]
    if not entries:
        return None
    if len(entries) != 1:
        raise ValueError(f"ambiguous GTFS archive member {filename}")
    entry = entries[0]
    member_type = stat.S_IFMT(entry.external_attr >> 16) if entry.create_system == 3 else 0
    if member_type not in {0, stat.S_IFREG} or entry.flag_bits & 1:
        raise ValueError(f"GTFS member must be an unencrypted regular file: {filename}")
    if entry.file_size > _MAX_MEMBER_BYTES:
        raise ValueError(f"GTFS member is too large: {filename}")
    try:
        text = archive.read(entry).decode("utf-8-sig")
        reader = csv.reader(StringIO(text, newline=""), strict=True)
        columns = next(reader, [])
        if (
            not columns
            or any(not _label(column) for column in columns)
            or len(set(columns)) != len(columns)
            or not set(required).issubset(columns)
        ):
            raise ValueError(f"invalid GTFS columns in {filename}")
        return [dict(zip(columns, row, strict=True)) for row in reader if row]
    except (csv.Error, NotImplementedError) as exc:
        raise ValueError(f"invalid GTFS member {filename}") from exc


def _day(value: str) -> date:
    if re.fullmatch(r"[0-9]{8}", value) is None:
        raise ValueError(f"expected an exact GTFS date, got {value!r}")
    return date.fromisoformat(value)


def _date_range(start: str, end: str) -> tuple[date, date]:
    first, last = _day(start), _day(end)
    if first > last:
        raise ValueError("GTFS date range is inverted")
    return first, last


def _covered(archive: ZipFile, feed_version: str, day: date) -> bool:
    rows = _rows(archive, "feed_info.txt")
    if not rows:
        return False
    if len(rows) != 1:
        raise ValueError("ambiguous GTFS feed metadata")
    row = rows[0]
    if row.get("feed_version") != feed_version:
        return False
    start, end = row.get("feed_start_date"), row.get("feed_end_date")
    if not start or not end:
        return False
    first, last = _date_range(start, end)
    return first <= day <= last


def _trip_service(archive: ZipFile, trip_id: str) -> str | None:
    rows = _rows(archive, "trips.txt", ("trip_id", "service_id")) or []
    trips = {}
    for row in rows:
        trip, service = row["trip_id"], row["service_id"]
        if not _label(trip) or not _label(service) or trip in trips:
            raise ValueError("invalid or ambiguous GTFS trip identity")
        trips[trip] = service
    return trips.get(trip_id)


def _regular(archive: ZipFile, service: str, day: date) -> FactReply:
    rows = (
        _rows(archive, "calendar.txt", ("service_id", *_WEEKDAYS, "start_date", "end_date")) or []
    )
    eligible = {}
    for row in rows:
        key = row["service_id"]
        if (
            not _label(key)
            or key in eligible
            or any(row[name] not in {"0", "1"} for name in _WEEKDAYS)
        ):
            raise ValueError("invalid or ambiguous GTFS weekly calendar")
        first, last = _date_range(row["start_date"], row["end_date"])
        eligible[key] = first <= day <= last and row[_WEEKDAYS[day.weekday()]] == "1"
    if service not in eligible:
        return "unknown"
    return "yes" if eligible[service] else "no"


def _removal(archive: ZipFile, service: str, day: date, *, known_weekly: bool) -> FactReply:
    rows = _rows(archive, "calendar_dates.txt", ("service_id", "date", "exception_type"))
    if rows is None:
        return "unknown"
    known_services = set()
    exceptions = {}
    for row in rows:
        key = (row["service_id"], _day(row["date"]))
        kind = row["exception_type"]
        if not _label(key[0]) or kind not in {"1", "2"} or key in exceptions:
            raise ValueError("invalid or ambiguous GTFS calendar exception")
        known_services.add(key[0])
        exceptions[key] = kind
    exception = exceptions.get((service, day))
    if exception == "2":
        return "yes"
    if exception == "1":
        # An affirmative addition answers the removal question only.
        return "no"
    if known_weekly or service in known_services:
        return "no"
    return "unknown"


def service_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    feed_version: str,
    trip_id: str,
    day: date,
    scope: str,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Report weekly service and explicit removal within a documented feed window.

    A date addition does not change the weekly-calendar answer. An absent
    removal is conclusive only in the pinned feed's explicit exceptions table
    after the trip and its service have been identified.
    """
    verify_snapshot(raw, snapshot_sha256)
    if not all(_label(value) for value in (feed_version, trip_id, scope)) or type(day) is not date:
        raise ValueError("GTFS service lookup requires an exact feed version, trip, date and scope")
    regular: FactReply = "unknown"
    removal: FactReply = "unknown"
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if _covered(archive, feed_version, day):
                service = _trip_service(archive, trip_id)
                if service is not None:
                    regular = _regular(archive, service, day)
                    removal = _removal(archive, service, day, known_weekly=regular != "unknown")
    except BadZipFile as exc:
        raise ValueError("invalid GTFS ZIP snapshot") from exc

    kind = "GTFS trip service record"
    subject = f"trip {trip_id} on {day.isoformat()} in GTFS feed version {feed_version}"
    return (
        CatalogueFact(
            kind,
            subject,
            "regular calendar service",
            scope,
            f"Does the regular weekly calendar schedule {subject}?",
            snapshot_sha256,
            regular,
        ),
        CatalogueFact(
            kind,
            subject,
            "date-specific service removal",
            scope,
            f"Does calendar_dates.txt explicitly remove service for {subject}?",
            snapshot_sha256,
            removal,
        ),
    )
