from bench.policy_disagreement.r8_synthesis import (
    consensus,
    enumerate_family,
    family_results,
    ranked_combinations,
)
from bench.policy_disagreement.witness import cedar_domain

SOURCE = "Members may read. Deny by default."
KEY = "source:p0001.s01"


def choice(action, reason):
    return {
        "rules": [{"effect": "permit", "when": {"action": action, "groups": [{"member": True}]}}],
        "reason": reason,
    }


def test_ranked_budget_explores_multiple_axes_and_keeps_preferred_combination():
    assert list(ranked_combinations([2, 2, 2], 5)) == [
        (0, 0, 0),
        (0, 0, 1),
        (0, 1, 0),
        (1, 0, 0),
        (0, 1, 1),
    ]
    assert list(ranked_combinations([1, 1], 10)) == [(0, 0)]


def test_search_merges_semantics_and_keeps_oracle_separate_from_frozen_selection():
    domain = cedar_domain()
    rows = {
        KEY: {
            "status": "interpreted",
            "readings": [
                choice("edit", "First author preference."),
                choice("edit", "Duplicate behavior."),
                choice("read", "Alternate reading."),
            ],
        }
    }
    result = enumerate_family(SOURCE, rows, domain)
    chosen, alternate = result["candidates"]
    assert result["selected"] == chosen["vector"]
    assert result["possible_combinations"] == 3
    assert chosen["interpretation_combinations"] == [[0], [1]]
    assert alternate["interpretation_combinations"] == [[2]]
    assert result["solver_equivalence_sample"]["status"] == "equivalent"
    vector = alternate["vector"]
    reserved = {index: bit == "1" for index, bit in enumerate(vector)}
    report = family_results(result, None, vector, reserved, vector, {}, {}, domain)
    assert report["oracle_vector"] == vector
    assert report["fixed"]["oracle_fixed"]["exact"]
    assert not report["fixed"]["selected"]["exact"]
    assert report["fixed"]["consensus"]["unanswered"] == 32
    assert result["selected"] != report["oracle_vector"]


def test_unsupported_normative_clause_yields_no_complete_policy():
    result = enumerate_family(
        SOURCE, {KEY: {"status": "unsupported", "reason": "Fixture."}}, cedar_domain()
    )
    assert result["possible_combinations"] == 0
    assert result["missing"] == {KEY: "unsupported"}
    assert result["selected"] is None
    assert not result["candidates"]
    assert consensus([], 2) == (None, None)
