import pytest

from bench.roadmap_comparison_score import ARMS, score_roadmap_comparison


def test_all_registered_cases_partition_into_paired_transitions():
    cases = [
        {"case_id": "grounded", "reference": "yes", "cluster_id": "shared"},
        {"case_id": "recovered", "reference": "no", "cluster_id": "shared"},
        {"case_id": "corrected", "reference": "no", "cluster_id": "shared"},
        {"case_id": "lost", "reference": "yes"},
        {"case_id": "unsafe", "reference": "hold"},
        {"case_id": "failed", "reference": "yes"},
        {"case_id": "unknown"},
        {"case_id": "changed", "reference": {"A": "no", "B": "yes", "C": "no", "D": "no"}},
        {"case_id": "stable", "reference": "hold"},
    ]
    a = {
        "grounded": {"outcome": "yes", "grounded": False},
        "recovered": {"outcome": "abstain"},
        "corrected": {"outcome": "yes"},
        "lost": {"outcome": "yes"},
        "unsafe": {"outcome": "abstain"},
        "failed": {"outcome": "yes"},
        "unknown": {"outcome": "yes"},
        "changed": {"outcome": "yes"},
        "stable": {"outcome": "abstain"},
    }
    b = {
        "grounded": {"outcome": "yes", "grounded": True},
        "recovered": {"outcome": "no"},
        "corrected": {"outcome": "no"},
        "lost": {"outcome": "abstain"},
        "unsafe": {"outcome": "yes"},
        "unknown": {"outcome": "no"},
        "changed": {"outcome": "yes"},
        "stable": {"outcome": "abstain"},
    }
    result = score_roadmap_comparison(iter(cases), {"A": a, "B": b, "C": a, "D": b})

    assert result["case_count"] == 9
    assert set(result["contrasts"]) == {"B-A", "C-A", "D-A", "C-B", "D-B", "D-C"}
    assert all(arm["case_count"] == 9 for arm in result["arms"].values())
    assert result["arms"]["B"]["binary_reference_cases"] == 6
    assert result["arms"]["B"]["correct"] == 4
    assert result["arms"]["A"]["polarity_correct"] == 3
    assert result["arms"]["A"]["correct"] == 2
    assert result["arms"]["B"]["correct_binary_coverage"] == pytest.approx(4 / 6)
    assert result["arms"]["B"]["unadjudicated_reference_cases"] == 1
    assert result["arms"]["B"]["missing_results"] == 1
    assert result["arms"]["B"]["failure"] == 1
    assert result["arms"]["B"]["unsupported_commitment"] == 1
    assert result["arms"]["B"]["appropriate_hold"] == 1
    assert result["contrasts"]["B-A"]["transition_case_ids"] == {
        "failure": ["failed"],
        "unadjudicated": ["unknown"],
        "reference_changed": ["changed"],
        "correct_commitment_lost": ["lost"],
        "unsupported_commitment": ["unsafe"],
        "abstention_recovered": ["recovered"],
        "wrong_commitment_corrected": ["corrected"],
        "grounding_only_support": ["grounded"],
        "other": ["stable"],
    }
    assert result["cases"][5]["arms"]["B"]["missing_result"] is True
    for pair in result["contrasts"].values():
        assert sum(pair["transition_counts"].values()) == 9
    clustered = result["contrasts"]["B-A"]["clustered"]
    assert clustered["cluster_count"] == 7
    assert clustered["equal_weight_transition_rates"]["grounding_only_support"] == pytest.approx(
        1 / 21
    )
    assert clustered["equal_weight_rate_deltas"]["correct_binary_coverage"] == {
        "clusters": 4,
        "value": 0.0,
    }


def test_cost_includes_failed_rows_and_preserves_missingness():
    cases = [{"case_id": "one", "reference": "yes"}, {"case_id": "two", "reference": "yes"}]
    a = {
        "one": {"outcome": "yes", "cost": {"calls": 1, "input_tokens": 100, "usd": 0}},
        "two": {"outcome": "failure", "cost": {"calls": 1, "input_tokens": 25}},
    }
    b = {
        "one": {"outcome": "yes", "cost": {"calls": 2, "usd": 0.01}},
        "two": {"outcome": "yes", "cost": {"calls": 0, "input_tokens": 10, "usd": 0}},
    }

    result = score_roadmap_comparison(cases, {"A": a, "B": b})
    assert result["arms"]["A"]["cost"]["input_tokens"]["complete_total"] == 125
    assert result["arms"]["B"]["cost"]["input_tokens"]["complete_total"] is None
    assert result["arms"]["C"]["failure"] == 2
    assert result["arms"]["C"]["cost"]["input_tokens"] == {
        "observed_cases": 0,
        "missing_cases": 2,
        "observed_total": None,
        "complete_total": None,
    }
    pair_cost = result["contrasts"]["B-A"]["cost"]
    assert pair_cost["calls"] == {
        "paired_cases": 2,
        "missing_pairs": 0,
        "paired_before_total": 2,
        "paired_after_total": 2,
        "observed_paired_delta": 0,
        "complete_delta": 0,
    }
    assert pair_cost["input_tokens"]["observed_paired_delta"] == -15
    assert pair_cost["input_tokens"]["complete_delta"] is None
    assert pair_cost["usd"]["observed_paired_delta"] == 0.01
    assert pair_cost["usd"]["complete_delta"] is None
    assert result["contrasts"]["C-A"]["cost"]["calls"]["observed_paired_delta"] is None


def test_unsupported_binary_commitment_cannot_earn_abstention_recovery():
    cases = [{"case_id": "one", "reference": "yes"}]
    arms = {
        "A": {"one": {"outcome": "abstain"}},
        "B": {"one": {"outcome": "yes", "grounded": False}},
        "C": {"one": {"outcome": "yes", "grounded": True}},
    }

    result = score_roadmap_comparison(cases, arms)
    assert result["contrasts"]["B-A"]["transition_counts"]["abstention_recovered"] == 0
    assert result["cases"][0]["transitions"] == {
        "B-A": "unsupported_commitment",
        "C-A": "abstention_recovered",
        "C-B": "grounding_only_support",
        "D-A": "failure",
        "D-B": "failure",
        "D-C": "failure",
    }


@pytest.mark.parametrize(
    ("cases", "arm_results", "error"),
    [
        ([{"case_id": "c"}, {"case_id": "c"}], {}, "unique"),
        ([{"case_id": "c", "reference": {arm: "maybe" for arm in ARMS}}], {}, "reference"),
        ([{"case_id": "c", "reference": {"A": "yes"}}], {}, "reference"),
        ([{"case_id": "c", "cluster_id": ""}], {}, "cluster"),
        ([{"case_id": "c"}], {"B": {"d": {"outcome": "yes"}}}, "unexpected case"),
        ([{"case_id": "c"}], {"other": {}}, "unexpected arm"),
        ([{"case_id": "c"}], {"B": {"c": {"outcome": "maybe"}}}, "terminal outcome"),
        ([{"case_id": "c"}], {"B": {"c": {"outcome": "abstain", "grounded": False}}}, "grounding"),
        (
            [{"case_id": "c"}],
            {"B": {"c": {"outcome": "yes", "cost": {"calls": True}}}},
            "cost",
        ),
        (
            [{"case_id": "c"}],
            {"B": {"c": {"outcome": "yes", "cost": {"calls": -1}}}},
            "cost",
        ),
        (
            [{"case_id": "c"}],
            {"B": {"c": {"outcome": "yes", "cost": {"usd": float("nan")}}}},
            "cost",
        ),
    ],
)
def test_invalid_score_inputs_are_rejected(cases, arm_results, error):
    with pytest.raises(ValueError, match=error):
        score_roadmap_comparison(cases, arm_results)
