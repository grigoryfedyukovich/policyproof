from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.llm.schemas import (
    AtomAction,
    AtomCondition,
    AtomEnvelope,
    AtomListEnvelope,
    ConditionExpression,
)
from app.llm.services import (
    apply_initial_car_safeguards, render_car_atom_list_json_schema,
    retain_quantitative_coverage_gaps,
)


def test_gpt7_prompt_fields_exist_in_live_atom_schema() -> None:
    assert {"condition", "action", "relation", "unsupported", "guard", "exceptions",
            "conditions", "condition_logic", "overrides", "source_quote"} <= set(AtomEnvelope.model_fields)
    assert {"label", "polarity", "group", "expression", "actor", "actor_label"} <= set(AtomCondition.model_fields)
    assert {"label", "modality", "group", "actor", "actor_label", "exclusive"} <= set(AtomAction.model_fields)
    assert {"op", "label", "bool_value", "arg", "args", "antecedent", "consequent"} <= set(ConditionExpression.model_fields)



def test_offline_schema_card_is_generated_from_exact_live_schema() -> None:
    card = render_car_atom_list_json_schema()
    prefix = "OUTPUT JSON SCHEMA (generated from the live AtomListEnvelope; authoritative):\n"
    assert card.startswith(prefix)
    rendered = json.loads(card[len(prefix):])
    assert rendered == AtomListEnvelope.model_json_schema()


@pytest.mark.parametrize("op", ["and", "or"])
def test_condition_expression_rejects_empty_connectives(op: str) -> None:
    with pytest.raises(ValidationError):
        ConditionExpression.model_validate({"op": op, "args": []})


def test_condition_expression_accepts_explicit_boolean_constant() -> None:
    expr = ConditionExpression.model_validate({"op": "bool", "bool_value": True})
    assert expr.bool_value is True


def test_supported_procedure_record_validates_without_unsupported() -> None:
    atom = AtomEnvelope.model_validate({
        "kind": "procedure",
        "condition": {"label": "applicant has applied", "polarity": "positive"},
        "action": {"label": "send form C1", "modality": "must"},
        "relation": "enables",
    })
    assert atom.kind == "procedure"
    assert atom.unsupported is None


def test_structural_procedure_can_still_be_retained_as_unsupported() -> None:
    atom = AtomEnvelope.model_validate({
        "kind": "procedure",
        "unsupported": {
            "text": "Read the guidance notes before continuing.",
            "reason": "navigation only; no logical policy claim",
        },
    })
    assert atom.unsupported is not None


def test_empty_procedure_without_unsupported_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AtomEnvelope.model_validate({"kind": "procedure"})


def test_quantitative_coverage_gap_retains_omitted_deadline_and_fee() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"label": "applicant is eligible", "polarity": "positive"},
            "action": {"label": "apply to court", "modality": "may"},
            "relation": "enables",
        }]
    })
    source = (
        "An eligible applicant may apply to court. "
        "It costs £215 to apply. "
        "Within 10 days the court will send a case number."
    )
    augmented, gaps = retain_quantitative_coverage_gaps(atoms, source)
    assert len(gaps) == 2
    assert len(augmented.atoms) == 3
    texts = [a.unsupported.text for a in augmented.atoms if a.unsupported]
    assert any("£215" in text for text in texts)
    assert any("10 days" in text for text in texts)


def test_quantitative_coverage_gap_does_not_duplicate_represented_quantity() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "tell council at least 3 months before applying", "modality": "must"},
            "relation": "enables",
        }]
    })
    augmented, gaps = retain_quantitative_coverage_gaps(
        atoms, "You must tell the council at least 3 months before applying."
    )
    assert gaps == []
    assert len(augmented.atoms) == 1



def test_car_safeguard_downgrades_condition_hidden_in_action_label() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "submit request if resident", "modality": "may"},
            "relation": "enables",
        }]
    })
    checked, diagnostics = apply_initial_car_safeguards(
        atoms, "A resident may submit a request if the account is active."
    )
    assert diagnostics
    assert checked.atoms[0].unsupported is not None
    assert checked.atoms[0].action is None
    assert "condition/restriction" in checked.atoms[0].unsupported.reason


def test_car_safeguard_downgrades_descriptive_will_promoted_to_must() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "procedure",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "office send decision within 5 days", "modality": "must"},
            "relation": "enables",
        }]
    })
    checked, diagnostics = apply_initial_car_safeguards(
        atoms, "The office will send a decision within 5 days."
    )
    assert diagnostics
    assert checked.atoms[0].unsupported is not None
    assert checked.atoms[0].unsupported.text == "The office will send a decision within 5 days."
    assert "hard must" in checked.atoms[0].unsupported.reason


def test_car_safeguard_keeps_actual_obligation_even_if_sentence_mentions_will() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"label": "application accepted", "polarity": "positive"},
            "action": {"label": "send notice", "modality": "must"},
            "relation": "enables",
        }]
    })
    checked, diagnostics = apply_initial_car_safeguards(
        atoms, "When the application is accepted, the office must send notice and will keep a copy."
    )
    assert diagnostics == []
    assert checked.atoms[0].unsupported is None


def test_car_safeguard_retains_omitted_restriction_verbatim() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "claim allowance", "modality": "may"},
            "relation": "enables",
        }]
    })
    source = "You may claim the allowance. You do not qualify if the asset was already owned privately."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    unsupported = [a.unsupported for a in checked.atoms if a.unsupported is not None]
    assert any("already owned privately" in u.text for u in unsupported)
    assert any(d["type"] == "retained_restriction" for d in diagnostics)


def test_car_safeguard_does_not_duplicate_represented_exception() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "claim allowance", "modality": "may"},
            "relation": "enables",
            "exceptions": [{"label": "asset already owned privately", "polarity": "positive"}],
        }]
    })
    source = "You may claim the allowance unless the asset was already owned privately."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics == []
    assert len(checked.atoms) == 1
    assert checked.atoms[0].unsupported is None


def test_car_safeguard_mixed_sentence_downgrades_descriptive_conjunct_only() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "keep a copy", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "The office must send notice and will keep a copy."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None
    assert "descriptive" in checked.atoms[0].unsupported.reason


def test_car_safeguard_mixed_sentence_keeps_hard_obligation_conjunct() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "send notice", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "The office must send notice and will keep a copy."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics == []
    assert checked.atoms[0].unsupported is None


def test_car_safeguard_future_obligation_phrase_remains_must() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "submit annual return", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "From next year, operators will be required to submit an annual return."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics == []
    assert checked.atoms[0].unsupported is None


def test_car_safeguard_usual_duration_promoted_to_must_is_rejected() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "procedure",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "review application in three weeks", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "The review normally takes three weeks."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None


def test_car_safeguard_advisory_should_promoted_to_must_is_rejected() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "procedure",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "receive reply in two days", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "You should receive a reply in two days."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None


def test_car_safeguard_keeps_must_normally_obligation_with_exceptions() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "You normally have been vaccinated before your 18th birthday",
                "modality": "must",
            },
            "relation": "enables",
            "exceptions": [
                {
                    "expression": {
                        "op": "fact",
                        "label": "the vaccination was against coronavirus (COVID-19)",
                    }
                }
            ],
        }]
    })
    source = (
        "You must normally have been vaccinated before your 18th birthday, unless "
        "the vaccination was against coronavirus (COVID-19)."
    )
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics == []
    assert checked.atoms[0].unsupported is None
    assert checked.atoms[0].action is not None
    assert checked.atoms[0].action.modality == "must"
    dumped = checked.atoms[0].model_dump(mode="json", exclude_none=True)
    assert "coronavirus (COVID-19)" in str(dumped)


def test_car_safeguard_keeps_normally_must_obligation() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "procedure",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "submit the form", "modality": "must"},
            "relation": "enables",
        }]
    })
    checked, diagnostics = apply_initial_car_safeguards(
        atoms, "Applicants normally must submit the form by Friday."
    )
    assert diagnostics == []
    assert checked.atoms[0].unsupported is None


def test_car_safeguard_does_not_let_distant_must_override_normally_descriptive_conjunct() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "procedure",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "review takes three weeks", "modality": "must"},
            "relation": "enables",
        }]
    })
    source = "The office must acknowledge receipt, and the review normally takes three weeks."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None


def test_car_safeguard_preserves_exception_fact_for_phase2_vocabulary() -> None:
    from app.llm.services import atom_to_answer_dict
    from app.policy_builder.relation_rules import compose_envelope_from_atoms

    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "You normally have been vaccinated before your 18th birthday",
                "modality": "must",
            },
            "relation": "enables",
            "exceptions": [
                {
                    "expression": {
                        "op": "fact",
                        "label": "the vaccination was against coronavirus (COVID-19)",
                    }
                }
            ],
        }]
    })
    source = (
        "You must normally have been vaccinated before your 18th birthday, unless "
        "the vaccination was against coronavirus (COVID-19)."
    )
    checked, _ = apply_initial_car_safeguards(atoms, source)
    envelope = compose_envelope_from_atoms(
        [atom_to_answer_dict(atom) for atom in checked.atoms],
        proposal_id="p",
        document_id="d",
        span_id="s",
    )
    declaration_ids = {d.get("symbol_id") for d in envelope["declarations"]}
    assert "has_the_vaccination_was_against_coronavirus_covid_19" in declaration_ids
    assert any(
        "has_the_vaccination_was_against_coronavirus_covid_19" in json.dumps(rule)
        for rule in envelope["rules"]
    )


def test_car_safeguard_downgrades_embedded_only_clause_in_action_label() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "hand over management of the account - only the Court can appoint a new deputy",
                "modality": "may",
            },
            "relation": "enables",
        }]
    })
    source = "You can hand over management of the account, but only the Court can appoint a new deputy."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None
    assert "condition/restriction" in checked.atoms[0].unsupported.reason


def test_car_safeguard_downgrades_apart_from_qualifier_in_action_label() -> None:
    atoms = AtomListEnvelope.model_validate({
        "atoms": [{
            "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "claim AIA on these items apart from cars", "modality": "may"},
            "relation": "enables",
        }]
    })
    source = "You can claim AIA on these items apart from cars."
    checked, diagnostics = apply_initial_car_safeguards(atoms, source)
    assert diagnostics
    assert checked.atoms[0].unsupported is not None


def test_b0plus_prompt_and_repair_contract_actor_fields_are_aligned() -> None:
    from app.llm.services import CAR_LIST_PROMPT, CAR_LIST_REPAIR_PROMPT

    for prompt in (CAR_LIST_PROMPT, CAR_LIST_REPAIR_PROMPT):
        assert 'actor="other"' in prompt
        assert "actor_label" in prompt
        assert "never at the atom top level" in prompt
        assert "exclusive" in prompt


def test_b0plus_coercion_preserves_unlisted_roles_as_other() -> None:
    from app.llm.services import _coerce_single_atom_dict

    fixed = _coerce_single_atom_dict({
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "pay duty", "modality": "must", "actor": "customer"},
        "relation": "enables",
    })
    assert fixed["action"]["actor"] == "other"
    assert fixed["action"]["actor_label"] == "customer"
