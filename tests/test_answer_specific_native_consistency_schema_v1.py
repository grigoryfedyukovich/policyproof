"""Schema presentation exposes the native same-fact caveat consistency guard."""

import copy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_native_consistency_schema_v1 as S


def _schema():
    return {
        "type": "object",
        "properties": {
            "fact_assessments": {
                "type": "object",
                "properties": {
                    "a000": {
                        "type": "object",
                        "properties": {
                            "effect": {
                                "enum": [
                                    "answer_changes",
                                    "procedure_only",
                                    "outcome_only",
                                    "answer_invariant",
                                    "unresolved",
                                ]
                            }
                        },
                        "required": ["effect"],
                    }
                },
                "required": ["a000"],
            },
            "source_caveat_assessments": {
                "type": "object",
                "properties": {
                    "a000": {
                        "type": "object",
                        "properties": {
                            "role": {
                                "enum": [
                                    "explicit_prerequisite",
                                    "explicit_exception",
                                    "explicit_scope_restriction",
                                    "contextual_procedural_note",
                                    "unresolved_source_role",
                                ]
                            }
                        },
                        "required": ["role"],
                    }
                },
                "required": ["a000"],
            },
        },
        "required": ["fact_assessments", "source_caveat_assessments"],
    }


def _reply(*, role, effect):
    return {
        "fact_assessments": {"a000": {"effect": effect}},
        "source_caveat_assessments": {"a000": {"role": role}},
    }


@pytest.mark.parametrize("effect", ["answer_changes", "unresolved"])
def test_contextual_role_rejects_the_observed_native_contract_conflicts(effect):
    schema = S.bind_same_fact_role_effect(_schema(), fact_ids=["a000"])
    errors = list(
        Draft202012Validator(schema).iter_errors(
            _reply(role="contextual_procedural_note", effect=effect)
        )
    )
    assert errors


@pytest.mark.parametrize("effect", ["procedure_only", "outcome_only", "answer_invariant"])
def test_contextual_role_keeps_coherent_non_substantive_effects_representable(effect):
    schema = S.bind_same_fact_role_effect(_schema(), fact_ids=["a000"])
    Draft202012Validator(schema).validate(_reply(role="contextual_procedural_note", effect=effect))


def test_substantive_and_unresolved_source_roles_keep_their_existing_effect_space():
    schema = S.bind_same_fact_role_effect(_schema(), fact_ids=["a000"])
    Draft202012Validator(schema).validate(
        _reply(role="explicit_prerequisite", effect="answer_changes")
    )
    Draft202012Validator(schema).validate(
        _reply(role="unresolved_source_role", effect="unresolved")
    )


def test_profile_is_presentation_only_and_fails_closed_on_foreign_fact_identity():
    source = _schema()
    before = copy.deepcopy(source)
    S.bind_same_fact_role_effect(source, fact_ids=["a000"])
    assert source == before
    with pytest.raises(ValueError, match="schema-owned"):
        S.bind_same_fact_role_effect(source, fact_ids=["a999"])


def test_no_caveat_notices_need_no_cross_fact_constraints():
    source = _schema()
    for name in ["fact_assessments", "source_caveat_assessments"]:
        source["properties"][name].update(properties={}, required=[])
    before = copy.deepcopy(source)
    result = S.bind_same_fact_role_effect(source, fact_ids=[])
    Draft202012Validator(result).validate({"fact_assessments": {}, "source_caveat_assessments": {}})
    assert source == before
    assert "allOf" not in result


@pytest.mark.parametrize("malformed", [{}, {"not": {}}, None, "invalid"])
def test_malformed_existing_allof_is_rejected_instead_of_discarded(malformed):
    source = _schema()
    source["allOf"] = malformed
    with pytest.raises(ValueError, match="malformed root allOf"):
        S.bind_same_fact_role_effect(source, fact_ids=["a000"])
