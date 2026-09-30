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
from app.llm.services import render_car_atom_list_json_schema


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
