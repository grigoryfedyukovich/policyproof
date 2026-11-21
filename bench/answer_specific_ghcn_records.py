"""Scoped primitive observations from a NOAA GHCN-Daily station file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal, cast

from bench import answer_specific_experiment_io as io
from bench.answer_specific_policy_qa_v1 import FactReply

Element = Literal["TMAX", "TMIN", "PRCP"]
Test = Literal["at_least", "zero", "blank_measurement_flag", "blank_quality_flag"]
_ELEMENTS = {"TMAX", "TMIN", "PRCP"}


@dataclass(frozen=True, slots=True)
class StationDate:
    station_id: str
    day: date

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9]{11}", self.station_id) or type(self.day) is not date:
            raise ValueError("a GHCN station code and exact calendar date are required")

    @property
    def subject(self) -> str:
        return f"station {self.station_id} on {self.day.isoformat()}"


@dataclass(frozen=True, slots=True)
class Reading:
    element: Element
    value_tenths: int | None
    measurement_flag: str
    quality_flag: str
    source_flag: str


@dataclass(frozen=True, slots=True)
class StationDay:
    identity: StationDate
    snapshot_sha256: str
    readings: tuple[Reading, ...]


def read_station_day(raw: bytes, identity: StationDate) -> StationDay:
    """Select exact station/date fields from the captured .dly bytes.

    GHCN-Daily uses tenths of Celsius or tenths of a millimetre here. The
    VALUE and MFLAG/QFLAG/SFLAG bytes stay distinct, even when VALUE is zero.
    """
    station_month = f"{identity.station_id}{identity.day.year:04d}{identity.day.month:02d}"
    start = 21 + 8 * (identity.day.day - 1)
    readings = {}
    for row in raw.decode("ascii").splitlines():
        if not row:
            continue
        if len(row) != 269 or row[:11] != identity.station_id:
            raise ValueError("captured file does not contain one exact GHCN station")
        if row[:17] != station_month or row[17:21] not in _ELEMENTS:
            continue
        element = cast(Element, row[17:21])
        if element in readings:
            raise ValueError("ambiguous GHCN station, month and element")
        cell = row[start : start + 8]
        number = int(cell[:5])
        readings[element] = Reading(
            element, None if number == -9999 else number, *(flag.strip() for flag in cell[5:])
        )
    return StationDay(identity, io._digest(raw), tuple(readings.values()))


@dataclass(frozen=True, slots=True)
class Predicate:
    """One test on a numeric value or one flag of a named daily element."""

    element: Element
    test: Test
    threshold_tenths: int | None = None

    def __post_init__(self) -> None:
        if self.element not in _ELEMENTS or self.test not in {
            "at_least",
            "zero",
            "blank_measurement_flag",
            "blank_quality_flag",
        }:
            raise ValueError("unsupported GHCN predicate")
        if self.test == "at_least":
            if self.element == "PRCP" or type(self.threshold_tenths) is not int:
                raise ValueError("temperature threshold requires integer tenths of Celsius")
        elif self.threshold_tenths is not None or (self.test == "zero" and self.element != "PRCP"):
            raise ValueError("zero applies only to precipitation; flags need no threshold")

    def _field(self, identity: StationDate, scope: str) -> dict[str, Any]:
        component, condition = {
            "zero": ("value", "equal to zero"),
            "blank_measurement_flag": ("measurement flag", "blank"),
            "blank_quality_flag": ("quality flag", "blank"),
        }.get(self.test, ("value", ""))
        if self.test == "at_least":
            assert self.threshold_tenths is not None
            degrees = Decimal(self.threshold_tenths).scaleb(-1)
            condition = f"at least {degrees} degrees Celsius"
        label = f"{self.element} {component}"
        return {
            "question": f"Is the archived {label} for {identity.subject} {condition}?",
            "record_identity": {
                "kind": "NOAA GHCN-Daily station record",
                "subject": identity.subject,
                "field": label,
                "scope": scope,
            },
        }

    def coverage(self, identity: StationDate, *, scope: str, policy_clause: str) -> dict[str, Any]:
        """Describe the predicate for record QA before any value is supplied."""
        field = self._field(identity, scope)
        return {
            "primitive_question": field["question"],
            "record_identity": field["record_identity"],
            "policy_clause": policy_clause,
            "scenario_excerpt": scope,
        }

    def observation(self, day: StationDay, *, scope: str) -> dict[str, Any]:
        """Provide the literal, source-identified value for a captured lookup."""
        reading = next((r for r in day.readings if r.element == self.element), None)
        reply: FactReply = "unknown"
        if reading is not None and reading.value_tenths is not None:
            if self.test == "at_least":
                assert self.threshold_tenths is not None
                met = reading.value_tenths >= self.threshold_tenths
            elif self.test == "zero":
                met = reading.value_tenths == 0
            elif self.test == "blank_measurement_flag":
                met = reading.measurement_flag == ""
            else:
                met = reading.quality_flag == ""
            reply = "yes" if met else "no"
        return {
            **self._field(day.identity, scope),
            "snapshot_sha256": day.snapshot_sha256,
            "reply": reply,
        }
