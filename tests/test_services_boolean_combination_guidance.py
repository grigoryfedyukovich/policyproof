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


def test_car_prompt_is_concise_but_preserves_core_contract() -> None:
    assert 'AtomListEnvelope JSON object' in CAR_LIST_PROMPT
    assert 'Keep the first pass simple and source-faithful' in CAR_LIST_PROMPT
    assert 'no scenario, question, answer, or desired verdict' in CAR_LIST_PROMPT
    assert 'no missing governing condition' in CAR_LIST_PROMPT


def test_car_prompt_calibrates_unsupported_as_last_resort() -> None:
    assert 'Do not use unsupported as' in CAR_LIST_PROMPT
    assert 'difficult but representable rule' in CAR_LIST_PROMPT


def test_car_prompt_preserves_inherited_scope_without_long_examples() -> None:
    assert 'inherited list/heading scope' in CAR_LIST_PROMPT
    assert 'Do not turn a list item into an unconditional rule' in CAR_LIST_PROMPT


def test_car_prompt_requires_quantitative_and_response_time_coverage() -> None:
    assert 'Amounts, dates, deadlines, durations, waiting periods, and response times' in CAR_LIST_PROMPT
    assert 'retain' in CAR_LIST_PROMPT and 'unsupported rather than silently dropping them' in CAR_LIST_PROMPT


def test_car_prompt_distinguishes_policy_eligibility_from_epistemic_speculation() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'may be eligible' in prompt
    assert 'may be able to' in prompt
    assert 'could get' in prompt
    # Step 3C tightened tentative eligibility: it must not be promoted to a
    # definite permission without an independent source-backed grant.
    assert 'is not itself a definite grant' in prompt
    assert 'Preserve it as unsupported' in prompt
    assert 'unless another source-backed definite clause establishes the permission' in prompt
    assert 'necessary condition for X' in prompt


def test_car_prompt_preserves_boolean_scope() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'Preserve Boolean AND/OR/not structure' in prompt
    assert 'Do not split AND+enables' in prompt
    assert 'OR+necessary' in prompt


def test_car_prompt_forbids_hiding_conditions_inside_action_labels() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'Put conditions in condition/guard/exceptions, never inside the action label' in prompt
    assert 'no hidden' in prompt


def test_car_prompt_treats_eligibility_must_as_condition() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'must hold to qualify' in prompt
    assert 'necessary condition for X' in prompt
    assert 'not automatically' in prompt


def test_car_prompt_ignores_navigation_meta_prose() -> None:
    prompt = CAR_LIST_PROMPT
    assert 'Ignore navigation and clearly non-policy boilerplate' in prompt



def test_car_prompt_has_progressive_scope_force_and_coverage_safeguards() -> None:
    prompt = CAR_LIST_PROMPT
    assert "EVERY applicability condition" in prompt
    assert 'descriptive "will ..."' in prompt
    assert "Never upgrade descriptive force" in prompt
    assert "Restrictions and exceptions are coverage-bearing" in prompt
    assert "retained verbatim as unsupported" in prompt
