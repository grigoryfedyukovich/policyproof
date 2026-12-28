from app.dsl.ast import Expr

from bench.policy_authoring_feedback.logic import formula
from bench.policy_disagreement.evaluate import missing_fact_controls, score_edit
from bench.policy_disagreement.witness import Domain, Theory, cedar_domain, sara_domain


def test_smt_witness_is_admissible_and_replayed_at_the_strict_threshold():
    domain = sara_domain()
    base = formula("(joint_return or surviving_spouse) and agi_usd > 300000", domain.fields)
    other = formula("(joint_return or surviving_spouse) and agi_usd >= 300000", domain.fields)

    result = domain.compare(base, other)
    assert result["status"] == "distinguished"
    assert result["facts"] in domain.rows
    assert result["facts"]["agi_usd"] == 300000
    assert result["predictions"] == [False, True]
    assert domain.compare(base, base) == {"status": "equivalent"}


def test_partial_theories_distinguish_open_from_inconsistent_and_use_shared_inputs():
    domain = Domain(
        {"member": bool, "edit": bool}, [(True, True), (False, False), (True, False), (False, True)]
    )
    original = Theory(formula("member and not edit", domain.fields))
    alternative = Theory(Expr.ref("member"))
    impossible = Theory(Expr.ref("member"), (Expr.boolean(False),))

    result = domain.compare_partial(original, alternative, {"member": True})
    assert result["status"] == "distinguished"
    assert result["original"].status == "open"
    assert result["original"].values == (False, True)
    assert result["alternative"].values == (True,)
    inconsistent = domain.compare_partial(original, impossible, {"member": True})
    assert inconsistent["status"] == "inconsistent"
    assert inconsistent["alternative"].values == ()
    assert Domain({"edit": bool}, []).compare(Expr.ref("edit"), Expr.boolean(False)) == {
        "status": "inconsistent"
    }


def test_witness_ties_choose_canonical_values_independent_of_domain_row_order():
    domain = Domain(
        {"member": bool, "edit": bool}, [(True, True), (False, True), (True, False), (False, False)]
    )
    result = domain.compare(Expr.ref("member"), Expr.boolean(True))
    assert result["facts"] == {"member": False, "edit": False}
    assert result["predictions"] == [False, True]


def test_omitting_action_can_leave_decision_invariant_or_open():
    outcomes = missing_fact_controls()
    assert outcomes["c05"]["status"] == "decided"
    assert outcomes["c05"]["values"] == (False,)
    assert outcomes["contrasting_member"]["status"] == "open"


def test_score_excludes_both_viewed_scenarios():
    record = {
        "alternative_predictions": "1011",
        "witness_index": 0,
        "random_index": 3,
        "reserved_indices": [1, 2],
    }
    scored = score_edit(record, [False, True, False, True], [True, False, False, True])
    assert scored["witness_exposes_original_error"]
    assert scored["corrections_if_alternative_used"] == [1]
    assert scored["regressions_if_alternative_used"] == [2]
    assert scored["net_errors_removed_if_alternative_used"] == 0


def test_solver_unknown_is_never_counted_as_equivalence(monkeypatch):
    domain = cedar_domain()
    monkeypatch.setattr(domain, "_probe", lambda _: ("unknown", "bounded timeout"))
    expression = Expr.ref("member")
    assert domain.compare(expression, Expr.boolean(True)) == {
        "status": "unknown",
        "reason": "bounded timeout",
    }
