"""Exercise the source flags and exact station/date boundary."""

from datetime import date

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_ghcn_records as ghcn

STATION = "USW00094728"
SCOPE = "the July station archive"


def month(element, cells, *, station=STATION, year=2024):
    data = [cells.get(day, (-9999, " ", " ", " ")) for day in range(1, 32)]
    return (
        f"{station}{year}07{element}"
        + "".join(f"{value:5}{mflag}{qflag}{sflag}" for value, mflag, qflag, sflag in data)
        + "\n"
    ).encode()


def test_numeric_precipitation_and_flags_remain_separate():
    raw = month("PRCP", {7: (0, "T", " ", "W"), 10: (0, " ", "X", "W")})
    trace = ghcn.read_station_day(raw, ghcn.StationDate(STATION, date(2024, 7, 7)))
    quality_fail = ghcn.read_station_day(raw, ghcn.StationDate(STATION, date(2024, 7, 10)))
    predicates = [
        ghcn.Predicate("PRCP", "zero"),
        ghcn.Predicate("PRCP", "blank_measurement_flag"),
        ghcn.Predicate("PRCP", "blank_quality_flag"),
    ]
    for day, answers in ((trace, ["yes", "no", "yes"]), (quality_fail, ["yes", "yes", "no"])):
        fields = [predicate.observation(day, scope=SCOPE) for predicate in predicates]
        assert [field["reply"] for field in fields] == answers
        assert len({f["record_identity"]["field"] for f in fields}) == 3
        assert all(f["snapshot_sha256"] == io._digest(raw) for f in fields)
        assert all(f["record_identity"]["subject"] == day.identity.subject for f in fields)
    assert trace.readings[0].source_flag == "W"


def test_exact_date_and_missing_observations():
    raw = month("TMAX", {9: (278, " ", " ", "W")}, year=2023) + month(
        "TMAX", {9: (317, " ", " ", "W")}
    )
    threshold = ghcn.Predicate("TMAX", "at_least", 300)
    for year, day, expected in (
        (2023, 9, "no"),
        (2024, 9, "yes"),
        (2024, 10, "unknown"),
        (2025, 9, "unknown"),
    ):
        identity = ghcn.StationDate(STATION, date(year, 7, day))
        source = ghcn.read_station_day(raw, identity)
        reply = threshold.observation(source, scope=SCOPE)
        coverage = threshold.coverage(
            identity, scope=SCOPE, policy_clause="An exact policy clause."
        )
        assert reply["reply"] == expected
        assert reply["record_identity"] == coverage["record_identity"]
        assert reply["question"] == coverage["primitive_question"]
        if expected == "unknown":
            quality = ghcn.Predicate("TMAX", "blank_quality_flag")
            assert quality.observation(source, scope=SCOPE)["reply"] == "unknown"


@pytest.mark.parametrize("defect", ["duplicate", "foreign", "truncated"])
def test_invalid_station_sources_fail_closed(defect):
    raw = month("TMAX", {9: (278, " ", " ", "W")})
    if defect == "duplicate":
        raw += raw
    elif defect == "foreign":
        raw = month("TMAX", {9: (317, " ", " ", "W")}, station="USW00023234")
    else:
        raw = raw[:-5]
    with pytest.raises(ValueError):
        ghcn.read_station_day(raw, ghcn.StationDate(STATION, date(2024, 7, 9)))
