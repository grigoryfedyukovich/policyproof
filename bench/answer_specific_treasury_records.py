"""Exact Treasury auction metadata from a complete pinned Fiscal Data response."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_CUSIP = re.compile(r"[A-Z0-9]{9}")
_AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _auction_row(snapshot: object, day: str, cusip: str) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise ValueError("Treasury auction snapshot must be an object")
    rows, meta, links = (snapshot.get(key) for key in ("data", "meta", "links"))
    if not isinstance(rows, list) or not isinstance(meta, dict) or not isinstance(links, dict):
        raise ValueError("Treasury auction snapshot requires data, meta and links")
    count, total, pages = (meta.get(key) for key in ("count", "total-count", "total-pages"))
    if (
        any(type(value) is not int for value in (count, total, pages))
        or count != len(rows)
        or total != count
        or pages not in ({1} if rows else {0, 1})
        or any(key not in links or links[key] is not None for key in ("prev", "next"))
    ):
        raise ValueError("Treasury auction snapshot must contain a single complete result page")

    selected: dict[str, Any] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each Treasury auction row must be an object")
        if row.get("auction_date") == day and row.get("cusip") == cusip:
            if selected:
                raise ValueError(f"ambiguous Treasury auction for {day}/{cusip}")
            selected = row
    return selected


def _missing(value: object) -> bool:
    return value is None or value in ("", "null", "N/A")


def _matches(value: object, *, yes: str, no: tuple[str, ...], field: str) -> FactReply:
    if _missing(value):
        return "unknown"
    if value == yes:
        return "yes"
    if value in no:
        return "no"
    raise ValueError(f"invalid Treasury {field} value")


def _offering(value: object, threshold: Decimal) -> FactReply:
    if _missing(value):
        return "unknown"
    if isinstance(value, str) and _AMOUNT.fullmatch(value):
        amount = Decimal(value)
    elif type(value) is int:
        amount = Decimal(value)
    elif isinstance(value, Decimal):
        amount = value
    else:
        raise ValueError("Treasury offering_amt must be an exact decimal amount")
    if not amount.is_finite() or amount < 0:
        raise ValueError("Treasury offering_amt must be finite and nonnegative")
    return "yes" if amount < threshold else "no"


def auction_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    auction_day: date,
    cusip: str,
    scope: str,
    offering_below_usd: Decimal,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    """Check the security type, reopening and offering amount for one exact auction."""
    if (
        type(auction_day) is not date
        or not isinstance(cusip, str)
        or _CUSIP.fullmatch(cusip) is None
    ):
        raise ValueError("an exact Treasury auction date and CUSIP are required")
    if not isinstance(scope, str) or not scope or scope != scope.strip():
        raise ValueError("an exact Treasury auction scope is required")
    if not isinstance(offering_below_usd, Decimal) or not offering_below_usd.is_finite():
        raise ValueError("Treasury offering threshold requires a finite Decimal")

    day = auction_day.isoformat()
    row = _auction_row(load_json(raw, snapshot_sha256), day, cusip)
    subject = f"{day}/{cusip}"
    identity = f"the Treasury auction for CUSIP {cusip} on {day}"
    threshold = format(offering_below_usd, ",f")
    if "." in threshold:
        threshold = threshold.rstrip("0").rstrip(".")
    kind = "Treasury auction record"
    return (
        CatalogueFact(
            kind,
            subject,
            "security_type",
            scope,
            f"Was the security in {identity} recorded as a Bill?",
            snapshot_sha256,
            _matches(
                row.get("security_type"), yes="Bill", no=("Note", "Bond"), field="security_type"
            ),
        ),
        CatalogueFact(
            kind,
            subject,
            "reopening",
            scope,
            f"Was {identity} marked as a reopening?",
            snapshot_sha256,
            _matches(row.get("reopening"), yes="Yes", no=("No",), field="reopening"),
        ),
        CatalogueFact(
            kind,
            subject,
            "offering_amt",
            scope,
            f"Was the offering amount in {identity} below {threshold} US dollars?",
            snapshot_sha256,
            _offering(row.get("offering_amt"), offering_below_usd),
        ),
    )
