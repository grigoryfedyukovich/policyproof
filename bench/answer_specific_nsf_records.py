"""Dated observations from a pinned NSF Award Search detail response."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from bench.answer_specific_catalogue_records import load_json

_AWARD_ID = re.compile(r"[0-9]{7}")
_CALENDAR_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")


@dataclass(frozen=True)
class AwardDates:
    """Dates reported by the frozen edition for one NSF award ID."""

    award_id: str
    issued_on: date
    starts_on: date
    expires_on: date
    last_amended_on: date
    snapshot_sha256: str


def _field_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    match = _CALENDAR_DATE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("expected an exact NSF calendar date in MM/DD/YYYY form")
    month, day, year = map(int, match.groups())
    try:
        return date(year, month, day)
    except ValueError as error:
        raise ValueError("invalid NSF calendar date") from error


def read_award_dates(
    raw: bytes, *, snapshot_sha256: str, award_id: str, as_of: date
) -> AwardDates | None:
    """Bind an exact award detail record whose last amendment predates the cutoff.

    The caller pins the response from the official exact-award endpoint. Missing
    dates, an empty result or a later amendment leave historical dates unknown.
    The record describes the award's dates and does not establish applicant role
    or whether an award-specific policy exception applied.
    """
    if (
        not isinstance(award_id, str)
        or not _AWARD_ID.fullmatch(award_id)
        or type(as_of) is not date
    ):
        raise ValueError("NSF lookup requires an exact award ID and calendar cutoff")
    payload = load_json(raw, snapshot_sha256)
    response = payload.get("response") if isinstance(payload, dict) else None
    if not isinstance(response, dict):
        raise ValueError("invalid NSF Award Search response envelope")
    rows, meta = response.get("award"), response.get("metadata")
    if (
        not isinstance(rows, list)
        or len(rows) > 1
        or not isinstance(meta, dict)
        or any(type(meta.get(key)) is not int for key in ("offset", "rpp", "totalCount"))
        or meta["offset"] != 0
        or meta["rpp"] <= 0
        or meta["totalCount"] != len(rows)
    ):
        raise ValueError("NSF detail response must describe one exact award or an empty result")
    if not rows:
        return None
    award = rows[0]
    if (
        not isinstance(award, dict)
        or award.get("id") != award_id
        or award.get("agency") != "NSF"
        or award.get("awardAgencyCode") != "4900"
    ):
        raise ValueError("NSF award detail does not match the requested identity")
    issued = _field_date(award.get("date"))
    start = _field_date(award.get("startDate"))
    expiration = _field_date(award.get("expDate"))
    amended = _field_date(award.get("latestAmendmentDate"))
    if issued is None or start is None or expiration is None or amended is None:
        return None
    if start > expiration or issued > amended:
        raise ValueError("invalid NSF award date order")
    if amended > as_of:
        return None
    return AwardDates(award_id, issued, start, expiration, amended, snapshot_sha256)
