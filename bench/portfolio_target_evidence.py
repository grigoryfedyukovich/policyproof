"""Select an observable dependency of a partial model of the original target."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import z3

from bench.answer_specific_materiality_witness_v1 import Graph, _compile


def target_outcomes(graph: Graph, observations: Mapping[str, bool]) -> frozenset[bool]:
    """Return compatible target values for asserted observations, within the model."""
    if not observations.keys() <= set(graph.primitive_fact_ids):
        raise ValueError("observations must name primitive facts")
    if any(type(value) is not bool for value in observations.values()):
        raise ValueError("observations must be Boolean")
    solver, symbols = _compile(graph, "lookup_")
    solver.add(*(symbols[key] == value for key, value in observations.items()))
    target = symbols[graph.target_rule_id]
    outcomes = set()
    for value in (False, True):
        status = solver.check(target == value)
        if status == z3.unknown:
            raise ValueError("target outcome could not be checked")
        if status == z3.sat:
            outcomes.add(value)
    return frozenset(outcomes)


def select_observation(
    graph: Graph, observations: Mapping[str, bool], obtainable: Sequence[str]
) -> dict[str, Any]:
    """Rank one-step observations by how many feasible branches settle the target.

    Both outcomes must be feasible. A branch with no compatible world cannot
    constitute evidence of answerability. The return value specifies conditional
    consequences of the supplied encoding and makes no source or release claim.
    """
    facts = set(graph.primitive_fact_ids)
    if not set(obtainable) <= facts:
        raise ValueError("queries must name primitive facts")
    baseline = target_outcomes(graph, observations)
    ranked = {}
    if baseline == {False, True}:
        for fact in dict.fromkeys(obtainable):
            if fact in observations:
                continue
            branches = [
                target_outcomes(graph, dict(observations) | {fact: outcome})
                for outcome in (False, True)
            ]
            if all(branches):
                ranked[fact] = {
                    "if_false": sorted(branches[0]),
                    "if_true": sorted(branches[1]),
                    "settling_branches": sum(len(branch) == 1 for branch in branches),
                }

    candidates = [fact for fact, branches in ranked.items() if branches["settling_branches"]]
    selected = min(candidates, key=lambda key: (-ranked[key]["settling_branches"], key), default=None)
    return {"selected": selected, "before": sorted(baseline), "queries": ranked}
