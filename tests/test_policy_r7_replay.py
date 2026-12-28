from app.dsl.ast import Expr

from bench.policy_disagreement.mutations import expr_data
from bench.policy_disagreement.r7_replay import gated_alternatives, parse_table, totals
from bench.policy_disagreement.witness import Domain


def test_partial_parse_consensus_keeps_disagreement_unanswered():
    table = parse_table({"behaviors": [{"truth": "0110"}, {"truth": "0010"}]})
    assert table == (False, None, True, False)
    assert totals(table, {0: False, 1: True, 2: False, 3: False}) == {
        "correct": 2,
        "wrong": 1,
        "unanswered": 1,
        "exact": False,
    }


def test_unknown_scope_keeps_the_exact_parent_even_if_the_old_guard_would_adopt():
    d = Domain({"member": bool}, [(False,), (True,)])
    current = expr_data(Expr.boolean(True))
    replacement = expr_data(Expr.ref("member"))
    decisions = gated_alternatives(
        {
            "admission": "accepted",
            "proposed": replacement,
            "automatic": {"scope": None, "check": {"status": "unknown_scope"}},
        },
        current,
        {"0": False, "1": True},
        d,
    )
    assert decisions["original_guard"]["formula"] == replacement
    assert decisions["scope_rejection"]["formula"] == current
    assert decisions["scope_limited"]["formula"] == current
