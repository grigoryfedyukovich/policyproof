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
    render_car_atom_list_json_schema, retain_quantitative_coverage_gaps,
)


def test_gpt7_prompt_fields_exist_in_live_atom_schema() -> None:
    assert {"condition", "action", "relation", "unsupported", "guard", "exceptions"} <= set(AtomEnvelope.model_fields)
    assert {"label", "polarity", "group", "expression"} <= set(AtomCondition.model_fields)
    assert {"label", "modality", "group"} <= set(AtomAction.model_fields)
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
