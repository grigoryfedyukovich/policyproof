import pytest

from bench.portfolio_economy import recovery_queue, replay, resolve


def test_queue_prioritizes_failures_and_applies_a_deterministic_cap():
    outcomes = {"z": "failure", "a": "abstain", "b": "no", "k": "failure"}
    assert recovery_queue(outcomes) == ("k", "z")
    assert recovery_queue(outcomes, include_abstentions=True, limit=3) == ("k", "z", "a")
    assert recovery_queue(outcomes, limit=0) == ()
    with pytest.raises(ValueError):
        recovery_queue({"a": "pending"})
    with pytest.raises(ValueError):
        recovery_queue(outcomes, limit=-1)


def test_recovery_preserves_binary_primary_and_distinguishes_unresolved_states():
    assert resolve("yes", "no") == "yes"
    assert resolve("failure", "no") == "no"
    assert resolve("failure", "abstain") == "failure"
    assert resolve("abstain", "failure") == "abstain"


def test_replay_accounts_for_only_the_eligible_exact_calls():
    def row(case, compact, exact, label):
        return {"index_id": case, "split": "dev", "R2": compact, "N": exact, "published": label}

    def stage():
        return {
            "attempted": 3,
            "observed_usage_rows": {"input_tokens": 2},
            "observed_usage": {"input_tokens": 40, "cached_input_tokens": 30, "output_tokens": 4},
        }

    stopped = {
        "total_enrolled": 3,
        "by_case": {
            "a": row("a", "failure", "yes", "yes"),
            "b": row("b", "abstain", "no", "no"),
            "c": row("c", "yes", "no", "no"),
        },
        "stages": {"01-anchor": stage(), "04-matched-repeat": stage()},
    }
    costs = {"input_tokens": 20, "cached_input_tokens": 10, "output_tokens": 5}
    anchor = {
        case: {"result": {"answer": row["N"]}, "cost": costs}
        for case, row in stopped["by_case"].items()
    }
    result = replay(stopped, anchor, {"a": {"original_source_reference": "yes"}})
    profiles = result["profiles"]
    default = profiles[result["default_profile"]]
    assert default["recovery_case_ids"] == ("a",)
    assert default["changes"] == {"a": "yes"}
    assert default["historical_source_settled"]["correct"] == 1
    assert default["cost"]["sum_recorded_input_and_output"] == 69
    assert profiles["compact_coverage"]["published"]["correct"] == 2
    assert profiles["anchor_coverage"]["cost"]["sum_recorded_input_and_output"] is None
    stopped["by_case"]["a"]["published"] = "no"
    replayed = replay(stopped, anchor, {})["profiles"]["compact_failure_recovery"]
    assert replayed["recovery_case_ids"] == ("a",)
    assert replayed["changes"] == {"a": "yes"}
    assert replayed["published"]["wrong"] == 2
