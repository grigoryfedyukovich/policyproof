import pytest
from app.dsl.ast import Expr, ExprOp

from bench.policy_disagreement import r89_decision_regions as regions
from bench.policy_disagreement.mutations import expr_data
from bench.policy_disagreement.r8_clauses import join
from bench.policy_disagreement.witness import cedar_domain


def decision_classes(*expressions):
    domain = cedar_domain()
    return {
        regions.decision_vector(domain, expression): {
            "formula": expr_data(expression),
            "provenance": [{"input": f"fixture-{index}"}],
        }
        for index, expression in enumerate(expressions)
    }


def test_ambiguity_keeps_two_witness_readings_and_withholds_a_partial_request():
    candidate = Expr.ref("member")
    restrictive = join(ExprOp.AND, (candidate, Expr.ref("owner")))
    result = regions.compare(
        candidate, decision_classes(candidate, restrictive), original_status="accepted"
    )
    assert "formula" not in result
    assert sum(row["status"] == "ambiguous_policy" for row in result["profiles"]) == 16
    domain = cedar_domain()
    for index, row in enumerate(result["profiles"]):
        if row["status"] == "ambiguous_policy":
            assert row["witness"]["facts"] == domain.rows[index]
            assert row["witness"]["allow_class"][index] == "1"
            assert row["witness"]["deny_class"][index] == "0"
    assert regions.request(result, {"member": True})["verdict"] is None
    assert regions.request(result, {"member": False})["verdict"] == "no"
    assert regions.request(result, {"member": True, "owner": True})["verdict"] == "yes"


def test_open_is_reserved_for_different_supported_fact_completions():
    candidate = Expr.ref("member")
    result = regions.compare(candidate, decision_classes(candidate), original_status="accepted")
    assert result["whole_policy_status"] == "accepted"
    assert regions.request(result, {"owner": True})["verdict"] == "open"
    with pytest.raises(ValueError, match="exact types"):
        regions.request(result, {"owner": 1})


def test_unanimous_candidate_conflict_and_unavailable_evidence_require_review():
    candidate = Expr.ref("member")
    source = decision_classes(Expr.boolean(False))
    result = regions.compare(candidate, source)
    assert regions.request(result, {"member": True})["reasons"] == ["candidate_conflict"]
    assert regions.request(result, {"member": False})["verdict"] == "no"
    incomplete = regions.compare(
        candidate, source, incomplete=["truncated"], original_status="accepted"
    )
    assert incomplete["regions"] is None
    assert regions.request(incomplete, {"member": False})["reasons"] == ["incomplete_evidence"]


def test_all_local_support_cannot_lift_an_original_whole_policy_hold():
    candidate = Expr.ref("member")
    result = regions.compare(candidate, decision_classes(candidate), original_status="flagged")
    assert result["whole_policy_status"] == "review_required"
    assert "formula" not in result
