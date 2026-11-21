from itertools import product

import pytest
import z3
from pydantic import ValidationError

from bench.answer_specific_record_rule import (
    RecordRule,
    RuleProof,
    find_unresolved,
    prove,
    verify_width,
)

VALUES = ("yes", "no")
ANY_REPLY = (*VALUES, "unknown")


def rule(*terms):
    return RecordRule.model_validate(
        {
            "any_of": [
                [{"field_index": index, "equals": answer} for index, answer in term]
                for term in terms
            ]
        }
    )


def worlds(replies):
    domains = [VALUES if value == "unknown" else (value,) for value in replies]
    return tuple(product(*domains))


def answer(specification, candidate):
    accepted = any(
        all(candidate[literal.field_index] == literal.equals for literal in term)
        for term in specification.any_of
    )
    return "yes" if accepted else "no"


def completions(specification, replies):
    return {answer(specification, candidate) for candidate in worlds(replies)}


@pytest.mark.parametrize("replies", tuple(product(ANY_REPLY, repeat=3)))
def test_proof_matches_all_completions_and_minimizes_support(replies):
    # The ordinary route needs an unbarred member. The exception route needs a waiver.
    specification = rule(((0, "yes"), (1, "no")), ((0, "no"), (2, "yes")))
    expected = completions(specification, replies)
    result = prove(specification, replies)
    if len(expected) == 2:
        assert result is None
        return
    assert result is not None
    assert {result.answer} == expected
    assert result.support == tuple(sorted(set(result.support)))
    assert all(replies[index] != "unknown" for index in result.support)
    only_support = tuple(
        value if index in result.support else "unknown" for index, value in enumerate(replies)
    )
    assert completions(specification, only_support) == expected
    for index in result.support:
        reduced = (*only_support[:index], "unknown", *only_support[index + 1 :])
        assert completions(specification, reduced) == set(VALUES)


def test_or_discards_decoy_and_preserves_both_facts_for_no():
    specification = rule(((0, "yes"),), ((1, "yes"),))
    assert prove(specification, ("yes", "yes")) == RuleProof("yes", (0,))
    assert prove(specification, ("yes", "unknown")) == RuleProof("yes", (0,))
    assert prove(specification, ("no", "no")) == RuleProof("no", (0, 1))


def test_shared_unknown_cannot_take_different_values_across_terms():
    specification = rule(((0, "yes"), (1, "yes")), ((0, "yes"), (1, "no")))
    assert prove(specification, ("yes", "unknown")) == RuleProof("yes", (0,))
    assert prove(specification, ("no", "unknown")) == RuleProof("no", (0,))
    assert prove(specification, ("unknown", "yes")) is None


@pytest.mark.parametrize("replies", tuple(product(ANY_REPLY, repeat=3)))
def test_unresolved_fields_and_witnesses_match_exhaustive_worlds(replies):
    specification = rule(((0, "yes"), (1, "no")), ((0, "no"), (2, "yes")))
    consistent = worlds(replies)
    result = find_unresolved(specification, replies)
    if len(completions(specification, replies)) == 1:
        assert result is None
        return
    assert result is not None
    for candidate, expected in [(result.yes_completion, "yes"), (result.no_completion, "no")]:
        assert candidate in consistent
        assert answer(specification, candidate) == expected
    pivotal = []
    for index, value in enumerate(replies):
        if value != "unknown":
            continue
        for candidate in consistent:
            flipped = "no" if candidate[index] == "yes" else "yes"
            other = (*candidate[:index], flipped, *candidate[index + 1 :])
            if answer(specification, candidate) != answer(specification, other):
                pivotal.append(index)
                break
    assert result.pivotal_fields == tuple(pivotal)


def test_repeated_unknown_can_be_inert_across_terms():
    specification = rule(((0, "yes"), (1, "yes")), ((0, "yes"), (1, "no")))
    result = find_unresolved(specification, ("unknown", "unknown"))
    assert result is not None and result.pivotal_fields == (0,)
    assert result.yes_completion[0] == "yes"
    assert result.no_completion[0] == "no"
    assert find_unresolved(specification, ("yes", "unknown")) is None


@pytest.mark.parametrize("reply", ANY_REPLY)
def test_tautology_needs_no_record_evidence(reply):
    specification = rule(((0, "yes"),), ((0, "no"),))
    assert prove(specification, (reply,)) == RuleProof("yes", ())
    assert find_unresolved(specification, (reply,)) is None


@pytest.mark.parametrize(
    ("terms", "field_count", "message"),
    [
        ((((0, "yes"),),), 0, "positive field count"),
        ((((0, "yes"),),), True, "positive field count"),
        ((((1, "yes"),),), 1, "out of range"),
        ((((0, "yes"),),), 2, "reference every required field"),
        ((((0, "yes"), (0, "yes")),), 1, "repeat or contradict"),
        ((((0, "yes"), (0, "no")),), 1, "repeat or contradict"),
        ((((0, "yes"), (1, "no")), ((1, "no"), (0, "yes"))), 2, "duplicate record rule term"),
    ],
)
def test_verify_width_rejects_incomplete_or_ambiguous_rule(terms, field_count, message):
    with pytest.raises(ValueError, match=message):
        verify_width(rule(*terms), field_count)


@pytest.mark.parametrize("value", [-1, True, "0", 0.0])
def test_rule_rejects_noninteger_or_negative_field_index(value):
    with pytest.raises(ValidationError, match="field_index"):
        rule(((value, "yes"),))


@pytest.mark.parametrize(
    "data",
    [
        {"any_of": []},
        {"any_of": [[]]},
        {"any_of": [[{"field_index": 0, "equals": True}]]},
        {"any_of": [[{"field_index": 0, "equals": "unknown"}]]},
        {"any_of": [[{"field_index": 0, "equals": "yes", "other": None}]]},
        {"any_of": [[{"field_index": 0, "equals": "yes"}]], "other": None},
    ],
)
def test_rule_rejects_bad_shape(data):
    with pytest.raises(ValidationError):
        RecordRule.model_validate(data)


def test_prove_rejects_nonliteral_reply():
    with pytest.raises(ValueError, match="yes, no or unknown"):
        prove(rule(((0, "yes"),)), (True,))


@pytest.mark.parametrize("unknown_check", (1, 2, 3))
@pytest.mark.parametrize("analyse,replies", [(prove, ("yes",)), (find_unresolved, ("unknown",))])
def test_rule_analysis_holds_on_solver_unknown(monkeypatch, unknown_check, analyse, replies):
    check = z3.Solver.check
    calls = 0

    def sometimes_unknown(solver, *assumptions):
        nonlocal calls
        calls += 1
        if calls == unknown_check:
            return z3.unknown
        return check(solver, *assumptions)

    monkeypatch.setattr(z3.Solver, "check", sometimes_unknown)
    assert analyse(rule(((0, "yes"),)), replies) is None
