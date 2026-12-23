"""The final study gate uses coverage and paired judgments."""

import pytest

from bench.question_comparison_score import disagreement_ids, stopping_decision


def _cohort(primary_count=3):
    exposed = [
        {
            "stratum": "disagreement",
            "reference": "changed_meaning",
            "assessable": True,
            "structural_flag": False,
            "unaided_flag": False,
            "candidate_flag": i < primary_count,
            "primary_confirmed": i < primary_count,
        }
        for i in range(5)
    ]
    controls = [
        {
            "stratum": "control",
            "reference": "faithful",
            "assessable": True,
            "structural_flag": False,
            "unaided_flag": False,
            "candidate_flag": False,
            "primary_confirmed": False,
        }
        for _ in range(10)
    ]
    return exposed + controls


def test_stopping_decision_distinguishes_coverage_from_a_negative_evaluable_result():
    assert stopping_decision(_cohort(), True)["decision"] == "proceed"
    assert stopping_decision(_cohort(), False)["decision"] == "stop"
    assert stopping_decision(_cohort(primary_count=0), True)["decision"] == "stop"
    incomplete = _cohort()
    for row in incomplete[-3:]:
        row["assessable"] = False
    result = stopping_decision(incomplete, True)
    assert result["decision"] == "inconclusive"
    assert result["close_pilot"]
    assert result["faithful_assessable_controls"] == 7


def test_missing_baseline_cannot_be_credited_as_incremental_detection():
    rows = _cohort()
    for row in rows[:3]:
        row["structural_flag"] = None
    result = stopping_decision(rows, True)
    assert result["incremental_over_both"] == 0
    assert result["paired_exposed"] == 2
    assert result["decision"] == "stop"


def test_false_alarms_compare_on_the_same_faithful_controls():
    rows = _cohort()
    rows[-1]["candidate_flag"] = True
    rows[-1]["structural_flag"] = None
    result = stopping_decision(rows, True)
    assert result["candidate_false_alarms"] == 1
    assert result["paired_false_alarms"]["structural_flag"]["controls"] == 9
    assert result["paired_false_alarms"]["structural_flag"]["candidate_false_alarms"] == 0
    assert result["paired_false_alarms"]["unaided_flag"]["candidate_false_alarms"] == 1
    assert result["decision"] == "stop"


def test_adjudication_requires_matching_packet_cohorts_and_exact_direction_agreement():
    first = {
        "review_sha256": "review",
        "cases": {
            "id": {
                "outcome": "changed_meaning",
                "directions": ["submitted_yes_reading_no"],
                "scenario_relevance": "yes",
            }
        },
    }
    same = {"review_sha256": "review", "cases": dict(first["cases"])}
    different = {
        **same,
        "cases": {"id": {**first["cases"]["id"], "directions": ["submitted_no_reading_yes"]}},
    }
    assert disagreement_ids(first, same) == set()
    assert disagreement_ids(first, different) == {"id"}
    with pytest.raises(ValueError):
        disagreement_ids(first, {**same, "review_sha256": "different"})
