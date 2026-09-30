"""Tests for the Phase-2 CAR-atom path (bench/arc_bench.py).

Covers the deterministic replacement for asking local models to author a
premise/conclusion Expr tree directly: instead of full Expr JSON (op names,
arg/left/right/antecedent/consequent nesting -- see _EXPR_OP_ALIASES /
_EXPR_FIELD_ALIASES / _normalize_expr_dict, which exist purely to repair
that), the model emits a flat list of (symbol_id, polarity) facts (premise)
or a flat selection from outcome_candidates (conclusion), and
_compile_premise_atoms / _compile_conclusion_atoms build the Expr
deterministically -- mirroring build_premise_prompt / build_question_prompt's
own STAGE 4 rules in pure Python, so no op-name or field-name mistake is
even possible on this path.

Only the pure, dict-in/dict-out compiler/matcher/coercion functions and the
prompt builders are covered here (following test_arc_bench_phase2.py's own
scoping rationale): _raw_translate_scenario_atoms / _raw_encode_question_atoms
themselves need a live app.* import chain (Expr, policy_vocabulary, PolicyModule
fixtures) this module's tests can't assume is available, and are exercised via
a real/replayed Ollama run instead.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _vocab(symbols: list[dict]) -> dict:
    return {"enums": [], "symbols": symbols, "aliases": [], "groups": []}


def _sym(symbol_id: str, name: str = "", aliases: list[str] | None = None) -> dict:
    return {
        "symbol_id": symbol_id,
        "name": name or symbol_id,
        "sort": {"kind": "Bool"},
        "description": "",
        "aliases": aliases or [],
    }


# ── _resolve_atom_symbol_id ─────────────────────────────────────────────────

def test_resolve_exact_symbol_id_match(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    assert arc._resolve_atom_symbol_id("is_an_employee", vocab=vocab) == "is_an_employee"


def test_resolve_case_insensitive_symbol_id(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    assert arc._resolve_atom_symbol_id("Is_An_Employee", vocab=vocab) == "is_an_employee"


def test_resolve_matches_declared_name(arc) -> None:
    vocab = _vocab([_sym("is_an_employee", name="Is an employee")])
    assert arc._resolve_atom_symbol_id("is an employee", vocab=vocab) == "is_an_employee"


def test_resolve_matches_declared_alias(arc) -> None:
    vocab = _vocab([_sym("is_an_employee", aliases=["works for the company"])])
    assert (
        arc._resolve_atom_symbol_id("works for the company", vocab=vocab)
        == "is_an_employee"
    )


def test_resolve_slug_matches_label_instead_of_id(arc) -> None:
    """Model wrote a free-text label instead of the exact symbol_id."""
    vocab = _vocab([_sym("has_are_over_18")])
    assert arc._resolve_atom_symbol_id("Has are over 18", vocab=vocab) == "has_are_over_18"


def test_resolve_returns_none_for_unknown_symbol(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    assert arc._resolve_atom_symbol_id("completely_unrelated_thing", vocab=vocab) is None


def test_resolve_returns_none_for_empty_candidate(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    assert arc._resolve_atom_symbol_id("", vocab=vocab) is None
    assert arc._resolve_atom_symbol_id("   ", vocab=vocab) is None


def test_resolve_never_matches_a_dead_module_local_ontology(arc) -> None:
    """Phase 2 matches only THIS module's own vocabulary -- never the
    cross-item learned vocab_ontology (that's a label-canonicalization aid
    for MINTING new symbols in Phase 1, not a lookup for an existing,
    closed module vocabulary; see the module comment in arc_bench.py)."""
    vocab = _vocab([_sym("is_an_employee")])
    # Even if some other item's ontology happens to know this label, it
    # must not leak in here -- only vocab (this item's own) is consulted.
    assert arc._resolve_atom_symbol_id("some ontology-only label", vocab=vocab) is None


# ── _compile_premise_atoms ──────────────────────────────────────────────────

def test_compile_premise_atoms_zero_facts_is_bool_true(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    expr, dropped = arc._compile_premise_atoms([], vocab=vocab)
    assert expr == {"op": "bool", "bool_value": True}
    assert dropped == []


def test_compile_premise_atoms_one_positive_fact_is_bare_ref(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    expr, dropped = arc._compile_premise_atoms(
        [{"symbol_id": "is_an_employee", "polarity": "positive"}], vocab=vocab,
    )
    assert expr == {"op": "ref", "symbol_id": "is_an_employee"}
    assert dropped == []


def test_compile_premise_atoms_one_negative_fact_is_wrapped_not(arc) -> None:
    vocab = _vocab([_sym("has_are_over_18")])
    expr, dropped = arc._compile_premise_atoms(
        [{"symbol_id": "has_are_over_18", "polarity": "negative"}], vocab=vocab,
    )
    assert expr == {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "has_are_over_18"},
    }
    assert dropped == []


def test_compile_premise_atoms_several_facts_is_and_of_literals(arc) -> None:
    vocab = _vocab([_sym("is_an_employee"), _sym("has_consent")])
    expr, dropped = arc._compile_premise_atoms(
        [
            {"symbol_id": "is_an_employee", "polarity": "positive"},
            {"symbol_id": "has_consent", "polarity": "negative"},
        ],
        vocab=vocab,
    )
    assert expr == {
        "op": "and",
        "args": [
            {"op": "ref", "symbol_id": "is_an_employee"},
            {"op": "not", "arg": {"op": "ref", "symbol_id": "has_consent"}},
        ],
    }
    assert dropped == []


def test_compile_premise_atoms_unmatched_symbol_is_dropped_not_hallucinated(arc) -> None:
    """Mirrors build_premise_prompt's own rule: 'if no vocabulary symbol
    fits, the clause is residual -- not a premise'."""
    vocab = _vocab([_sym("is_an_employee")])
    expr, dropped = arc._compile_premise_atoms(
        [{"symbol_id": "made_up_symbol", "polarity": "positive"}], vocab=vocab,
    )
    assert expr == {"op": "bool", "bool_value": True}
    assert dropped == ["made_up_symbol"]


def test_compile_premise_atoms_mixed_matched_and_unmatched(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    expr, dropped = arc._compile_premise_atoms(
        [
            {"symbol_id": "is_an_employee", "polarity": "positive"},
            {"symbol_id": "made_up_symbol", "polarity": "positive"},
        ],
        vocab=vocab,
    )
    assert expr == {"op": "ref", "symbol_id": "is_an_employee"}
    assert dropped == ["made_up_symbol"]


def test_compile_premise_atoms_deduplicates_repeated_symbol(arc) -> None:
    vocab = _vocab([_sym("is_an_employee")])
    expr, dropped = arc._compile_premise_atoms(
        [
            {"symbol_id": "is_an_employee", "polarity": "positive"},
            {"symbol_id": "is_an_employee", "polarity": "positive"},
        ],
        vocab=vocab,
    )
    assert expr == {"op": "ref", "symbol_id": "is_an_employee"}
    assert dropped == []


# ── _compile_conclusion_atoms ────────────────────────────────────────────────

def test_compile_conclusion_atoms_none_selected_is_abstain_sentinel(arc) -> None:
    expr, matched, dropped = arc._compile_conclusion_atoms(
        [], outcome_candidates=["may_change_surname"],
    )
    assert expr == {"op": "bool", "bool_value": False}
    assert matched is False
    assert dropped == []


def test_compile_conclusion_atoms_one_selected_is_bare_ref(arc) -> None:
    expr, matched, dropped = arc._compile_conclusion_atoms(
        ["may_change_surname"],
        outcome_candidates=["may_change_surname", "may_apply_to_court"],
    )
    assert expr == {"op": "ref", "symbol_id": "may_change_surname"}
    assert matched is True
    assert dropped == []


def test_compile_conclusion_atoms_several_selected_abstains_for_refinement(arc) -> None:
    expr, matched, dropped = arc._compile_conclusion_atoms(
        ["may_change_surname", "may_apply_to_court"],
        outcome_candidates=["may_change_surname", "may_apply_to_court"],
    )
    assert expr == {"op": "bool", "bool_value": False}
    assert matched is False
    assert len(dropped) == 1
    assert "multiple distinct outcome candidates" in dropped[0]


def test_compile_conclusion_atoms_never_invents_a_candidate(arc) -> None:
    """outcome_candidates is a closed list -- a selection outside it is
    dropped, never treated as a match (mirrors build_question_prompt's own
    'use exact symbol_id strings only -- never invent new ids')."""
    expr, matched, dropped = arc._compile_conclusion_atoms(
        ["not_a_real_candidate"], outcome_candidates=["may_change_surname"],
    )
    assert expr == {"op": "bool", "bool_value": False}
    assert matched is False
    assert dropped == ["not_a_real_candidate"]


def test_compile_conclusion_atoms_deduplicates_repeated_selection(arc) -> None:
    expr, matched, dropped = arc._compile_conclusion_atoms(
        ["may_change_surname", "may_change_surname"],
        outcome_candidates=["may_change_surname"],
    )
    assert expr == {"op": "ref", "symbol_id": "may_change_surname"}
    assert matched is True
    assert dropped == []


# ── _coerce_phase2_atom_envelope ─────────────────────────────────────────────

def test_coerce_atom_envelope_lifts_nested_result_premise(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "result": {"facts": [{"symbol_id": "x", "polarity": "positive"}]},
    }
    out = arc._coerce_phase2_atom_envelope(raw, kind="premise_atoms")
    assert "result" not in out
    assert out["facts"] == [{"symbol_id": "x", "polarity": "positive"}]
    assert out["translator_id"] == "t0"


def test_coerce_atom_envelope_lifts_nested_result_question(arc) -> None:
    raw = {
        "translator_id": "t0",
        "result": {"matched_outcome_candidates": ["may_change_surname"]},
    }
    out = arc._coerce_phase2_atom_envelope(raw, kind="question_atoms")
    assert "result" not in out
    assert out["matched_outcome_candidates"] == ["may_change_surname"]


def test_coerce_atom_envelope_strips_stray_top_level_keys(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "h",
        "facts": [],
        "declarations": {},
        "scenario": "echoed input",
    }
    out = arc._coerce_phase2_atom_envelope(raw, kind="premise_atoms")
    assert "declarations" not in out
    assert "scenario" not in out
    assert out["facts"] == []


def test_coerce_atom_envelope_fragment_key_renamed_to_text(arc) -> None:
    raw = {
        "unsupported_fragments": [{"fragment": "I want to move house", "reason": "intent"}],
    }
    out = arc._coerce_phase2_atom_envelope(raw, kind="premise_atoms")
    assert out["unsupported_fragments"] == [
        {"text": "I want to move house", "reason": "intent"},
    ]


def test_coerce_atom_envelope_passes_through_non_dict(arc) -> None:
    assert arc._coerce_phase2_atom_envelope(True, kind="premise_atoms") is True  # type: ignore[arg-type]


# ── prompt builders: sanity checks that no Expr vocabulary leaks in ─────────

def test_premise_atom_prompt_never_mentions_expr_op_vocabulary(arc) -> None:
    prompt = arc.build_premise_atom_prompt()
    for banned in ("antecedent", "consequent", "\"and\"", "\"implies\"", "\"not\""):
        assert banned not in prompt
    assert "facts" in prompt
    assert "unsupported_fragments" in prompt


def test_question_atom_prompt_never_mentions_expr_op_vocabulary(arc) -> None:
    prompt = arc.build_question_atom_prompt()
    for banned in ("antecedent", "consequent", "\"and\"", "\"implies\""):
        assert banned not in prompt
    assert "matched_outcome_candidates" in prompt


def test_atom_repair_prompt_covers_both_kinds(arc) -> None:
    premise_prompt = arc.build_phase2_atom_repair_prompt(kind="premise_atoms")
    question_prompt = arc.build_phase2_atom_repair_prompt(kind="question_atoms")
    assert "facts" in premise_prompt
    assert "matched_outcome_candidates" in question_prompt
    assert premise_prompt != question_prompt


def test_multi_sink_top_level_or_is_structural_issue(arc) -> None:
    issue = arc._multi_sink_question_conclusion_issue(
        {
            "op": "or",
            "args": [
                {"op": "ref", "symbol_id": "may_change_surname"},
                {"op": "ref", "symbol_id": "may_apply_to_court"},
            ],
        },
        ["may_change_surname", "may_apply_to_court"],
    )
    assert issue is not None
    assert "top-level OR" in issue
    assert "2 distinct outcome sinks" in issue


def test_single_sink_or_duplicate_does_not_trigger_multi_sink_guard(arc) -> None:
    issue = arc._multi_sink_question_conclusion_issue(
        {
            "op": "or",
            "args": [
                {"op": "ref", "symbol_id": "may_change_surname"},
                {"op": "ref", "symbol_id": "may_change_surname"},
            ],
        },
        ["may_change_surname"],
    )
    assert issue is None
