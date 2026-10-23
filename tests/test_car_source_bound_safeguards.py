"""Source-bound checks must not borrow force from unrelated policy sentences."""
from __future__ import annotations

import pytest

from app.llm.schemas import AtomListEnvelope
from app.llm.services import apply_initial_car_safeguards


def check_atom(quote: str | None, source: str):
    atom = {
        "condition": {"label": "registration is underway"},
        "action": {"label": "send notice to other appointed reviewers", "modality": "must"},
        "relation": "enables",
    }
    if quote is not None:
        atom["source_quote"] = quote
    return apply_initial_car_safeguards(
        AtomListEnvelope.model_validate({"atoms": [atom]}), source,
    )[0].atoms[0]


@pytest.mark.parametrize("order", [False, True])
def test_quoted_list_duty_does_not_borrow_unrelated_advisory_force(order):
    quote = "any reviewers who were appointed jointly but are not applying to register"
    governing_block = "Send the notice to:\n" + quote
    advice = "You should send notice to other appointed reviewers after resigning."
    source = "\n".join([advice, governing_block] if order else [governing_block, advice])
    checked = check_atom(quote, source)
    assert checked.unsupported is None


def test_quoted_advice_still_rejects_must_despite_similar_hard_duty_elsewhere():
    quote = "You should send notice to other appointed reviewers after resigning."
    source = "You must send notice to other appointed reviewers before applying.\n" + quote
    checked = check_atom(quote, source)
    assert checked.unsupported is not None
    assert checked.unsupported.text == quote


@pytest.mark.parametrize("quote", [None, "This quote is not in the source."])
def test_missing_or_invalid_quote_keeps_legacy_force_check(quote):
    source = "You should send notice to other appointed reviewers."
    checked = check_atom(quote, source)
    assert checked.unsupported is not None
    assert checked.unsupported.text == source


def test_hidden_scope_diagnostic_retains_bound_quote():
    quote = "If trained, you may send a notice."
    raw = {"atoms": [{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "send a notice if trained", "modality": "may"},
        "relation": "enables", "source_quote": quote,
    }]}
    checked, _ = apply_initial_car_safeguards(
        AtomListEnvelope.model_validate(raw), "You must send a notice.\n" + quote,
    )
    assert checked.atoms[0].unsupported is not None
    assert checked.atoms[0].unsupported.text == quote
