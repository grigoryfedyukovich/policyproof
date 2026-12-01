"""A change witness and an obtainable deciding observation are different."""

import pytest

from bench.answer_specific_materiality_witness_v1 import Graph
from bench.portfolio_target_evidence import select_observation, target_outcomes


def graph(operator, inputs=("a", "b"), additional=(), constraints=()):
    return Graph.model_validate(
        {
            "primitive_fact_ids": ["a", "b"],
            "rules": [
                {"rule_id": "r001", "operator": operator, "inputs": inputs, "policy_evidence_ids": ["p"]},
                *additional,
            ],
            "target_rule_id": "r001",
            "constraint_rule_ids": constraints,
            "scope": "exact_frozen_target",
            "scope_reason": "Test target",
            "policy_evidence_ids": ["p"],
            "context_evidence_ids": ["q"],
        }
    )


def test_conjunction_query_has_only_one_settling_branch():
    decision = select_observation(graph("all_of"), {}, ["b"])
    assert decision["selected"] == "b"
    assert decision["queries"]["b"] == {
        "if_false": [False], "if_true": [False, True], "settling_branches": 1
    }
    assert target_outcomes(graph("all_of"), {"a": True}) == {False, True}


def test_disjunction_preserves_alternative():
    decision = select_observation(graph("any_of"), {}, ["a"])
    assert decision["queries"]["a"]["if_false"] == [False, True]
    assert select_observation(graph("any_of"), {"b": True}, ["a"])["selected"] is None


def test_known_prerequisite_makes_both_branches_decisive():
    decision = select_observation(graph("all_of"), {"b": True}, ["a", "b"])
    assert decision["queries"]["a"]["settling_branches"] == 2
    assert "b" not in decision["queries"]


def test_impossible_branch_and_unavailable_query_do_not_drive_selection():
    g = graph("all_of", additional=[
        {"rule_id": "r002", "operator": "all_of", "inputs": ["b"], "policy_evidence_ids": ["p"]}
    ], constraints=["r002"])
    assert select_observation(g, {}, ["b"])["selected"] is None
    assert select_observation(g, {}, [])["selected"] is None


def test_foreign_and_nonboolean_observations_rejected():
    g = graph("all_of")
    with pytest.raises(ValueError):
        target_outcomes(g, {"a": "false"})
    with pytest.raises(ValueError):
        select_observation(g, {}, ["r001"])
