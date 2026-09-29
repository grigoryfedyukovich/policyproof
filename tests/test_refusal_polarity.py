"""Tests for the "may they refuse X?" vs "is X not required?" fix.

not(ref(must_X)) is a sound encoding of "is X not required?" (direct
negation of the asked proposition). It is NOT a sound encoding of "may
they refuse X?": "not obligated to X" and "permitted to refuse X" are
different propositions here -- no axiom connects them, and
must_X -> may_X is deliberately not assumed (see app.dsl.deontic).

Covers the compiler-level guard in _compile_conclusion_atoms and the
wording of both question-compiler prompts.

Run:  python tests/test_refusal_polarity.py      (or: pytest tests/...)
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "backend"))
sys.path.insert(0, str(_REPO / "bench"))
import arc_bench as ab  # noqa: E402

CANDS = ["may_claim", "must_claim", "must_not_claim", "may_refuse_claim"]


def _compile(sel, q):
    return ab._compile_conclusion_atoms(sel, outcome_candidates=CANDS, question_text=q)


# ---- _question_is_refusal ---------------------------------------------------
REFUSAL_QUESTIONS = [
    "May they refuse the claim?",
    "Can I decline the offer?",
    "Am I allowed to opt out of this?",
    "Could we turn down the assignment?",
    "Is he permitted to refuse the transfer?",
]
NON_REFUSAL_QUESTIONS = [
    "Is X required?",
    "Is the claim still mandatory?",
    "May I claim the benefit?",
    "Can I apply for the grant?",
    "Do they have to pay the fine?",
]


def test_question_is_refusal_positive():
    for q in REFUSAL_QUESTIONS:
        assert ab._question_is_refusal(q), q


def test_question_is_refusal_negative():
    for q in NON_REFUSAL_QUESTIONS:
        assert not ab._question_is_refusal(q), q


# ---- compiler-level enforcement --------------------------------------------
def test_must_negative_rejected_on_refusal_question():
    concl, matched, dropped = _compile(
        [{"symbol_id": "must_claim", "polarity": "negative"}],
        "May they refuse the claim?",
    )
    assert not matched
    assert any("must_claim" in d and "refusal" in d for d in dropped)


def test_must_negative_still_allowed_on_not_required_question():
    """The sound case must keep working: direct negation of the obligation."""
    concl, matched, dropped = _compile(
        [{"symbol_id": "must_claim", "polarity": "negative"}],
        "Is the claim still required?",
    )
    assert matched and concl == {"op": "not", "arg": {"op": "ref", "symbol_id": "must_claim"}}
    assert dropped == []


def test_may_refuse_sink_unaffected_by_refusal_question():
    concl, matched, dropped = _compile(["may_refuse_claim"], "May they refuse the claim?")
    assert matched and concl == {"op": "ref", "symbol_id": "may_refuse_claim"}


def test_must_not_negative_rejected_on_refusal_question_by_the_ban_rule():
    """A ban literal is not the proposition a refusal/permission question asks
    (may_refuse_X / may_X), so it is rejected -- by the ban rule, not by the
    must_* obligation rule (which must not mislabel it)."""
    concl, matched, dropped = _compile(
        [{"symbol_id": "must_not_claim", "polarity": "negative"}],
        "May they refuse to withdraw the claim?",
    )
    assert not matched
    assert any("must_not_claim" in d and "ban literal" in d for d in dropped)
    assert not any("obligated" in d for d in dropped)


def test_must_not_negative_allowed_when_question_is_not_permission_framed():
    concl, matched, dropped = _compile(
        [{"symbol_id": "must_not_claim", "polarity": "negative"}],
        "Is the claim banned?",
    )
    assert matched and dropped == []


def test_may_negative_still_rejected_regardless_of_wording():
    """Pre-existing guard (finding #1) must still fire; unaffected by this change."""
    concl, matched, dropped = _compile(
        [{"symbol_id": "may_claim", "polarity": "negative"}], "May they refuse the claim?"
    )
    assert not matched
    assert any("may_claim" in d and "may_* symbol" in d for d in dropped)


def test_must_positive_unaffected():
    concl, matched, dropped = _compile(["must_claim"], "May they refuse the claim?")
    assert matched and concl == {"op": "ref", "symbol_id": "must_claim"}


# ---- prompt wording ---------------------------------------------------------
def test_live_prompt_no_longer_offers_negation_for_refusal():
    # build_question_prompt() itself needs pydantic (via render_expr_nodes_card)
    # to fully execute; the prompt lines are literal source text, so check
    # those directly rather than requiring pydantic to run this test.
    text = inspect.getsource(ab.build_question_prompt)
    assert "select may_refuse_Z or {must_Z, polarity=negative}" not in text
    assert "NOT a sound encoding of it either" in text
    assert "may_refuse_Z" in text


def test_atom_prompt_states_the_refined_rule():
    text = ab.build_question_atom_prompt()
    assert "select may_refuse_Z or {must_Z, polarity=negative}" not in text
    assert "Never select" in text and "polarity=negative on a may_* symbol" in text
    assert "allowed ONLY when the question itself asks" in text
    assert "do not select {must_Z, polarity=negative} either" in text


def test_atom_prompt_still_allows_not_required_case():
    text = ab.build_question_atom_prompt()
    assert 'encode {must_X, polarity=negative} only if the rule names the' in text


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
