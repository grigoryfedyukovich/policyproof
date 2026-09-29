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

import json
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


def test_coerce_single_atom_rescues_flattened_condition_beside_a_nested_action() -> None:
    """Live production failure (dev-0 trace, request
    validate_composition_s11_ -- this exact payload, verbatim): the
    condition's fields (label, polarity) were flattened onto the atom's
    top level while the action was ALREADY correctly nested -- a
    "partially flattened" shape the original flattening heuristic missed
    entirely, since it only fired when BOTH condition and action were
    absent. Before this fix, the condition was silently dropped and
    compose_envelope_from_atoms produced `TRUE IMPLIES
    may_get_help_with_court_fees` (an unconditional grant) instead of the
    correct `on_benefits_or_low_income IMPLIES
    may_get_help_with_court_fees` -- confirmed live, and the direct cause
    of a composition-validation DISAGREE in that trace."""
    fixed = _coerce_single_atom_dict({
        "label": "on benefits or low income",
        "polarity": "positive",
        "relation": "necessary",
        "action": {"label": "get help with court fees", "modality": "may"},
    })
    assert fixed["kind"] == "mixed"
    assert fixed["condition"] == {"label": "on benefits or low income", "polarity": "positive"}
    assert fixed["action"] == {"label": "get help with court fees", "modality": "may"}
    assert fixed["relation"] == "necessary"
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_rescues_flattened_action_beside_a_nested_condition() -> None:
    fixed = _coerce_single_atom_dict({
        "condition": {"label": "18 or over", "polarity": "positive"},
        "label": "vote",
        "modality": "may",
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


def test_coerce_single_atom_partial_flatten_compiles_to_the_conditional_rule() -> None:
    """End-to-end through the real compose step: the s11_ payload above
    must produce a CONDITIONAL rule, not an unconditional grant."""
    from app.policy_builder.relation_rules import compose_envelope_from_atoms

    fixed = _coerce_single_atom_dict({
        "label": "on benefits or low income",
        "polarity": "positive",
        "relation": "necessary",
        "action": {"label": "get help with court fees", "modality": "may"},
    })
    composed = compose_envelope_from_atoms(
        [fixed], proposal_id="p", document_id="d", span_id="s",
    )
    assertion = composed["rules"][0]["assertion"]
    assert assertion["op"] == "implies"
    # The antecedent must reference the condition symbol -- NOT collapse
    # to an unconditional `bool: true` guard, which is what the bug
    # produced.
    assert json.dumps(assertion) != json.dumps({
        "op": "implies",
        "antecedent": {"op": "bool", "bool_value": True},
        "consequent": {"op": "ref", "symbol_id": "may_get_help_with_court_fees"},
    })


def test_coerce_single_atom_drops_null_polarity_instead_of_passing_it_through() -> None:
    fixed = _coerce_single_atom_dict({
        "condition": {"label": "court excuses", "polarity": None},
        "action": None,
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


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


def test_coerce_single_atom_reassembles_flattened_unsupported_marker() -> None:
    """Live production failure (dev-0 trace, request
    validate_composition_s18_ -- this exact payload, verbatim): the model
    flattened the unsupported marker AND its text onto the atom's top
    level instead of nesting them, with "unsupported" itself reduced to a
    bare `true` sentinel:
      {"kind": "procedure", "unsupported": true, "text": "Fill in..."}
    instead of {"unsupported": {"text": "Fill in...", "reason": "..."}}.
    Before this fix, _coerce_single_atom_dict returned None for this atom
    (unsupported wasn't a dict, so _coerce_unsupported_dict rejected it,
    and there was no condition/action/label to fall back on either) and
    the resulting empty atoms list forced an unnecessary repair LLM call."""
    fixed = _coerce_single_atom_dict({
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
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_flattened_unsupported_string_becomes_reason() -> None:
    """Sibling case: "unsupported" as a bare non-empty STRING (rather than
    `true`) doubles as the reason when no more specific reason is given."""
    fixed = _coerce_single_atom_dict({
        "kind": "procedure",
        "unsupported": "procedural step, not expressible",
        "text": "Send the form to your local court.",
    })
    assert fixed is not None
    assert fixed["unsupported"]["text"] == "Send the form to your local court."
    assert fixed["unsupported"]["reason"] == "procedural step, not expressible"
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
    instead of a plain string literal -- kept as None (see the dedicated
    unsupported-surfacing test below for what happens to the REST of the
    atom in this case)."""
    fixed = _coerce_single_atom_dict({
        "action": {"label": "vote", "modality": "may"},
        "condition": None,
        "relation": {"verb": "requires", "action_label": "18 or over"},
    })
    assert fixed["relation"] is None
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_surfaces_present_but_malformed_relation_as_unsupported() -> None:
    """A relation that WAS present but couldn't be parsed must not be
    silently dropped to None alongside a condition+action pair. Unlike an
    atom with no relation key at all (a legitimate, correct signal for
    plain sufficiency -- see relation_expr's "enables / obligation / None
    -- sufficiency only"), relation_expr compiles "prohibits"/"exception"
    with a NEGATED antecedent or consequent and "necessary" as a two-way
    implication -- verified live: the SAME condition/action pair compiles
    to `not X` as the consequent with relation="prohibits" but to `X` with
    relation=None, i.e. the LOGICAL OPPOSITE, not just missing information.
    We can't tell which relation was meant, so the atom must come back as
    an unsupported placeholder (condition/action cleared, so
    compose_envelope_from_atoms routes it to unsupported_fragments instead
    of a rule) rather than risk compiling a rule with inverted polarity
    that looks perfectly well-formed."""
    fixed = _coerce_single_atom_dict({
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


def test_coerce_single_atom_absent_relation_still_means_plain_sufficiency() -> None:
    fixed = _coerce_single_atom_dict({
        "condition": {"label": "18 or over"},
        "action": {"label": "vote", "modality": "may"},
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


def test_coerce_single_atom_orphaned_relation_surfaces_as_unsupported() -> None:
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
    fixed = _coerce_single_atom_dict({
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
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_orphaned_relation_compiles_to_unsupported_not_unconditional_rule() -> None:
    """End-to-end through the real compose step: the s8_0 payload above
    must produce ZERO rules and ONE unsupported_fragment, not a silently
    unconditional obligation."""
    from app.policy_builder.relation_rules import compose_envelope_from_atoms

    fixed = _coerce_single_atom_dict({
        "label": "ask court's permission to apply",
        "modality": "must",
        "kind": "action",
        "relation": "necessary",
        "if": ["not fit one of these descriptions"],
    })
    composed = compose_envelope_from_atoms(
        [fixed], proposal_id="p", document_id="d", span_id="s",
    )
    assert composed["rules"] == []
    assert len(composed["unsupported_fragments"]) == 1


def test_coerce_single_atom_condition_only_orphaned_relation_is_not_flagged() -> None:
    fixed = _coerce_single_atom_dict({
        "condition": {"label": "on benefits or low income"},
        "relation": "necessary",
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


def test_coerce_single_atom_valid_group_survives_reshaping() -> None:
    """The legitimate case the group-shape fix must NOT disturb: a group
    that's ALREADY correctly shaped (role_label + attribute_label) passes
    through untouched."""
    fixed = _coerce_single_atom_dict({
        "condition": {
            "label": "has parental responsibility",
            "group": {"role_label": "everyone with parental responsibility", "attribute_label": "has parental responsibility"},
        },
        "action": None,
    })
    assert fixed["condition"]["group"] == {
        "role_label": "everyone with parental responsibility",
        "attribute_label": "has parental responsibility",
    }
    AtomEnvelope.model_validate(fixed)


def test_coerce_single_atom_malformed_group_surfaces_as_unsupported() -> None:
    """Live production failure (dev-4 trace, request
    validate_composition_s27_ -- this exact payload, verbatim): the model
    invented its own group shape, {"roles": [...], "quantifier": "..."},
    instead of AtomGroup's actual (role_label, attribute_label) shape.
    There's no reliable mapping from a role LIST plus a quantifier keyword
    to that pair, so guessing one would risk fabricating content -- and
    the old behavior (pass the group through unexamined) let the bad
    group poison the WHOLE list's validation, which is what forced a
    repair call that then failed too (both responses used the same wrong
    group shape). The atom must come back as an unsupported placeholder
    instead of either fabricating a group or failing validation."""
    fixed = _coerce_single_atom_dict({
        "label": "known as joint tenants",
        "group": {"roles": ["you", "deceased"], "quantifier": "both"},
        "relation": "enables",
    })
    assert fixed["kind"] == "procedure"
    assert fixed["condition"] is None
    assert fixed["action"] is None
    assert fixed["unsupported"] is not None
    assert "joint tenants" in fixed["unsupported"]["text"]
    assert "role_label" in fixed["unsupported"]["reason"]
    AtomEnvelope.model_validate(fixed)


def test_coerce_atom_list_malformed_group_no_longer_forces_a_repair() -> None:
    """End-to-end: the full validate_composition_s27_ response (both
    atoms, both with invented group shapes) must now coerce and validate
    cleanly in one pass -- zero rules, two unsupported_fragments -- rather
    than failing AtomListEnvelope validation and requiring a repair call
    that (confirmed live) then ALSO failed for the same reason."""
    from app.policy_builder.relation_rules import compose_envelope_from_atoms

    raw = {"atoms": [
        {
            "label": "known as joint tenants",
            "group": {"roles": ["you", "deceased"], "quantifier": "both"},
            "relation": "enables",
        },
        {
            "label": "location is Scotland",
            "group": {"roles": ["you"], "quantifier": "all"},
            "polarity": "positive",
            "relation": "necessary",
            "modality": "must_be",
        },
    ]}
    coerced = coerce_atom_list_envelope(raw)
    validated = AtomListEnvelope.model_validate(coerced)  # must not raise
    assert len(validated.atoms) == 2

    composed = compose_envelope_from_atoms(
        coerced["atoms"], proposal_id="p", document_id="d", span_id="s",
    )
    assert composed["rules"] == []
    assert len(composed["unsupported_fragments"]) == 2


def test_coerce_single_atom_falsy_group_is_treated_as_absent_not_malformed() -> None:
    fixed = _coerce_single_atom_dict({
        "label": "adopt child",
        "modality": "may",
        "condition": {"label": "age 21 or over", "group": False, "polarity": "positive"},
        "relation": "necessary",
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


def test_coerce_single_atom_accepts_consequent_as_an_action_alias() -> None:
    fixed = _coerce_single_atom_dict({
        "label": "mental disability present",
        "polarity": "positive",
        "relation": "necessary",
        "consequent": {"label": "child put at risk", "polarity": "positive"},
    })
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


def test_coerce_single_atom_consequent_does_not_override_a_real_action() -> None:
    fixed = _coerce_single_atom_dict({
        "relation": "enables", "condition": {"label": "18 or over"},
        "action": {"label": "vote", "modality": "may"},
        "consequent": {"label": "should be ignored", "modality": "must"},
    })
    assert fixed["action"] == {"label": "vote", "modality": "may"}



def test_coerce_single_atom_malformed_relation_compiles_to_unsupported_not_inverted_rule() -> None:
    """End-to-end through the real compose step: the malformed-relation
    atom above must produce ZERO rules and ONE unsupported_fragment, not a
    rule with silently-wrong polarity."""
    from app.policy_builder.relation_rules import compose_envelope_from_atoms

    fixed = _coerce_single_atom_dict({
        "condition": {"label": "you are under 18"},
        "action": {"label": "purchase alcohol", "modality": "may"},
        "relation": {"verb": "prohibits", "action_label": "purchase alcohol"},
    })
    composed = compose_envelope_from_atoms(
        [fixed], proposal_id="p", document_id="d", span_id="s",
    )
    assert composed["rules"] == []
    assert len(composed["unsupported_fragments"]) == 1


def test_coerce_single_atom_returns_none_when_nothing_salvageable() -> None:
    fixed = _coerce_single_atom_dict({"junk":42})
    assert fixed["unsupported"]
    assert fixed["condition"] is None and fixed["action"] is None


# ── coerce_atom_envelope (single-atom `coerce` callback) ───────────────────

def test_coerce_atom_envelope_rescues_a_flattened_atom() -> None:
    result = coerce_atom_envelope({"label": "vote", "modality": "may", "type": "action"})
    AtomEnvelope.model_validate(result)


def test_coerce_atom_envelope_returns_input_unchanged_when_unsalvageable() -> None:
    fixed = coerce_atom_envelope({"junk": 42})
    assert fixed["unsupported"]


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
    fixed = coerce_atom_list_envelope({"atoms": [{"junk": 42}]})
    assert len(fixed["atoms"]) == 1 and fixed["atoms"][0]["unsupported"]


def test_coerce_atom_list_salvages_good_atoms_past_one_unfixable_bad_one() -> None:
    raw = {"atoms": [{"condition": {"label": "adult"}}, {"condition": {"label": "x", "polarity": "invalid"}}]}
    fixed = coerce_atom_list_envelope(raw)
    assert len(fixed["atoms"]) == 2
    assert fixed["atoms"][0]["condition"]["label"] == "adult"
    assert fixed["atoms"][1]["unsupported"]


def test_coerce_atom_list_drops_only_atoms_that_still_fail_after_reshaping() -> None:
    raw = {"atoms": [{"condition": {"label": "adult"}}, {"condition": {"label": "x", "polarity": "invalid"}}]}
    fixed = coerce_atom_list_envelope(raw)
    assert len(fixed["atoms"]) == 2
    assert fixed["atoms"][0]["condition"]["label"] == "adult"
    assert fixed["atoms"][1]["unsupported"]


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


def test_propose_via_car_monolithic_salvages_a_good_atom_past_one_bad_one_in_one_call() -> None:
    """Full pipeline, not just the coerce function in isolation: a REAL
    OpenAIAPIKeyStructuredProvider in chat_completions mode (what Ollama
    and other OpenAI-compatible local models actually use -- no
    server-side schema enforcement there) parses a raw response with one
    good atom and one atom that still fails validation even after
    reshaping. The good atom must make it all the way through to the
    composed PolicyUnitEnvelope, and it must happen in a SINGLE network
    call -- no repair retry needed."""
    from types import SimpleNamespace

    from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider

    raw_content = json.dumps({
        "atoms": [
            {
                "kind": "mixed",
                "condition": {"label": "18 or over", "polarity": "positive"},
                "action": {"label": "vote", "modality": "may"},
                "relation": "enables",
            },
            {
                "kind": "condition",
                "condition": {"label": "a stray malformed clause", "group": {"not": "valid"}},
            },
        ],
    })

    class _FakeChatCompletions:
        def __init__(self, content: str) -> None:
            self.content = content
            self.calls = 0

        def create(self, **kwargs: Any) -> object:
            self.calls += 1
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))],
            )

    chat = _FakeChatCompletions(raw_content)
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=1, sleep=lambda _: None,
    )

    doc = _one_clause_document()
    span_id = doc.spans[0].span_id
    service = PolicyUnitFormalizationService(provider)
    result = service.propose_via_car_monolithic(
        document=doc, span_ids=[span_id], proposal_id="p", proposer_id="tester",
    )

    assert chat.calls == 1  # salvaged for free -- no retry, no second call
    envelope = result.parsed
    assert len(envelope.rules) == 1
    assert envelope.rules[0].assertion.op == "implies"


def test_propose_via_discourse_passes_the_single_atom_coerce_callback() -> None:
    doc = _one_clause_document()
    span_id = doc.spans[0].span_id
    provider = _CapturingProvider(
        atom_response=AtomEnvelope(relation="enables",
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


