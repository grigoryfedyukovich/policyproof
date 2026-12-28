from itertools import product

from bench.policy_disagreement.semantic_recovery import recover
from bench.policy_disagreement.witness import Domain


def domain():
    return Domain(dict.fromkeys(("a", "b", "c"), bool), product((False, True), repeat=3))


def test_ambiguous_parses_keep_all_behaviors_and_replay_a_distinguishing_model():
    recovered = recover("(a or b and c", domain())
    assert recovered.status == "ambiguous"
    assert recovered.expression is None
    assert len(recovered.behavior) == 2
    assert recovered.consensus.count(None) == 2
    assert recovered.distinguishing[0]["status"] == "distinguished"
    assert sorted(recovered.distinguishing[0]["predictions"]) == [False, True]


def test_unique_reconstruction_preserves_every_admissible_insertion_offset():
    recovered = recover("(a and b", domain())
    assert recovered.status == "unique_behavior"
    assert recovered.expression is not None
    assert len(recovered.behavior[0].offsets) >= 2
    assert recovered.consensus.count(True) == 2


def test_conditional_replays_at_every_domain_input():
    recovered = recover("c and (if a then b else (not b))", domain())
    assert recovered.status == "unique_behavior"
    assert recovered.assumption == "explicit_boolean_conditional"
    assert recovered.consensus.count(True) == 2


def test_existing_valid_expression_is_not_changed_by_recovery():
    recovered = recover("a or b", domain())
    assert recovered.status == "unresolved"
    assert not recovered.behavior
