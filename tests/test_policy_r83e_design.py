from bench.policy_disagreement import r83e_design as pilot


def vector(prefix):
    return prefix.ljust(64, "0")


def test_exact_splitting_weights_each_followup_conditionally():
    choices = [vector(value) for value in ("000", "010", "100", "110", "111")]
    truth = dict.fromkeys(range(3), True)
    assert pilot.exact_splitting(choices, choices[0], range(3), truth) == {
        choices[-1]: "2/3",
        choices[-2]: "1/3",
    }
    assert pilot.exact_splitting([choices[0]], choices[0], range(3), truth) == {choices[0]: "1"}


def test_flipped_answer_branches_and_abstention_retains_original_incumbent():
    left = {"profile_index": 1, "deny": {}, "allow": {}}
    right = {"profile_index": 2, "deny": {}, "allow": {}}
    tree = {"profile_index": 0, "deny": left, "allow": right}
    candidates = [vector(prefix) for prefix in ("000", "010", "100", "101")]
    incumbent = candidates[0]
    truth = dict.fromkeys(range(3), True)
    flipped = pilot.replay(tree, candidates, incumbent, pilot.trusted_reply(truth, "flip", 0))
    assert [row["row"] for row in flipped["observations"]] == [0, 1]
    assert flipped["vector"] == candidates[1]
    abstained = pilot.replay(tree, candidates, incumbent, pilot.trusted_reply(truth, "abstain", 1))
    assert [row["row"] for row in abstained["observations"]] == [0, 2]
    assert abstained["status"] == "abstain"
    assert abstained["vector"] == incumbent


def test_uniform_contradiction_keeps_incumbent_even_after_a_successful_split():
    tree = pilot.uniform_tree([0, 1])
    candidates = [vector("00"), vector("10")]
    chosen = pilot.replay(tree, candidates, candidates[0], lambda *_: (True, "trusted"))
    assert chosen["status"] == "contradiction"
    assert chosen["vector"] == candidates[0]
