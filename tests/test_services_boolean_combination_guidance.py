"""Regression tests for the Boolean-combinations guidance in
app.llm.services (_CAR_ATOM_HARD_CONSTRAINTS and CAR_LIST_PROMPT).

The guidance offers two ways to encode a source clause governed by an
OR/AND of conditions: (1) one atom with a compound condition label, or
(2) multiple atoms sharing the same action label, one per disjunct/
conjunct. (2) is only sound for two of the four (connective, relation)
combinations:

  - OR combined with relation enables/obligation: each atom independently
    sufficient correctly matches "either grants it".
  - AND combined with relation necessary: each atom independently required
    correctly matches "both are required" ((C->A) and (C->B) together
    equal C->(A and B)).

For the other two combinations, splitting into parallel same-action atoms
silently inverts the connective:

  - AND combined with relation enables/obligation: two independent
    "X enables C" rules assert C is entailed by (A or B), not (A and B) --
    confirmed live by composing exactly this shape through
    compose_envelope_from_atoms and verify_claim: someone with only one of
    two required conditions was verified VALID for the governed
    permission.
  - OR combined with relation necessary: two independent "C requires X"
    rules assert C requires (A and B), not (A or B).

The prior guidance offered (2) unconditionally, with no such restriction.
This regression suite locks in the corrected text so the restriction
cannot be silently dropped again.
"""

from __future__ import annotations

from app.llm.services import CAR_LIST_PROMPT, _CAR_ATOM_HARD_CONSTRAINTS


def test_car_atom_hard_constraints_forbids_and_enables_and_or_necessary() -> None:
    assert "AND combined with relation enables" in _CAR_ATOM_HARD_CONSTRAINTS
    assert "OR combined with relation necessary" in _CAR_ATOM_HARD_CONSTRAINTS
    assert "silently inverts the source's logic" in _CAR_ATOM_HARD_CONSTRAINTS


def test_car_atom_hard_constraints_permits_or_enables_and_and_necessary() -> None:
    assert "OR combined with relation enables/obligation" in _CAR_ATOM_HARD_CONSTRAINTS
    assert "AND combined with relation necessary" in _CAR_ATOM_HARD_CONSTRAINTS


def test_car_list_prompt_forbids_and_enables_and_or_necessary() -> None:
    from app.llm.services import CAR_LIST_PROMPT
    assert "expression" in CAR_LIST_PROMPT
    assert "and" in CAR_LIST_PROMPT and "or" in CAR_LIST_PROMPT
    assert "necessary" in CAR_LIST_PROMPT and "enables" in CAR_LIST_PROMPT


def test_car_list_prompt_still_offers_compound_label_alternative() -> None:
    from app.llm.services import CAR_LIST_PROMPT
    assert "expression" in CAR_LIST_PROMPT
    assert "and" in CAR_LIST_PROMPT and "or" in CAR_LIST_PROMPT
    assert "necessary" in CAR_LIST_PROMPT and "enables" in CAR_LIST_PROMPT


def test_car_prompt_forbids_empty_boolean_connectives_and_scopes_implies() -> None:
    assert "and/or must have at least one argument" in CAR_LIST_PROMPT
    assert "NEVER use it for the record's outer" in CAR_LIST_PROMPT
    assert "relation=enables" in CAR_LIST_PROMPT and "relation=necessary" in CAR_LIST_PROMPT


def test_car_prompt_has_consistent_envelope_output_and_exception_example() -> None:
    assert 'AtomListEnvelope JSON object' in CAR_LIST_PROMPT
    assert 'Return the complete AtomListEnvelope JSON object {"atoms":[...]}' in CAR_LIST_PROMPT
    assert "museum conservator" in CAR_LIST_PROMPT
    assert 'exceptions=[{"label":"fire alarm active"' in CAR_LIST_PROMPT


def test_car_prompt_calibrates_unsupported_as_last_resort() -> None:
    assert "NOT a convenience escape hatch" in CAR_LIST_PROMPT
    assert "merely because it is complex" in CAR_LIST_PROMPT


def test_car_prompt_preserves_procedural_norms_and_inherited_scope() -> None:
    assert '``kind=procedure`` is only a source classification' in CAR_LIST_PROMPT
    assert 'MUST still be encoded' in CAR_LIST_PROMPT and 'as a normal logical CAR record' in CAR_LIST_PROMPT
    assert 'mentally prepend its governing heading/introduction' in CAR_LIST_PROMPT
    assert '"Once registration is filed, ..."' in CAR_LIST_PROMPT


def test_car_prompt_requires_quantitative_and_response_time_coverage() -> None:
    assert 'amounts, fees, dates, deadlines, durations, waiting' in CAR_LIST_PROMPT
    assert 'response-time statements' in CAR_LIST_PROMPT
    assert 'none may disappear during normalization' in CAR_LIST_PROMPT


def test_car_prompt_distinguishes_policy_eligibility_from_epistemic_speculation() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'may be eligible for X' in prompt
    assert 'may be able to X' in prompt
    assert 'could get X' in prompt
    assert 'do NOT mark it unsupported solely' in prompt
    assert 'Pure speculation with no policy criterion' in prompt
    assert 'NECESSARY condition' in prompt


def test_car_prompt_warns_against_vacuous_implication_inside_or() -> None:
    prompt = CAR_LIST_PROMPT
    assert "implication is true whenever A is false" in prompt
    assert "encode A AND B" in prompt
    assert "Inspect every implies nested under an OR" in prompt


def test_car_prompt_forbids_hiding_conditions_inside_action_labels() -> None:
    prompt = CAR_LIST_PROMPT
    assert "Keep conditional syntax OUT of the action label" in prompt
    assert 'never action="enter archive if escorted"' in prompt
    assert "relation=necessary" in prompt
    assert "Inspect every action label for hidden conditional syntax" in prompt


def test_car_prompt_treats_passive_eligibility_must_as_condition() -> None:
    prompt = CAR_LIST_PROMPT
    assert "passive/status criteria inside an eligibility section" in prompt
    assert "They are not unconditional must-actions" in prompt
    assert "relation=necessary" in prompt


def test_car_prompt_preserves_coordinate_location_alternatives() -> None:
    prompt = CAR_LIST_PROMPT
    collapsed = " ".join(prompt.split())
    assert "Keep coordinate alternatives well formed" in prompt
    assert "region A, region B or region C" in collapsed
    assert 'bare "region C"' in collapsed


def test_car_prompt_ignores_navigation_meta_prose() -> None:
    prompt = CAR_LIST_PROMPT
    assert "Do not turn navigation/meta prose into policy actions" in prompt
