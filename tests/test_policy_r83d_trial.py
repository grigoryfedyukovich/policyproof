from bench.policy_disagreement import r83d_trial as trial
from bench.policy_disagreement.study import file_hash, read, write


def test_trusted_selector_preserves_the_incumbent_on_ties_and_contradictions():
    incumbent = "0" * 64
    challenger = "1" + "0" * 63
    vectors = [challenger, incumbent]
    trusted = {0: True, 1: True}
    assert trial.choose(vectors, incumbent, trusted, [])["vector"] == incumbent
    assert trial.choose(vectors, incumbent, trusted, [0])["vector"] == challenger
    inconsistent = trial.choose(vectors, incumbent, trusted, [1])
    assert inconsistent["vector"] == incumbent
    assert inconsistent["contradiction"]
    assert inconsistent["surviving_behaviors"] == 0
    assert trial.exact_uniform(vectors, incumbent, trusted, 1) == {
        "count": 2,
        "vectors": {incumbent: 1, challenger: 1},
        "contradictions": 1,
    }


def test_plan_completes_without_incumbents_or_development_labels(tmp_path):
    vectors = [{"vector": "0" * 64}, {"vector": "1" + "0" * 63}]
    write(tmp_path / "inventory.json", {"family": {"candidates": vectors}})
    write(tmp_path / "development-indices.json", {"family": list(range(16))})
    write(
        tmp_path / "freeze.json",
        {
            "protocol": trial.PROTOCOL,
            "code": trial.codes(),
            "budget": trial.BUDGET,
            "files": {name: file_hash(tmp_path / name) for name in trial.EXPORTS[:2]}
            | {"incumbents.json": "unused"},
            "guard_paths": {"cohort": str(tmp_path / "not-provided.json")},
        },
    )
    trial.plan(tmp_path)
    plan = read(tmp_path / "questions.json")["families"]["family"]
    assert plan["behavior_trees_by_budget"][1]["profile_index"] == 0
    assert trial.observations(plan["behavior_trees_by_budget"][1], {0: True}) == [0]
