"""--validate-composition tests for bench/arc_bench.py.

Covers the composition-validation feature: for every internal
discourse-tree node preprocess mode combines two or more per-clause LLM
answers into, independently re-formalize that node's own surface text with
a *separate* LLM call (reusing the same CAR_LIST_PROMPT / AtomListEnvelope
/ compose_envelope_from_atoms path car_monolithic mode already uses) and
compare the two -- purely diagnostic, never changes the run's verdict.

  - _fold_assertions_to_expr: AND together zero-or-more rule assertions
    into one comparable Expr                                    [pure]
  - _clean_composition_surface: strip the discourse parser's internal
    LIST_ITEM_BREAK marker before it reaches an LLM or a printed/written
    trace -- every other LLM-facing path in this codebase already did
    this; the validator call was, for a while, the one that didn't [pure]
  - _should_validate_composition_node / _composition_node_status: the
    skip-compound-spans / classify-the-result pure logic factored out of
    _raw_formalize_preprocess's validation loop                 [pure]
  - _compare_composition_exprs: structural equivalence via the existing
    canonicalize_expr/semantic_hash machinery                   [pydantic]
  - _raw_validate_composition_node: the LLM half, mocked here via a fake
    arc._raw_call so no network/pydantic model instantiation of the real
    google-genai/openai clients is needed                       [pydantic]

The three functions above all need a live pydantic + app.* import chain
(AtomListEnvelope, PolicyUnitEnvelope, Expr, canonicalize_expr) that this
sandbox may not have -- see the corresponding tests in
tests/test_relation_rules.py for the pydantic-free half of this feature
(compose_envelope_from_trees's node_expr_trace_out, which needs no pydantic
at all since discourse.py/relation_rules.py work on raw dicts). Re-running
this file (or `--validate-composition --replay-dir` against a hand-authored
replay fixture) somewhere with the full dependency set installed is the
real end-to-end verification.
"""
from __future__ import annotations

import importlib.util
import json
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


def _fake_raw_call(atom_list_json: str):
    """Stand in for arc._raw_call: hands back one canned AtomListEnvelope
    JSON body regardless of what was asked, bumping call_counter like the
    real thing does. No network, no replay_dir file needed."""
    def _fake(raw_client, *, model, system_prompt, user_payload, timeout,
              trace_label, run_dir=None, call_counter=None, replay_dir=None,
              response_schema=None, **_ignored):
        if call_counter is not None:
            call_counter[0] += 1
        return atom_list_json
    return _fake


# ── _should_validate_composition_node / _composition_node_status ──────────
# Pure classification helpers -- no pydantic, no LLM -- factored out of
# _raw_formalize_preprocess's validation loop specifically so the growing
# set of branches (skip / error / not-comparable / agree / disagree) has
# somewhere to be tested directly instead of only reachable through a full
# preprocess run.

def test_should_validate_composition_node_at_threshold_runs(arc) -> None:
    assert arc._should_validate_composition_node(2, 2) is True


def test_should_validate_composition_node_under_threshold_runs(arc) -> None:
    assert arc._should_validate_composition_node(1, 2) is True


def test_should_validate_composition_node_over_threshold_skips(arc) -> None:
    """The exact case that motivated this: a long, multi-fact policy
    sentence (many leaves under one node) gets skipped rather than scored,
    since the two formalization paths reliably diverge in shape there for
    reasons that aren't about either side being wrong."""
    assert arc._should_validate_composition_node(3, 2) is False


def test_composition_node_status_validator_error_takes_priority(arc) -> None:
    """A failed validator call is reported as an error regardless of what
    not_comparable/agrees happen to be set to -- those are meaningless
    when the validator didn't produce anything usable."""
    assert arc._composition_node_status(validator_ok=False, not_comparable=True, agrees=True) == "validator_error"


def test_composition_node_status_not_comparable(arc) -> None:
    assert arc._composition_node_status(validator_ok=True, not_comparable=True, agrees=False) == "not_comparable"


def test_composition_node_status_agree(arc) -> None:
    assert arc._composition_node_status(validator_ok=True, not_comparable=False, agrees=True) == "agree"


def test_composition_node_status_disagree(arc) -> None:
    assert arc._composition_node_status(validator_ok=True, not_comparable=False, agrees=False) == "disagree"


# ── _clean_composition_surface ─────────────────────────────────────────────

def test_clean_composition_surface_replaces_list_item_break_with_space(arc) -> None:
    """The exact real example: LIST_ITEM_BREAK sitting mid-sentence with no
    surrounding whitespace, as seen live in --validate-composition surface
    text before this fix ("...joint claim.\\ue000You and anyone...")."""
    raw = "This is known as a joint claim.\ue000You and anyone you're applying with can claim."
    cleaned = arc._clean_composition_surface(raw, list_item_break="\ue000")
    assert "\ue000" not in cleaned
    assert cleaned == "This is known as a joint claim. You and anyone you're applying with can claim."


def test_clean_composition_surface_no_marker_present_is_a_no_op(arc) -> None:
    text = "If you are 18 or over, you may vote."
    assert arc._clean_composition_surface(text, list_item_break="\ue000") == text


def test_clean_composition_surface_multiple_markers(arc) -> None:
    raw = "a\ue000b\ue000c"
    assert arc._clean_composition_surface(raw, list_item_break="\ue000") == "a b c"


# ── _fold_assertions_to_expr ───────────────────────────────────────────────

def test_fold_assertions_to_expr_empty_list_is_none(arc) -> None:
    assert arc._fold_assertions_to_expr([]) is None


def test_fold_assertions_to_expr_single_assertion_passes_through(arc) -> None:
    a = {"op": "ref", "symbol_id": "x"}
    assert arc._fold_assertions_to_expr([a]) == a


def test_fold_assertions_to_expr_multiple_assertions_are_anded(arc) -> None:
    a = {"op": "ref", "symbol_id": "x"}
    b = {"op": "ref", "symbol_id": "y"}
    assert arc._fold_assertions_to_expr([a, b]) == {"op": "and", "args": [a, b]}


def test_fold_assertions_to_expr_ignores_non_dict_entries(arc) -> None:
    """compose_envelope_from_atoms should never actually produce a
    non-dict rule assertion, but this fold is a diagnostic-pass building
    block -- malformed input degrading gracefully rather than crashing the
    whole validation pass matters more here than it would in production
    composition code."""
    a = {"op": "ref", "symbol_id": "x"}
    assert arc._fold_assertions_to_expr([a, None, "not a dict"]) == a  # type: ignore[list-item]


# ── _compare_composition_exprs ─────────────────────────────────────────────

def test_compare_composition_exprs_both_none_agree(arc) -> None:
    """Neither side asserted anything for this node -- that's agreement,
    not a mismatch (e.g. an atom-only 'kind: procedure' node)."""
    assert arc._compare_composition_exprs(None, None) is True


def test_compare_composition_exprs_one_sided_none_disagrees(arc) -> None:
    a = {"op": "ref", "symbol_id": "x"}
    assert arc._compare_composition_exprs(a, None) is False
    assert arc._compare_composition_exprs(None, a) is False


def test_compare_composition_exprs_identical_exprs_agree(arc) -> None:
    a = {"op": "ref", "symbol_id": "aged_18_or_over"}
    b = {"op": "ref", "symbol_id": "aged_18_or_over"}
    assert arc._compare_composition_exprs(a, b) is True


def test_compare_composition_exprs_commutative_reorder_still_agrees(arc) -> None:
    """canonicalize_expr sorts commutative (and/or) args by hash -- 'x and
    y' vs 'y and x' must compare equal, since arg order is exactly the
    kind of harmless variance a fresh, independent LLM call could
    introduce without it being a real disagreement."""
    a = {"op": "and", "args": [{"op": "ref", "symbol_id": "x"}, {"op": "ref", "symbol_id": "y"}]}
    b = {"op": "and", "args": [{"op": "ref", "symbol_id": "y"}, {"op": "ref", "symbol_id": "x"}]}
    assert arc._compare_composition_exprs(a, b) is True


def test_compare_composition_exprs_different_symbol_disagrees(arc) -> None:
    a = {"op": "ref", "symbol_id": "may_vote"}
    b = {"op": "ref", "symbol_id": "may_apply_for_a_passport"}
    assert arc._compare_composition_exprs(a, b) is False


def test_compare_composition_exprs_malformed_expr_is_a_mismatch_not_a_crash(arc) -> None:
    """An Expr shape neither Pydantic model can validate must count as a
    disagreement, never raise -- this whole pass is diagnostic and must
    not be able to take an otherwise-successful run down."""
    a = {"op": "ref", "symbol_id": "x"}
    bad = {"op": "not_a_real_expr_op"}
    assert arc._compare_composition_exprs(a, bad) is False
    assert arc._compare_composition_exprs(bad, a) is False


# ── build_atom_list_repair_prompt ──────────────────────────────────────────

def test_atom_list_repair_prompt_covers_all_four_observed_mistakes(arc) -> None:
    """Each of the four sub-failure kinds found by hand-inspecting real
    repair-retry output (dev-0/dev-1, the 14/19 nodes that failed even
    after the first repair attempt) needs its own worked example in the
    prompt -- a single generic "fix the shape" instruction was already
    tried (that's MISTAKE 1) and demonstrably wasn't enough on its own."""
    prompt = arc.build_atom_list_repair_prompt()
    assert "MISTAKE 1" in prompt and "MISTAKE 2" in prompt
    assert "MISTAKE 3" in prompt and "MISTAKE 4" in prompt
    # polarity/modality null vs. omit-the-key guidance
    assert '"polarity": null' in prompt
    assert "OMIT the key" in prompt
    # unsupported.reason must be a string, not a bool
    assert '"reason": true' in prompt
    # no inventing new fields for content that doesn't fit
    assert '"value": "215"' in prompt


# ── _coerce_atom_dict / _coerce_atom_list_envelope ──────────────────────────
# Direct tests of the pure coercion logic itself (elsewhere in this file it's
# only exercised indirectly, through _raw_validate_composition_node's fake
# _raw_call). Mirrors tests/test_car_atom_coercion.py, which covers the
# separate, services.py-local copy of this same logic used in production.

def test_coerce_atom_dict_nests_the_flattened_action_shape(arc) -> None:
    fixed = arc._coerce_atom_dict({"label": "18 or over", "modality": "may", "type": "action"})
    assert fixed == {
        "kind": "action",
        "condition": None,
        "action": {"label": "18 or over", "modality": "may"},
        "relation": None,
        "unsupported": None,
    }


def test_coerce_atom_dict_rescues_flattened_condition_beside_a_nested_action(arc) -> None:
    """Live production failure (dev-0 trace, request
    validate_composition_s11_ -- this exact payload, verbatim): the
    condition's fields (label, polarity) were flattened onto the atom's
    top level while the action was ALREADY correctly nested -- a
    "partially flattened" shape the original flattening heuristic missed
    entirely, since it only fired when BOTH condition and action were
    absent. Before this fix the condition was silently dropped and
    compose_envelope_from_atoms produced `TRUE IMPLIES
    may_get_help_with_court_fees` (an unconditional grant) instead of the
    correct conditional rule -- confirmed live, and the direct cause of a
    composition-validation DISAGREE in that trace."""
    fixed = arc._coerce_atom_dict({
        "label": "on benefits or low income",
        "polarity": "positive",
        "relation": "necessary",
        "action": {"label": "get help with court fees", "modality": "may"},
    })
    assert fixed["kind"] == "mixed"
    assert fixed["condition"] == {"label": "on benefits or low income", "polarity": "positive"}
    assert fixed["action"] == {"label": "get help with court fees", "modality": "may"}
    assert fixed["relation"] == "necessary"


def test_coerce_atom_dict_rescues_flattened_action_beside_a_nested_condition(arc) -> None:
    """Symmetric case to the above: condition already nested, action's
    fields (label, modality) flattened alongside it."""
    fixed = arc._coerce_atom_dict({
        "condition": {"label": "18 or over", "polarity": "positive"},
        "label": "vote",
        "modality": "may",
    })
    assert fixed["kind"] == "mixed"
    assert fixed["condition"] == {"label": "18 or over", "polarity": "positive"}
    assert fixed["action"] == {"label": "vote", "modality": "may"}


def test_coerce_atom_dict_falsy_group_is_treated_as_absent_not_malformed(arc) -> None:
    """Live production failure (dev-1 trace, request
    validate_composition_s0_1 -- this exact payload, verbatim): "group":
    false is the model's own way of saying "no group here", NOT an
    attempted-but-malformed value. Before this fix, "is not None" (True
    for `False`) threw away perfectly good condition/action content over
    a benign false-instead-of-omitted quirk."""
    fixed = arc._coerce_atom_dict({
        "label": "adopt child",
        "modality": "may",
        "condition": {"label": "age 21 or over", "group": False, "polarity": "positive"},
        "relation": "necessary",
    })
    assert fixed["kind"] == "mixed"
    assert fixed["unsupported"] is None
    assert fixed["condition"] == {"label": "age 21 or over", "polarity": "positive"}
    assert fixed["action"] == {"label": "adopt child", "modality": "may"}


def test_coerce_atom_dict_accepts_consequent_as_an_action_alias(arc) -> None:
    """Live production failure (dev-1 trace, request
    validate_composition_s0_1 -- this exact payload, verbatim): "consequent"
    used as an alternate name for "action". Before this fix it was an
    unrecognized key that got silently dropped, losing "child put at
    risk" entirely."""
    fixed = arc._coerce_atom_dict({
        "label": "mental disability present",
        "polarity": "positive",
        "relation": "necessary",
        "consequent": {"label": "child put at risk", "polarity": "positive"},
    })
    assert fixed["kind"] == "mixed"
    assert fixed["condition"] == {"label": "mental disability present", "polarity": "positive"}
    assert fixed["action"]["label"] == "child put at risk"
    assert fixed["unsupported"] is None


def test_coerce_atom_dict_drops_null_polarity(arc) -> None:
    fixed = arc._coerce_atom_dict({"condition": {"label": "x", "polarity": None}, "action": None})
    assert "polarity" not in fixed["condition"]


def test_coerce_atom_dict_maps_fragment_to_text(arc) -> None:
    fixed = arc._coerce_atom_dict({"unsupported": {"fragment": "apply using form C2", "reason": True}})
    assert fixed["unsupported"] == {"text": "apply using form C2", "reason": "unsupported"}


def test_coerce_atom_dict_reassembles_flattened_unsupported_marker(arc) -> None:
    """Live production failure (dev-0 trace, request
    validate_composition_s18_ -- this exact payload, verbatim): the model
    flattened the unsupported marker AND its text onto the atom's top
    level, with "unsupported" reduced to a bare `true` sentinel, instead
    of nesting them as {"unsupported": {"text": ..., "reason": ...}}.
    Before this fix the atom was unsalvageable (returned None) and the
    resulting empty atoms list forced an unnecessary repair LLM call --
    confirmed live against this session's trace."""
    fixed = arc._coerce_atom_dict({
        "kind": "procedure",
        "unsupported": True,
        "text": (
            "Fill in 'Apply to keep your contact details confidential from "
            "other parties in family proceedings' (form C8) and send it "
            "with your application."
        ),
    })
    assert fixed is not None
    assert fixed["kind"] == "procedure"
    assert fixed["unsupported"]["text"].startswith("Fill in 'Apply to keep")
    assert fixed["unsupported"]["reason"] == "unsupported"


def test_coerce_atom_dict_strips_invented_fields(arc) -> None:
    fixed = arc._coerce_atom_dict({
        "action": {"label": "pay the court fee", "modality": "must", "value": "215", "unit": "GBP"},
        "condition": None,
        "symbol_id": "sym_001",
    })
    assert fixed["action"] == {"label": "pay the court fee", "modality": "must"}


def test_coerce_atom_dict_drops_an_unrecognized_relation_object(arc) -> None:
    """Regression: relation as {"verb": ..., "action_label": ...} (rather
    than the plain string literal the schema wants) must not crash on the
    `in`-a-frozenset membership check -- a dict isn't hashable."""
    fixed = arc._coerce_atom_dict({
        "action": {"label": "vote", "modality": "may"},
        "condition": None,
        "relation": {"verb": "requires", "action_label": "18 or over"},
    })
    assert fixed["relation"] is None


def test_coerce_atom_dict_surfaces_present_but_malformed_relation_as_unsupported(arc) -> None:
    """A relation that WAS present but couldn't be parsed must not be
    silently dropped to None alongside a condition+action pair -- unlike
    an atom with no relation key at all (a legitimate, correct signal for
    plain sufficiency), relation_expr compiles "prohibits"/"exception"
    with a NEGATED antecedent or consequent, so silently defaulting a
    malformed one of those to None can compile the LOGICAL OPPOSITE of
    what was meant, not just lose information. The atom must come back as
    an unsupported placeholder (condition/action cleared, so
    compose_envelope_from_atoms routes it to unsupported_fragments
    instead of a rule) rather than a rule with silently-wrong polarity."""
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415

    fixed = arc._coerce_atom_dict({
        "condition": {"label": "you are under 18"},
        "action": {"label": "purchase alcohol", "modality": "may"},
        "relation": {"verb": "prohibits", "action_label": "purchase alcohol"},
    })
    assert fixed["kind"] == "procedure"
    assert fixed["condition"] is None
    assert fixed["action"] is None
    assert fixed["relation"] is None
    assert fixed["unsupported"] is not None
    assert "under 18" in fixed["unsupported"]["text"]
    assert "purchase alcohol" in fixed["unsupported"]["text"]
    AtomEnvelope.model_validate(fixed)


def test_coerce_atom_dict_absent_relation_still_means_plain_sufficiency(arc) -> None:
    """The legitimate case this fix must NOT disturb: no relation key at
    all (the common case -- most atoms don't state one) still means plain
    sufficiency, not "malformed, surface as unsupported"."""
    fixed = arc._coerce_atom_dict({
        "condition": {"label": "18 or over"},
        "action": {"label": "vote", "modality": "may"},
    })
    assert fixed["kind"] == "mixed"
    assert fixed["relation"] is None
    assert fixed["unsupported"] is None
    assert fixed["condition"]["label"] == "18 or over"
    assert fixed["action"]["label"] == "vote"


def test_coerce_atom_dict_orphaned_relation_surfaces_as_unsupported(arc) -> None:
    """Live production failure (dev-0 trace, request
    validate_composition_s8_0 -- this exact payload, verbatim): a VALID
    relation ("necessary") with no condition present at all -- the model
    tried to express the condition via an invented, non-schema "if": [...]
    cross-reference to an earlier atom instead of nesting it in this one.
    compose_envelope_from_atoms only calls relation_expr when BOTH
    condition and action are present, so with no condition it silently
    fell back to an UNCONDITIONAL `TRUE IMPLIES action` -- confirmed live:
    "must ask court's permission" became unconditional instead of the
    conditional obligation the source text actually describes. The atom
    must come back as an unsupported placeholder, not a silently
    unconditional rule."""
    fixed = arc._coerce_atom_dict({
        "label": "ask court's permission to apply",
        "modality": "must",
        "kind": "action",
        "relation": "necessary",
        "if": ["not fit one of these descriptions"],
    })
    assert fixed["kind"] == "procedure"
    assert fixed["condition"] is None
    assert fixed["action"] is None
    assert fixed["relation"] is None
    assert fixed["unsupported"] is not None
    assert "ask court's permission" in fixed["unsupported"]["text"]
    assert "necessary" in fixed["unsupported"]["reason"]


def test_coerce_atom_dict_condition_only_orphaned_relation_is_not_flagged(arc) -> None:
    """The asymmetric case does NOT need the same treatment: relation set
    with a condition but no action never reaches relation_expr either way
    (compose_envelope_from_atoms requires both to emit a rule), so there's
    no consequent for a lost relation to be silently misapplied to -- no
    danger, and flagging it would just be noise."""
    fixed = arc._coerce_atom_dict({
        "condition": {"label": "on benefits or low income"},
        "relation": "necessary",
    })
    assert fixed["kind"] == "condition"
    assert fixed["unsupported"] is None
    assert fixed["condition"] is not None


def test_coerce_atom_dict_returns_none_when_nothing_salvageable(arc) -> None:
    assert arc._coerce_atom_dict({"foo": "bar", "baz": 42}) is None
    assert arc._coerce_atom_dict("not a dict") is None


def test_coerce_atom_list_envelope_wraps_a_bare_list(arc) -> None:
    result = arc._coerce_atom_list_envelope([{"label": "vote", "modality": "may", "type": "action"}])
    assert len(result["atoms"]) == 1


def test_coerce_atom_list_envelope_preserves_a_legitimately_empty_list(arc) -> None:
    assert arc._coerce_atom_list_envelope({"atoms": []}) == {"atoms": []}


def test_coerce_atom_list_envelope_unchanged_when_every_atom_unsalvageable(arc) -> None:
    """Regression guard: a non-empty atoms list that coerces down to
    nothing must come back UNCHANGED, not as a spuriously-valid empty
    envelope -- that would look identical to a span with legitimately zero
    atoms."""
    raw = {"atoms": [{"foo": "bar", "baz": 42}]}
    assert arc._coerce_atom_list_envelope(raw) is raw


def test_coerce_atom_list_envelope_unchanged_when_top_level_unrecognizable(arc) -> None:
    raw = {"totally": "unrelated"}
    assert arc._coerce_atom_list_envelope(raw) is raw


# ── _partial_validate_atoms ──────────────────────────────────────────────────
# The tier below _coerce_atom_list_envelope's reshaping: when the WHOLE
# coerced list still fails AtomListEnvelope.model_validate() because of a
# problem in just one atom (e.g. a malformed `group` sub-object the
# reshaping heuristics don't specifically know how to fix), this validates
# each atom independently so only that one atom is lost instead of every
# atom in the list.

def test_partial_validate_atoms_keeps_the_good_ones_and_drops_only_the_bad_one(arc) -> None:
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    coerced = {
        "atoms": [
            {"kind": "condition", "condition": {"label": f"ok {i}"}, "action": None,
             "relation": None, "unsupported": None}
            for i in range(3)
        ] + [
            # Reshaped by _coerce_atom_dict already, but still invalid: a
            # malformed `group` sub-object isn't something the reshaping
            # heuristics inspect the inner shape of.
            {"kind": "condition",
             "condition": {"label": "bad one", "group": {"not": "a valid AtomGroup"}},
             "action": None, "relation": None, "unsupported": None},
        ],
    }
    kept, dropped = arc._partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
    assert dropped == 1
    assert len(kept) == 3
    assert all(isinstance(atom, AtomEnvelope) for atom in kept)
    assert [atom.condition.label for atom in kept] == ["ok 0", "ok 1", "ok 2"]


def test_partial_validate_atoms_all_valid_drops_nothing(arc) -> None:
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    coerced = {"atoms": [
        {"kind": "action", "condition": None, "action": {"label": "vote", "modality": "may"},
         "relation": None, "unsupported": None},
    ]}
    kept, dropped = arc._partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
    assert dropped == 0
    assert len(kept) == 1


def test_partial_validate_atoms_non_atoms_shape_returns_empty(arc) -> None:
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    assert arc._partial_validate_atoms({"not_atoms": []}, AtomEnvelope, ValidationError) == ([], 0)
    assert arc._partial_validate_atoms("not a dict", AtomEnvelope, ValidationError) == ([], 0)


# ── _raw_validate_composition_node ─────────────────────────────────────────
# Fixture scenario throughout: "If you are 18 or over, you may vote." --
# gather_expr composes this (see the matching test in test_relation_rules.py)
# to implies(ref("has_18_or_over"), ref("may_vote")). Deliberately a single
# condition + single consequent action, not a multi-condition antecedent --
# see _raw_validate_composition_node's own docstring for why a compound
# antecedent's atom-list re-formalization isn't guaranteed to agree even
# when both sides are defensible, which would make it a poor fixture for
# pinning down exact expected behavior here.

def test_validate_composition_node_agrees_with_matching_reformalization(arc, monkeypatch) -> None:
    atom_list_json = json.dumps({
        "atoms": [{
            "kind": "mixed",
            "condition": {"label": "18 or over", "polarity": "positive", "group": None},
            "action": {"label": "vote", "modality": "may", "group": None},
            "relation": "enables",
            "unsupported": None,
        }],
    })
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call(atom_list_json))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["error"] is None

    composed_expr = {
        "op": "implies",
        "antecedent": {"op": "ref", "symbol_id": "has_18_or_over"},
        "consequent": {"op": "ref", "symbol_id": "may_vote"},
    }
    validated_expr = arc._fold_assertions_to_expr(result["assertions"])
    assert arc._compare_composition_exprs(composed_expr, validated_expr) is True


def test_validate_composition_node_salvages_good_atoms_past_one_unfixable_bad_one(arc, monkeypatch) -> None:
    """The scenario this session's fix addresses directly: one atom (here,
    a label over AtomCondition's max_length=200 -- reshaping checks the
    label is a non-empty string, not its length) fails
    AtomListEnvelope.model_validate() for the WHOLE list. The other,
    perfectly valid atom must survive that -- not get discarded along with
    it -- and NO repair call should be spent doing it, since coerce + per-
    atom validation already recovered everything recoverable for free."""
    atom_list_json = json.dumps({
        "atoms": [
            {
                "kind": "mixed",
                "condition": {"label": "18 or over", "polarity": "positive", "group": None},
                "action": {"label": "vote", "modality": "may", "group": None},
                "relation": "enables",
                "unsupported": None,
            },
            {
                "kind": "condition",
                "condition": {"label": "x" * 250},
                "action": None, "relation": None, "unsupported": None,
            },
        ],
    })
    calls: list[str] = []

    def _sequenced_fake(raw_client, *, model, system_prompt, user_payload,
                         timeout, trace_label, run_dir=None, call_counter=None,
                         replay_dir=None, response_schema=None, **_ignored):
        calls.append(trace_label)
        if call_counter is not None:
            call_counter[0] += 1
        if "repair" in trace_label:
            raise AssertionError("partial validation should have salvaged the good atom for free")
        return atom_list_json

    monkeypatch.setattr(arc, "_raw_call", _sequenced_fake)

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["error"] is None
    assert result["repaired"] is False
    assert result["atoms_dropped"] == 1
    assert calls == ["validate_composition_s0_"]  # no repair call needed

    composed_expr = {
        "op": "implies",
        "antecedent": {"op": "ref", "symbol_id": "has_18_or_over"},
        "consequent": {"op": "ref", "symbol_id": "may_vote"},
    }
    validated_expr = arc._fold_assertions_to_expr(result["assertions"])
    assert arc._compare_composition_exprs(composed_expr, validated_expr) is True


def test_validate_composition_node_disagrees_on_a_different_consequent(arc, monkeypatch) -> None:
    """Same antecedent, but the validator's independent call landed on a
    different action -- a real, meaningful disagreement that
    _compare_composition_exprs must not paper over."""
    atom_list_json = json.dumps({
        "atoms": [{
            "kind": "mixed",
            "condition": {"label": "18 or over", "polarity": "positive", "group": None},
            "action": {"label": "apply for a passport", "modality": "may", "group": None},
            "relation": "enables",
            "unsupported": None,
        }],
    })
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call(atom_list_json))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True

    composed_expr = {
        "op": "implies",
        "antecedent": {"op": "ref", "symbol_id": "has_18_or_over"},
        "consequent": {"op": "ref", "symbol_id": "may_vote"},
    }
    validated_expr = arc._fold_assertions_to_expr(result["assertions"])
    assert arc._compare_composition_exprs(composed_expr, validated_expr) is False


def test_validate_composition_node_no_action_in_span_yields_no_assertions(arc, monkeypatch) -> None:
    """The atom-list path can only emit a rule from a condition+action
    pair (see compose_envelope_from_atoms) -- a span with just a bare
    condition and no action produces zero rules, not an error. This is the
    "not_comparable" case _raw_formalize_preprocess's call site checks for
    before ever calling _compare_composition_exprs."""
    atom_list_json = json.dumps({
        "atoms": [{
            "kind": "condition",
            "condition": {"label": "aged 18 or over", "polarity": "positive", "group": None},
            "action": None,
            "relation": None,
            "unsupported": None,
        }],
    })
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call(atom_list_json))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_0", node_surface="you are aged 18 or over",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["error"] is None
    assert result["assertions"] == []


def test_validate_composition_node_malformed_response_reports_error_not_crash(arc, monkeypatch) -> None:
    """A validator response that isn't even valid JSON, or doesn't match
    AtomListEnvelope's schema, must come back as {"ok": False, "error":
    ...} -- never raise. This pass must not be able to take down a run
    that would otherwise have succeeded."""
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call("this is not json"))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is False
    assert result["assertions"] == []
    assert result["error"]


def test_validate_composition_node_coerces_the_flattened_shape_from_real_runs(arc, monkeypatch) -> None:
    """The exact malformed shape observed live in dev-0/dev-1 (19/19 and
    27/27 nodes respectively): condition/action fields flattened onto the
    atom's top level instead of nested under "condition"/"action". Since
    this is a well-characterized, deterministic shape mistake (see
    _coerce_atom_list_envelope / build_atom_list_repair_prompt's
    docstring), it must now be fixed by the free local coerce -- NOT by
    spending a second LLM call on the repair retry. "repaired" reports
    False (no second call was made) and only one _raw_call happens."""
    first_response = json.dumps({
        "atoms": [{
            "label": "18 or over",
            "modality": "may",
            "type": "action",
        }],
    })
    calls: list[str] = []

    def _sequenced_fake(raw_client, *, model, system_prompt, user_payload,
                         timeout, trace_label, run_dir=None, call_counter=None,
                         replay_dir=None, response_schema=None, **_ignored):
        calls.append(trace_label)
        if call_counter is not None:
            call_counter[0] += 1
        if "repair" in trace_label:
            raise AssertionError("coerce should have rescued this without a repair call")
        return first_response

    monkeypatch.setattr(arc, "_raw_call", _sequenced_fake)

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["repaired"] is False
    assert result["error"] is None
    # The coerced atom is action-only (no condition) -- compose_envelope_from_atoms
    # deliberately does not compile a bare action into an unconditional
    # TRUE->outcome rule (see relation_rules.py), so this correctly produces
    # no assertions. What this test actually checks is the coerce path
    # itself: the shape was fixed for free, with no repair retry.
    assert result["assertions"] == []
    # Coerce rescued it -- only the original attempt, no repair retry.
    assert calls == ["validate_composition_s0_"]


def test_validate_composition_node_repairs_a_shape_coerce_cannot_rescue(arc, monkeypatch) -> None:
    """A malformed response coerce genuinely can't make sense of (nothing
    label/condition/action/unsupported-shaped in the one atom-like object)
    must still fall through to the repair LLM call, exactly as before --
    coerce is a fast path in front of the repair retry, not a replacement
    for it."""
    first_response = json.dumps({
        "atoms": [{"foo": "bar", "baz": 42}],
    })
    repaired_response = json.dumps({
        "atoms": [{
            "kind": "action",
            "condition": None,
            "action": {"label": "18 or over", "modality": "may", "group": None},
            "relation": None,
            "unsupported": None,
        }],
    })
    calls: list[str] = []

    def _sequenced_fake(raw_client, *, model, system_prompt, user_payload,
                         timeout, trace_label, run_dir=None, call_counter=None,
                         replay_dir=None, response_schema=None, **_ignored):
        calls.append(trace_label)
        if call_counter is not None:
            call_counter[0] += 1
        return repaired_response if "repair" in trace_label else first_response

    monkeypatch.setattr(arc, "_raw_call", _sequenced_fake)

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["repaired"] is True
    assert result["error"] is None
    # The repaired atom is action-only (no condition) -- correctly produces
    # no assertions under compose_envelope_from_atoms' anti-overclaim
    # safeguard (see relation_rules.py); this test's real focus is that the
    # repair retry fired and produced a valid, parseable shape.
    assert result["assertions"] == []
    assert calls == ["validate_composition_s0_", "validate_composition_repair_s0_"]


def test_validate_composition_node_reports_error_when_repair_also_fails(arc, monkeypatch) -> None:
    """Both the original response AND the repair retry are malformed --
    must report ok=False with repaired=False (the repair was attempted but
    didn't rescue it), never raise."""
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call("still not json, even after repair"))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is False
    assert result["repaired"] is False
    assert result["assertions"] == []
    assert result["error"]


def test_validate_composition_node_clean_first_try_reports_repaired_false(arc, monkeypatch) -> None:
    """A response that validates on the first try must report
    repaired=False -- the repair retry was never needed, and the caller
    (see _raw_formalize_preprocess's "needed the repair retry" summary
    line) needs to be able to tell that apart from a rescued failure."""
    atom_list_json = json.dumps({
        "atoms": [{
            "kind": "mixed",
            "condition": {"label": "18 or over", "polarity": "positive", "group": None},
            "action": {"label": "vote", "modality": "may", "group": None},
            "relation": "enables",
            "unsupported": None,
        }],
    })
    monkeypatch.setattr(arc, "_raw_call", _fake_raw_call(atom_list_json))

    result = arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert result["ok"] is True
    assert result["repaired"] is False


def test_validate_composition_node_never_receives_gold(arc, monkeypatch) -> None:
    """The validator payload is just {"text": node_surface, "known_labels":
    ...} -- document text, never gold. Confirms it isn't accidentally
    exempt from (or, worse, silently defeating) assert_no_benchmark_leak,
    which every _raw_call payload passes through."""
    seen_payloads: list[dict] = []

    def _capturing_fake(raw_client, *, model, system_prompt, user_payload,
                         timeout, trace_label, run_dir=None, call_counter=None,
                         replay_dir=None, response_schema=None, **_ignored):
        seen_payloads.append(user_payload)
        if call_counter is not None:
            call_counter[0] += 1
        return json.dumps({"atoms": []})

    monkeypatch.setattr(arc, "_raw_call", _capturing_fake)
    arc._raw_validate_composition_node(
        raw_client=object(), model="fake-model", timeout=30.0,
        node_path="s0_", node_surface="If you are 18 or over, you may vote.",
        proposal_id="p", document_id="d", span_id="s",
        run_dir=None, call_counter=[0], replay_dir=None,
    )
    assert len(seen_payloads) == 1
    assert set(seen_payloads[0]) == {"text", "known_labels"}
    assert seen_payloads[0]["text"] == "If you are 18 or over, you may vote."
