import json
from pathlib import Path

import pytest

from bench.portfolio_replay import PortfolioDecision, reduce_portfolio, replay_historical

ORDER = ("base", "second", "third")
FROZEN = Path(__file__).resolve().parents[1] / "evidence/research-full-corpus-2026-11-25"


def test_order_governs_conflicting_votes_independent_of_input_order():
    answers = {"base": "abstain", "second": "no", "third": "yes"}
    assert reduce_portfolio(dict(reversed(list(answers.items()))), ORDER) == PortfolioDecision(
        "no", "second", True, (), "selected"
    )
    assert reduce_portfolio(answers, ("base", "third", "second")).answer == "yes"


def test_base_failure_is_distinct_from_explicit_abstention():
    answers = {"base": "failure", "second": "failure", "third": "yes"}
    assert reduce_portfolio(answers, ORDER).selected_lane == "third"
    assert reduce_portfolio(answers, ORDER, preserve_failures=True) == PortfolioDecision(
        "failure", "base", False, (), "base_failure"
    )
    answers["base"] = "abstain"
    assert reduce_portfolio(answers, ORDER, preserve_failures=True).selected_lane == "third"
    answers["third"] = "failure"
    assert reduce_portfolio(answers, ORDER) == PortfolioDecision(
        "abstain", None, False, (), "no_binary"
    )


def test_admissions_can_preserve_or_verify_a_base_answer():
    answers = {"base": "yes", "second": "no", "third": "yes"}
    admissions = {"base": False, "second": True}
    assert reduce_portfolio(answers, ORDER, admissions=admissions) == PortfolioDecision(
        "yes", "base", True, ("third",), "selected"
    )
    assert reduce_portfolio(
        answers, ORDER, admissions=admissions, verify_base=True
    ) == PortfolioDecision("no", "second", True, ("base", "third"), "selected")
    assert reduce_portfolio(answers, ORDER, admissions={}, verify_base=True) == PortfolioDecision(
        "abstain", None, True, ORDER, "admission_blocked"
    )


def test_quorum_counts_only_agreeing_admitted_votes():
    answers = {"base": "yes", "second": "no", "third": "no"}
    assert reduce_portfolio(answers, ORDER, quorum=2).selected_lane == "second"
    assert reduce_portfolio(
        answers, ORDER, quorum=2, admissions={"third": True}
    ) == PortfolioDecision("abstain", None, True, ("second",), "quorum_not_met")
    assert (
        reduce_portfolio(
            {"base": "no", "second": "abstain", "third": "failure"}, ORDER, quorum=2
        ).answer
        == "abstain"
    )


@pytest.mark.parametrize(
    ("order", "options", "error"),
    [
        ((), {}, "distinct lanes"),
        (("base", "base"), {}, "distinct lanes"),
        (("base", "missing"), {}, "invalid terminal answer"),
        (ORDER, {"quorum": True}, "positive integer"),
        (ORDER, {"quorum": 4}, "positive integer"),
        (ORDER, {"verify_base": True}, "boolean admission"),
        (ORDER, {"admissions": {"second": 1}}, "boolean admission"),
    ],
)
def test_invalid_selector_configuration_is_rejected(order, options, error):
    with pytest.raises(ValueError, match=error):
        reduce_portfolio({"base": "yes", "second": "no", "third": "abstain"}, order, **options)


@pytest.fixture
def historical():
    source_path = FROZEN / "historical-comparison.json"
    if not source_path.exists():
        pytest.skip("retained historical evaluation artifacts are unavailable")
    return json.loads(source_path.read_bytes())


def test_historical_replay_matches_frozen_aggregates_and_bundle(historical):
    evaluation = json.loads((FROZEN / "evaluation.json").read_bytes())
    labels = json.loads((FROZEN / "evaluator-labels.json").read_bytes())
    replay = replay_historical(historical, evaluation=evaluation, evaluator_labels=labels)
    parity = replay["parity"]
    assert parity["full_corpus_score_bundle"]["matched_cases"] == 106
    assert all(parity["historical_published_confusions"].values())
    assert all(parity["experiment_brief_aggregates"].values())
    configs = replay["configurations"]
    assert configs["nov17>C"]["metrics"] == {
        "TP": 47,
        "TN": 30,
        "FP": 5,
        "FN": 5,
        "correct": 77,
        "wrong": 10,
        "abstain": 19,
        "failure": 0,
    }
    assert configs["nov17>C>A>B"]["metrics"]["correct"] == 78
    assert configs["A>nov17>B>C"]["metrics"]["correct"] == 79
    assert configs["A>nov17>B>C"]["conflict_case_ids"] == ["dev-49"]
    assert replay["unique_correct_case_ids"]["D"] == []
    source = replay["original_source_settled_cases"]
    assert source["case_count"] == 40
    assert source["metrics"]["nov17"]["correct"] == 39
    assert source["metrics"]["C"]["correct"] == 36
    for option in replay["order_checks"]["A+B+C+D"].values():
        assert option["case_ids_changed_from_reference_order"] == []


def test_historical_label_changes_only_affect_scoring(historical):
    original = replay_historical(historical)
    for row in historical["by_development_id"].values():
        row["gold"] = "no" if row["gold"] == "yes" else "yes"
    flipped = replay_historical(historical)
    for name, before in original["configurations"].items():
        after = flipped["configurations"][name]
        assert after["metrics"]["correct"] == before["metrics"]["wrong"]
        for case_id, row in before["by_case"].items():
            assert after["by_case"][case_id] | {"published_result": row["published_result"]} == row
