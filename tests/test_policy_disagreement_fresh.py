from app.dsl.ast import Expr

from bench.policy_disagreement.fresh_trial import (
    choose_offer,
    guard_decision,
    selected_cases,
    split_rows,
)
from bench.policy_disagreement.mutations import expr_data
from bench.policy_disagreement.witness import Domain, cedar_domain


def test_fresh_split_reserves_complete_groups_and_keeps_open_case_completions():
    domain = cedar_domain()
    guard, heldout = split_rows(domain.rows, "loan-desk")
    cases = selected_cases("loan-desk", domain.rows, heldout)
    assert len(guard) == 16
    assert len(heldout) == 48
    assert set(guard).isdisjoint(heldout)
    assert len(cases) == 6
    assert [len(row["completion_indices"]) for row in cases.values()] == [1, 1, 1, 1, 2, 2]
    assert all(set(row["completion_indices"]).issubset(heldout) for row in cases.values())


def test_guard_preserves_each_known_correct_decision_and_requires_a_correction():
    domain = Domain({"member": bool}, [(False,), (True,)])
    member = expr_data(Expr.ref("member"))
    affirmative = expr_data(Expr.boolean(True))
    negative = expr_data(Expr.boolean(False))

    adopted = guard_decision(member, affirmative, {"0": True, "1": True}, domain)
    assert adopted["action"] == "adopted"
    assert adopted["guard_corrected"] == [0]
    blocked = guard_decision(member, negative, {"0": False, "1": True}, domain)
    assert blocked["action"] == "kept_for_guard_regression"
    assert blocked["formula"] == member
    assert guard_decision(member, member, {"0": True, "1": True}, domain)["action"] == (
        "kept_without_guard_improvement"
    )


def test_offer_selection_is_shared_and_hides_reserved_and_shown_inputs():
    domain = cedar_domain()
    guard, reserved = split_rows(domain.rows, "loan-desk")
    expression = expr_data(Expr.ref("member"))
    first = choose_offer("loan-desk", 1, expression, guard, (), domain)
    assert first == choose_offer("loan-desk", 1, expression, guard, (), domain)
    assert first["status"] == "eligible"
    assert first["witness_index"] in guard and first["random_index"] in guard
    assert first["witness_index"] not in reserved
    assert set(first["predictions"]) == {False, True}

    excluded = {first["witness_index"], first["random_index"]}
    second = choose_offer("loan-desk", 2, expression, guard, excluded, domain)
    assert second["status"] == "eligible"
    assert {second["witness_index"], second["random_index"]}.isdisjoint(excluded)
