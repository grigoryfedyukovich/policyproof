"""Tests for app.llm.services's deterministic CAR atom shape coercion.

Covers the production-path counterpart to bench/arc_bench.py's
_coerce_atom_list_envelope / _coerce_atom_dict (see that module's tests in
tests/test_arc_bench_composition_validation.py for the empirical
failure-mode writeup this mirrors): a SEPARATE, services.py-local
implementation, wired in as the `coerce` callback StructuredOutputProvider
implementations invoke only after a raw JSON-object-mode response first
fails schema validation (see app.llm.provider.StructuredOutputProvider's
docstring).

  - _coerce_single_atom_dict / coerce_atom_envelope / coerce_atom_list_envelope:
    the pure reshaping logic                                      [pydantic]
  - propose_via_discourse / propose_via_car_monolithic: confirms the coerce
    callables are actually passed to provider.generate(), not just defined
    and unused                                                     [pydantic]
"""
from __future__ import annotations

from typing import Any

import pytest
from app.documents.normalization import normalize_document
from app.llm.provider import ProviderResult
from app.llm.schemas import AtomEnvelope, AtomListEnvelope
from app.llm.services import (
    PolicyUnitFormalizationService,
    _coerce_single_atom_dict,
    coerce_atom_envelope,
    coerce_atom_list_envelope,
)


# ── _coerce_single_atom_dict ────────────────────────────────────────────────

def test_coerce_single_atom_nests_the_flattened_action_shape() -> None:
    """The MISTAKE 1 shape (see build_atom_list_repair_prompt): condition/
    action fields sitting directly on the atom instead of nested."""
    fixed = _coerce_single_atom_dict({
        "label": "18 or over", "modality": "may", "type": "action",
    })
    assert fixed == {
        "kind": "action",
        "condition": None,
        "action": {"label": "18 or over", "modality": "may"},
        "relation": None,
        "unsupported": None,
    }
    AtomEnvelope.model_validate(fixed)  # must actually satisfy the schema


def test_coerce_single_atom_nests_the_flattened_condition_shape() -> None:
    fixed = _coerce_single_atom_dict({
        "label": "court excuses", "polarity": "positive", "type": "condition",
    })
    assert fixed["kind"] == "condition"
    assert fixed["condition"] == {"label": "court excuses", "polarity": "positive"}
    assert fixed["action"] is None
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_infers_action_from_modality_without_type_key() -> None:
    """"type" isn't always present -- presence of "modality" (action-only)
    vs "polarity" (condition-only) is the fallback signal."""
    fixed = _coerce_single_atom_dict({"label": "renew license", "modality": "must"})
    assert fixed["action"] == {"label": "renew license", "modality": "must"}
    assert fixed["condition"] is None


def test_coerce_single_atom_drops_null_polarity_instead_of_passing_it_through() -> None:
    """MISTAKE 2: polarity/modality as null (neither literal accepts null)
    -- must be OMITTED, not passed through, since the field has a real
    default ("positive"/"may") when simply left out."""
    fixed = _coerce_single_atom_dict({
        "condition": {"label": "court excuses", "polarity": None},
        "action": None,
    })
    assert "polarity" not in fixed["condition"]
    validated = AtomEnvelope.model_validate(fixed)
    assert validated.condition.polarity == "positive"


def test_coerce_single_atom_maps_fragment_to_text_in_unsupported() -> None:
    fixed = _coerce_single_atom_dict({
        "kind": "procedure",
        "unsupported": {"fragment": "apply using form C2", "reason": True},
    })
    assert fixed["unsupported"]["text"] == "apply using form C2"
    # MISTAKE 3: non-string reason (observed: a bare bool) -> replaced with
    # a safe placeholder string rather than passed through to fail validation.
    assert fixed["unsupported"]["reason"] == "unsupported"
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_strips_invented_fields() -> None:
    """MISTAKE 4: content that doesn't fit (e.g. a fee amount) invented as
    a new key instead of folded into the label -- the stray key is
    dropped, not passed through to fail extra="forbid" validation."""
    fixed = _coerce_single_atom_dict({
        "action": {"label": "pay the court fee", "modality": "must", "value": "215", "unit": "GBP"},
        "condition": None,
        "symbol_id": "sym_001",
        "expr": {"op": "bool", "bool_value": True},
    })
    assert fixed["action"] == {"label": "pay the court fee", "modality": "must"}
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_passes_through_an_already_valid_shape() -> None:
    already_valid = {
        "kind": "mixed",
        "condition": {"label": "18 or over", "polarity": "positive", "group": None},
        "action": {"label": "vote", "modality": "may", "group": None},
        "relation": "enables",
        "unsupported": None,
    }
    fixed = _coerce_single_atom_dict(already_valid)
    AtomEnvelope.model_validate(fixed)
    assert fixed["relation"] == "enables"


def test_coerce_single_atom_drops_an_unrecognized_relation_object() -> None:
    """relation sometimes arrives as {"verb": ..., "action_label": ...}
    instead of a plain string literal -- no reliable mapping to coerce
    deterministically, so it's dropped (relation is optional) rather than
    guessed."""
    fixed = _coerce_single_atom_dict({
        "action": {"label": "vote", "modality": "may"},
        "condition": None,
        "relation": {"verb": "requires", "action_label": "18 or over"},
    })
    assert fixed["relation"] is None
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_returns_none_when_nothing_salvageable() -> None:
    assert _coerce_single_atom_dict({"foo": "bar", "baz": 42}) is None
    assert _coerce_single_atom_dict("not even a dict") is None


# ── coerce_atom_envelope (single-atom `coerce` callback) ───────────────────

def test_coerce_atom_envelope_rescues_a_flattened_atom() -> None:
    result = coerce_atom_envelope({"label": "vote", "modality": "may", "type": "action"})
    AtomEnvelope.model_validate(result)


def test_coerce_atom_envelope_returns_input_unchanged_when_unsalvageable() -> None:
    """Falls back to the original value (so normal schema validation still
    raises its usual error) rather than fabricating a placeholder atom."""
    raw = {"foo": "bar"}
    assert coerce_atom_envelope(raw) is raw


# ── coerce_atom_list_envelope (AtomListEnvelope `coerce` callback) ─────────

def test_coerce_atom_list_wraps_a_bare_list() -> None:
    result = coerce_atom_list_envelope([
        {"label": "vote", "modality": "may", "type": "action"},
    ])
    AtomListEnvelope.model_validate(result)
    assert len(result["atoms"]) == 1


def test_coerce_atom_list_wraps_a_single_bare_atom() -> None:
    """The whole response is one atom object, not a list of them."""
    result = coerce_atom_list_envelope({"label": "vote", "modality": "may", "type": "action"})
    AtomListEnvelope.model_validate(result)
    assert len(result["atoms"]) == 1


def test_coerce_atom_list_fixes_each_atom_in_a_real_list() -> None:
    result = coerce_atom_list_envelope({
        "atoms": [
            {"label": "18 or over", "polarity": "positive", "type": "condition"},
            {"label": "vote", "modality": "may", "type": "action"},
        ],
    })
    validated = AtomListEnvelope.model_validate(result)
    assert len(validated.atoms) == 2


def test_coerce_atom_list_preserves_a_legitimately_empty_list() -> None:
    """A span that legitimately has zero clauses (e.g. a heading) must
    still validate as {"atoms": []}, not be treated as a failure."""
    result = coerce_atom_list_envelope({"atoms": []})
    assert result == {"atoms": []}
    AtomListEnvelope.model_validate(result)


def test_coerce_atom_list_returns_input_unchanged_when_top_level_unrecognizable() -> None:
    raw = {"totally": "unrelated"}
    assert coerce_atom_list_envelope(raw) is raw


def test_coerce_atom_list_returns_input_unchanged_when_every_atom_is_unsalvageable() -> None:
    """Regression guard: a non-empty atoms list that coerces down to
    nothing must NOT silently become a valid, empty AtomListEnvelope --
    that would look identical to a span that legitimately had none.
    Instead the original value comes back unchanged so real validation
    (and from there, a repair path) still fires."""
    raw = {"atoms": [{"foo": "bar", "baz": 42}]}
    assert coerce_atom_list_envelope(raw) is raw
    with pytest.raises(Exception):  # noqa: B017 -- just needs to still fail
        AtomListEnvelope.model_validate(raw)


# ── Wiring: the coerce callables actually reach provider.generate() ────────

class _CapturingProvider:
    provider_name = "capture"
    model_name = "capture-v1"

    def __init__(
        self, *, list_response: AtomListEnvelope | None = None,
        atom_response: AtomEnvelope | None = None,
    ) -> None:
        self._list_response = list_response
        self._atom_response = atom_response
        self.coerce_seen: list[Any] = []
        self.schemas_seen: list[type] = []

    def generate(
        self, *, schema, system_prompt, payload, max_output_tokens, coerce=None,
    ) -> ProviderResult[Any]:
        del system_prompt, payload, max_output_tokens
        self.coerce_seen.append(coerce)
        self.schemas_seen.append(schema)
        # propose_via_discourse calls generate() once per clause, so a
        # fixed canned response (reused for every call) rather than a
        # pop-once list -- the wiring tests below only care that `coerce`
        # was passed on every call, not about the composed result.
        parsed = self._list_response if schema is AtomListEnvelope else self._atom_response
        return ProviderResult(parsed=parsed, provider=self.provider_name, model_name=self.model_name)


def _one_clause_document():
    return normalize_document(
        "If you are 18 or over, you may vote.", source_name="test.md",
    )


def test_propose_via_car_monolithic_passes_the_list_coerce_callback() -> None:
    doc = _one_clause_document()
    span_id = doc.spans[0].span_id
    provider = _CapturingProvider(
        list_response=AtomListEnvelope(atoms=[AtomEnvelope(
            kind="mixed",
            condition={"label": "18 or over", "polarity": "positive"},
            action={"label": "vote", "modality": "may"},
            relation="enables",
        )]),
    )
    service = PolicyUnitFormalizationService(provider)
    service.propose_via_car_monolithic(
        document=doc, span_ids=[span_id], proposal_id="p", proposer_id="tester",
    )
    assert provider.schemas_seen == [AtomListEnvelope]
    assert provider.coerce_seen == [coerce_atom_list_envelope]


def test_propose_via_discourse_passes_the_single_atom_coerce_callback() -> None:
    doc = _one_clause_document()
    span_id = doc.spans[0].span_id
    provider = _CapturingProvider(
        atom_response=AtomEnvelope(
            kind="mixed",
            condition={"label": "18 or over", "polarity": "positive"},
            action={"label": "vote", "modality": "may"},
        ),
    )
    service = PolicyUnitFormalizationService(provider)
    service.propose_via_discourse(
        document=doc, span_ids=[span_id], proposal_id="p", proposer_id="tester",
    )
    assert AtomEnvelope in provider.schemas_seen
    assert provider.coerce_seen  # at least one call was made
    assert all(c == coerce_atom_envelope for c in provider.coerce_seen)
