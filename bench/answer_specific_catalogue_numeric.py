"""Exact-row numeric facts from pinned NASA and USGS catalogue snapshots."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{label} must be a nonblank exact identifier")
    return value


def _object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _select_row(rows: object, key: str, subject: str) -> dict[str, Any]:
    if not isinstance(rows, list):
        raise ValueError("catalogue records must be an array")
    records = {}
    for value in rows:
        row = _object(value, "catalogue record")
        identifier = _identifier(row.get(key), key)
        if identifier in records:
            raise ValueError(f"ambiguous catalogue identifier {identifier!r}")
        records[identifier] = row
    return records.get(subject, {})


def _number(value: object, label: str) -> Decimal | None:
    if value is None:
        return None
    if type(value) is int:
        return Decimal(value)
    if isinstance(value, Decimal) and value.is_finite():
        return value
    raise ValueError(f"{label} must be a finite number or null")


def _threshold_text(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("catalogue thresholds require a finite Decimal")
    rendered = format(value, "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _at_most(value: Decimal | None, threshold: Decimal) -> FactReply:
    if value is None:
        return "unknown"
    return "yes" if value <= threshold else "no"


def planet_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    name: str,
    scope: str,
    max_period_days: Decimal,
    max_radius_earth: Decimal,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Compare PSCompPars orbital period in days and planet radius in Earth radii."""
    name = _identifier(name, "planet name")
    period_limit = _threshold_text(max_period_days)
    radius_limit = _threshold_text(max_radius_earth)
    row = _select_row(load_json(raw, snapshot_sha256), "pl_name", name)
    period = _number(row.get("pl_orbper"), "pl_orbper")
    radius = _number(row.get("pl_rade"), "pl_rade")
    return (
        CatalogueFact(
            "Exoplanet composite record",
            name,
            "orbital period",
            scope,
            f"Does {name}'s recorded orbital period come in at {period_limit} days or less?",
            snapshot_sha256,
            _at_most(period, max_period_days),
        ),
        CatalogueFact(
            "Exoplanet composite record",
            name,
            "planet radius",
            scope,
            f"Is {name}'s recorded radius at most {radius_limit} Earth radii?",
            snapshot_sha256,
            _at_most(radius, max_radius_earth),
        ),
    )


def _event_matches_day(properties: dict[str, Any], event_day: date) -> bool:
    millis = properties.get("time")
    if millis is None:
        return False
    if type(millis) is not int:
        raise ValueError("USGS event time must be integer UTC epoch milliseconds")
    try:
        origin = _UTC_EPOCH + timedelta(milliseconds=millis)
    except OverflowError as exc:
        raise ValueError("USGS event time is outside the supported UTC range") from exc
    return origin.date() == event_day


def _event_depth(value: object) -> Decimal | None:
    if value is None:
        return None
    geometry = _object(value, "USGS event geometry")
    if geometry.get("type") != "Point":
        raise ValueError("USGS event geometry must be a Point")
    coordinates = geometry.get("coordinates")
    if coordinates is None:
        return None
    if not isinstance(coordinates, list) or len(coordinates) not in {2, 3}:
        raise ValueError(
            "USGS event coordinates must contain longitude, latitude and optional depth"
        )
    if any(_number(coordinate, "USGS event position") is None for coordinate in coordinates[:2]):
        raise ValueError("USGS event position requires longitude and latitude")
    return _number(coordinates[2], "USGS event depth") if len(coordinates) == 3 else None


def event_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    event_id: str,
    event_day: date,
    scope: str,
    min_magnitude: Decimal,
    max_depth_km: Decimal,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Compare preferred magnitude and depth for the exact USGS ID and origin UTC day."""
    event_id = _identifier(event_id, "event ID")
    if type(event_day) is not date:
        raise ValueError("USGS event day must be a calendar date in UTC")
    magnitude_limit = _threshold_text(min_magnitude)
    depth_limit = _threshold_text(max_depth_km)
    collection = _object(load_json(raw, snapshot_sha256), "USGS event collection")
    if collection.get("type") != "FeatureCollection":
        raise ValueError("USGS event catalogue must be a FeatureCollection")
    event = _select_row(collection.get("features"), "id", event_id)
    magnitude_reply: FactReply = "unknown"
    depth_reply: FactReply = "unknown"
    if event:
        if event.get("type") != "Feature":
            raise ValueError("USGS event record must be a Feature")
        value = event.get("properties")
        properties = {} if value is None else _object(value, "USGS event properties")
        if _event_matches_day(properties, event_day):
            magnitude = _number(properties.get("mag"), "USGS preferred magnitude")
            if magnitude is not None:
                magnitude_reply = "yes" if magnitude >= min_magnitude else "no"
            depth_reply = _at_most(_event_depth(event.get("geometry")), max_depth_km)
    return (
        CatalogueFact(
            "Archived event record",
            event_id,
            "preferred magnitude",
            scope,
            f"Is event {event_id}'s preferred magnitude at least {magnitude_limit}?",
            snapshot_sha256,
            magnitude_reply,
        ),
        CatalogueFact(
            "Archived event record",
            event_id,
            "depth",
            scope,
            f"Is event {event_id}'s catalogued depth at most {depth_limit} kilometres?",
            snapshot_sha256,
            depth_reply,
        ),
    )
