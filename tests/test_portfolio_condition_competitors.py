from bench.portfolio_condition_competitors import competing_units
from bench.portfolio_condition_coverage import audit_case


def test_competing_units_distinguish_strict_inversions_cutoff_ties_and_other_branch_gold():
    policy = {
        "u01": "<p>Show all of the following:</p>",
        "u02": "<li>A</li>",
        "u03": "<li>B</li>",
        "u04": "<li>C</li>",
        "u05": "<p>Contact the office.</p>",
        "u06": "<p>Elsewhere.</p>",
    }
    case = {"id": "example", "policy": policy, "fixed_answers": {"a": "yes", "b": "no"},
            "conditions": {"a": [policy["u02"], policy["u04"]], "b": [policy["u03"]]}}
    ranking = [("a", policy[uid], score) for uid, score in
               zip(policy, (4, 2, 3, 3, 2, 1), strict=True)]
    ranking.append(("b", policy["u03"], 1))
    rows, pool, top = competing_units(case, ranking, audit_case(case, ranking, 3))
    by_unit = {row["source_unit_ids"][0]: row for row in rows}
    assert set(by_unit) == {"u01", "u03", "u05"}
    assert by_unit["u01"]["strictly_outranked_published"] == 2
    assert by_unit["u03"]["strictly_outranked_published"] == 1
    assert by_unit["u03"]["tied_published"] == 1
    assert by_unit["u03"]["outranked_omissions"] == 1
    assert by_unit["u03"]["can_enter_gold_count_cutoff"]
    assert "published_in_other_branch" in by_unit["u03"]["features"]
    assert "same_explicit_list" in by_unit["u01"]["features"]
    assert not by_unit["u05"]["can_enter_gold_count_cutoff"]
    assert (pool["total"], top["total"]) == (4, 2)
