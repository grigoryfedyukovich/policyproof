"""Phase-2 envelope hardening tests for bench/arc_bench.py.

Covers Tasks 1-7 of the Phase-2 pipeline hardening work, plus four repairs
made on top of the original candidate implementation (see REPAIR_NOTES.md
for what was wrong and why):

  - op-name normalization (boolean_not -> not)                     [original]
  - deterministic coercion of known bad envelope shapes             [original]
  - top-level stray-key stripping                                   [original]
  - group-member optional text/note field                           [original]
  - vocabulary relevance filtering                                  [original]
  - non-dict Phase-2 responses now flow into repair instead of      [repaired]
    aborting unrepaired (_wrap_non_dict_phase2_response)
  - relevance-aware outcome_candidate_rules capping instead of      [repaired]
    blind positional truncation (_cap_outcome_candidate_rules)

The three `main()`-level control-flow changes (Phase 2a/2b/
group_instantiations failures now scoring DEFERRED via
_emit_deferred_and_exit instead of sys.exit(1), and the `for override in
overrides` loop-variable-shadowing fix) are NOT exercised here -- they sit
inside `main()`, which needs a live pydantic + app.* import chain this
module's own tests can't assume is available, and needs a real/replayed
LLM run to reach. They're covered by static review in REPAIR_NOTES.md.
Re-running the syllo-* items end-to-end (or `--replay-dir` against one of
the archived dev-* traces that hit these paths) is the real verification
once this lands somewhere with the full dependency set installed.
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


# ── Task 1: op-name normalization ─────────────────────────────────────────────

def test_normalize_expr_dict_boolean_not_alias(arc) -> None:
    """Confirmed syllo-0 crash: model emits op=boolean_not instead of not."""
    node = {"op": "boolean_not", "arg": {"op": "ref", "symbol_id": "is_mortal"}}
    arc._normalize_expr_dict(node)
    assert node["op"] == "not"
    assert node["arg"]["op"] == "ref"


def test_normalize_expr_dict_boolean_not_nested(arc) -> None:
    node = {
        "op": "and",
        "args": [
            {"op": "boolean_not", "arg": {"op": "ref", "symbol_id": "a"}},
            {"op": "ref", "symbol_id": "b"},
        ],
    }
    arc._normalize_expr_dict(node)
    assert node["args"][0]["op"] == "not"
    assert node["op"] == "and"


def test_normalize_expr_dict_unknown_op_unchanged(arc) -> None:
    """Do not invent aliases -- unknown ops pass through (validation will fail)."""
    node = {"op": "totally_made_up", "arg": {"op": "ref", "symbol_id": "x"}}
    arc._normalize_expr_dict(node)
    assert node["op"] == "totally_made_up"


def test_expr_op_aliases_seeded_from_observed_typos_only(arc) -> None:
    assert "boolean_not" in arc._EXPR_OP_ALIASES
    assert arc._EXPR_OP_ALIASES["boolean_not"] == "not"
    for speculative in ("logical_not", "negate", "unary_not", "!", "~"):
        assert speculative not in arc._EXPR_OP_ALIASES


# ── Task 2: deterministic coercion ────────────────────────────────────────────

def test_coerce_lifts_nested_result_premise(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "result": {
            "premise": {"op": "bool", "bool_value": True},
            "group_instantiations": [],
        },
    }
    out = arc._coerce_phase2_envelope(raw, kind="premise")
    assert "result" not in out
    assert out["premise"] == {"op": "bool", "bool_value": True}
    assert out["translator_id"] == "t0"


def test_coerce_lifts_nested_result_question(arc) -> None:
    raw = {
        "translator_id": "t0",
        "result": {
            "matched": False,
            "conclusion": {"op": "bool", "bool_value": False},
        },
    }
    out = arc._coerce_phase2_envelope(raw, kind="question")
    assert out["matched"] is False
    assert out["conclusion"]["op"] == "bool"
    assert "result" not in out


def test_coerce_wraps_bare_bool_premise(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "h",
        "premise": True,
    }
    out = arc._coerce_phase2_envelope(raw, kind="premise")
    assert out["premise"] == {"op": "bool", "bool_value": True}


def test_coerce_strips_stray_top_level_keys(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "h",
        "matched": False,
        "conclusion": {"op": "bool", "bool_value": False},
        "declarations": {},
        "scenario": "echoed input",
    }
    out = arc._coerce_phase2_envelope(raw, kind="question")
    assert "declarations" not in out
    assert "scenario" not in out
    assert out["matched"] is False
    assert out["conclusion"]["op"] == "bool"


# ── REPAIR 1: non-dict Phase-2 responses now reach the repair pass ────────────
#
# Original candidate: `if not isinstance(raw_dict, dict): raise ValueError(...)`
# ran BEFORE the try/except ValidationError block that triggers the LLM repair
# fallback -- so a response that's just a bare `true`/`false` at the top level
# (the shape O's dev-230 note most plausibly describes) still hard-aborted
# unrepaired, defeating the whole point of this task. Fixed by wrapping the
# raw value and letting it flow into the normal validate/repair path instead.

def test_wrap_non_dict_phase2_response_preserves_value(arc) -> None:
    assert arc._wrap_non_dict_phase2_response(True) == {"_raw_value": True}
    assert arc._wrap_non_dict_phase2_response(False) == {"_raw_value": False}
    assert arc._wrap_non_dict_phase2_response(None) == {"_raw_value": None}
    assert arc._wrap_non_dict_phase2_response([1, 2]) == {"_raw_value": [1, 2]}


def test_wrap_non_dict_phase2_response_key_not_a_real_envelope_field(arc) -> None:
    """"_raw_value" must never collide with a real envelope field -- if it
    did, _coerce_phase2_envelope's stray-key stripper would silently delete
    the wrapped value instead of preserving it for the repair prompt to see.
    """
    wrapped = arc._wrap_non_dict_phase2_response(False)
    assert "_raw_value" not in arc._BENCH_PREMISE_ENVELOPE_FIELDS
    assert "_raw_value" not in arc._BENCH_QUESTION_ENVELOPE_FIELDS
    assert wrapped["_raw_value"] is False


# ── REPAIR 2: relevance-aware outcome_candidate_rules capping ─────────────────
#
# Original candidate: `_cap_outcome_candidate_rules` truncated by whatever
# order the candidates dict happened to be in (module declaration order --
# see infer_outcome_symbols's docstring), which has zero relationship to
# relevance for the current question. For the exact large-module case this
# task exists to fix (dev-238: ~48 symbols), blind positional truncation
# could drop the one candidate that actually matters just as easily as keep
# it. Fixed: rank candidates by token overlap with the question text first,
# falling back to positional order when there's no text or no overlap at all.

def test_cap_outcome_candidate_rules_keeps_relevant_when_over_positional_limit(arc) -> None:
    rules = {
        f"unrelated_candidate_{i}": [f"WHEN x_{i} ASSERT unrelated_candidate_{i}"]
        for i in range(18)
    }
    rules["may_claim_expenses"] = ["WHEN has_receipt ASSERT may_claim_expenses"]
    rules["may_claim_relief"] = ["WHEN has_receipt ASSERT may_claim_relief"]
    capped = arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="Can I claim my expenses back?"
    )
    assert len(capped) == 12
    assert "may_claim_expenses" in capped, (
        "the only candidate lexically related to the question must survive "
        "the cap -- a positional truncation would drop it since it's last "
        "in insertion order"
    )


def test_cap_outcome_candidate_rules_positional_fallback_no_question_text(arc) -> None:
    """No question_text given -> same behavior as before (positional)."""
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(20)}
    capped = arc._cap_outcome_candidate_rules(rules, max_candidates=12)
    assert list(capped.keys()) == [f"cand_{i}" for i in range(12)]


def test_cap_outcome_candidate_rules_positional_fallback_no_overlap(arc) -> None:
    """Question text given but shares no tokens with anything -> don't let a
    zero-signal ranking reshuffle candidates arbitrarily; fall back."""
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(20)}
    capped = arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="completely unrelated widget spelunking"
    )
    assert list(capped.keys()) == [f"cand_{i}" for i in range(12)]


def test_cap_outcome_candidate_rules_noop_under_limit(arc) -> None:
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(5)}
    capped = arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="anything at all"
    )
    assert capped == rules


def test_cap_outcome_candidate_rules_exact_count_unchanged(arc) -> None:
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(20)}
    capped = arc._cap_outcome_candidate_rules(rules, max_candidates=12)
    assert len(capped) == 12
    assert list(capped.keys()) == [f"cand_{i}" for i in range(12)]


# ── Task 3: group-member optional text ────────────────────────────────────────

def test_group_member_accepts_optional_text() -> None:
    from app.dsl.ast import GroupMember, GroupInstantiation

    m = GroupMember.model_validate(
        {
            "member_id": "m2",
            "values": [["has_consent", True]],
            "text": "inferred synthetic member for the applicant",
        }
    )
    assert m.member_id == "m2"
    assert m.text and "inferred" in m.text

    gi = GroupInstantiation.model_validate(
        {
            "group_id": "applicants",
            "members": [
                {
                    "member_id": "m2",
                    "values": [["has_consent", True]],
                    "text": "why I added this member",
                }
            ],
        }
    )
    assert gi.members[0].text is not None


def test_normalize_raw_maps_member_note_to_text(arc) -> None:
    raw = {
        "premise": {"op": "bool", "bool_value": True},
        "group_instantiations": [
            {
                "group_id": "g1",
                "members": [
                    {"member_id": "m1", "values": [], "note": "synthetic"},
                ],
            }
        ],
    }
    arc._normalize_raw(raw)
    member = raw["group_instantiations"][0]["members"][0]
    assert member.get("text") == "synthetic"
    assert "note" not in member


# ── Task 4: vocab filter + candidate cap ──────────────────────────────────────

def test_filter_vocabulary_keeps_overlapping_symbols(arc) -> None:
    vocab = {
        "symbols": [
            {"symbol_id": "may_claim_expenses", "name": "may claim expenses", "aliases": []},
            {"symbol_id": "must_not_hand_over", "name": "must not hand over", "aliases": []},
            {"symbol_id": "has_consent", "name": "has consent", "aliases": []},
        ],
        "groups": [{"group_id": "people", "name": "people", "attributes": []}],
        "enums": [],
        "aliases": [],
    }
    filtered = arc._filter_vocabulary_for_text(
        vocab, "Can I claim the expenses I incurred last year?"
    )
    sids = {s["symbol_id"] for s in filtered["symbols"]}
    assert "may_claim_expenses" in sids
    assert "must_not_hand_over" not in sids
    assert filtered["groups"]


def test_filter_vocabulary_falls_back_when_nothing_matches(arc) -> None:
    vocab = {
        "symbols": [
            {"symbol_id": "alpha_beta", "name": "alpha beta", "aliases": []},
        ],
        "groups": [],
        "enums": [],
        "aliases": [],
    }
    filtered = arc._filter_vocabulary_for_text(
        vocab, "completely unrelated question about widgets"
    )
    assert len(filtered["symbols"]) == 1


# ── Task 5 / prompts: smoke that guidance strings are present ─────────────────

def test_premise_prompt_mentions_grammar_noise(arc) -> None:
    prompt = arc.build_premise_prompt()
    assert "grammatical noise" in prompt.lower() or "grammar" in prompt.lower()
    assert "Do not echo INPUT fields" in prompt or "do not echo INPUT fields" in prompt


def test_question_prompt_mentions_weak_evidence(arc) -> None:
    prompt = arc.build_question_prompt()
    assert "matched=false" in prompt.lower() or "matched=false" in prompt
    assert "Do not echo INPUT fields" in prompt or "do not echo INPUT fields" in prompt
    assert "annual investment allowance" in prompt or "WEAK" in prompt


def test_phase2_repair_prompt_shapes(arc) -> None:
    p = arc.build_phase2_repair_prompt(kind="premise")
    assert "premise" in p.lower()
    assert "result" in p.lower()
    q = arc.build_phase2_repair_prompt(kind="question")
    assert "conclusion" in q.lower()
