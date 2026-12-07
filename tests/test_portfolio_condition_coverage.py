import pytest

from bench.portfolio_condition_coverage import audit_case


def test_audit_accounts_for_source_gaps_candidate_gaps_rank_ties_and_thresholds():
    case = {
        "id": "example",
        "fixed_answers": {"a": "yes", "b": "no"},
        "policy": dict(zip(
            ("u1", "u2", "u3", "u4", "u5", "u6", "u7", "u8", "u9", "u10"),
            ("picked", "threshold", "filtered", "low", "tied", "extra1", "extra2", "extra3", "extra4", "tied"),
            strict=True,
        )),
        "conditions": {"a": ["picked", "threshold", "absent", "filtered", "low", "tied"], "b": []},
    }
    ranking = [("a", text, score) for text, score in {
        "picked": 9, "threshold": 8, "extra1": 7, "extra2": 6, "extra3": 5,
        "tied": 4, "extra4": 4, "low": 3,
    }.items()] + [("b", "filtered", 9)]
    audit = audit_case(case, ranking, threshold=9)
    rows = {row["condition"]: row for row in audit["conditions"]}
    assert {text: row["outcome"] for text, row in rows.items()} == {
        "absent": "absent_from_source", "filtered": "excluded_from_candidates",
        "low": "below_gold_count", "tied": "tied_at_gold_count", "picked": "selected",
        "threshold": "threshold_excluded_within_gold_count",
    }
    assert rows["tied"]["source_unit_ids"] == ["u5", "u10"]
    assert (rows["tied"]["rank_best"], rows["tied"]["rank_worst"]) == (6, 7)
    assert (rows["tied"]["higher_scoring_extras"], rows["tied"]["tied_extras"]) == (3, 1)
    assert audit["separability"] == "published_candidate_missing"


@pytest.mark.parametrize(("extra", "expected"), [
    (1, "common_threshold_possible"),
    (3, "only_branch_thresholds_possible"),
    (4, "within_branch_score_overlap"),
])
def test_threshold_separability_distinguishes_cross_branch_scale_from_order(extra, expected):
    case = {"id": "example", "fixed_answers": {"a": "yes", "b": "no"},
            "policy": {"u1": "first", "u2": "second", "u3": "extra"},
            "conditions": {"a": ["first"], "b": ["second"]}}
    ranked = [("a", "first", 2), ("b", "second", 4), ("b", "extra", extra)]
    assert audit_case(case, ranked, threshold=3)["separability"] == expected
