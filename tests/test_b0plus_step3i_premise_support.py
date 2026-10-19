"""Step 3I: Boolean validity, countermodels and strict non-release invariants."""

import copy

from bench.b0plus_step3i_premise_support import (
    antecedent_for_rule, analyze_dossier, entails_boolean,
)


def ref(x):
    return {"op": "ref", "symbol_id": x}


def conj(*args):
    return {"op": "and", "args": list(args)}


def test_conditional_rule_requires_every_relevant_scenario_fact():
    result = entails_boolean(conj(ref("dormant"), ref("registered_late")),
                             conj(ref("dormant"), ref("registered_late")))
    assert result["status"] == "entailed"
    not_supported = entails_boolean(ref("dormant"), conj(ref("dormant"), ref("registered_late")))
    assert not_supported["status"] == "not_entailed"
    assert not_supported["countermodel"] == {"dormant": True, "registered_late": False}


def test_disjunction_does_not_suffice_for_one_disjunct():
    outcome = entails_boolean({"op": "or", "args": [ref("a"), ref("b")]}, ref("a"))
    assert outcome["status"] == "not_entailed"
    assert outcome["countermodel"]["a"] is False


def test_negative_evidence_and_no_closed_world_assumption():
    assert entails_boolean({"op": "not", "arg": ref("a")},
                           {"op": "not", "arg": ref("a")})["status"] == "entailed"
    assert entails_boolean({"op": "bool", "bool_value": True},
                           {"op": "not", "arg": ref("a")})["status"] == "not_entailed"


def test_exceptions_must_be_negated_and_are_not_assumed_absent():
    rule = {"assertion_antecedent": ref("a"),
            "guard": {"op": "bool", "bool_value": True},
            "exceptions": [ref("x"), ref("y")]}
    enabled = antecedent_for_rule(rule)
    assert entails_boolean(ref("a"), enabled)["status"] == "not_entailed"
    evidence = conj(ref("a"), {"op": "not", "arg": ref("x")},
                    {"op": "not", "arg": ref("y")})
    assert entails_boolean(evidence, enabled)["status"] == "entailed"


def test_inconsistent_premise_fails_closed_no_vacuous_entailment():
    contradiction = conj(ref("a"), {"op": "not", "arg": ref("a")})
    assert entails_boolean(contradiction, ref("a"))["status"] == "inconsistent_premise"


def test_non_propositional_expression_is_not_approximated():
    result = entails_boolean({"op": "eq", "left": ref("a"), "right": ref("b")}, ref("a"))
    assert result["status"] == "unsupported_logic"


def test_limited_vocabulary_fails_closed():
    premise = conj(*(ref(f"x{i}") for i in range(15)))
    assert entails_boolean(premise, ref("x0"))["status"] == "vocabulary_limit"


def test_implication_and_constant_rules_are_handled():
    antecedent = {"op": "implies", "antecedent": ref("a"), "consequent": ref("b")}
    assert entails_boolean(ref("b"), antecedent)["status"] == "entailed"
    assert entails_boolean({"op": "bool", "bool_value": True},
                           {"op": "bool", "bool_value": True})["status"] == "entailed"


def test_unbound_trace_never_claims_scenario_supported(tmp_path):
    item = tmp_path / "frozen" / "example"
    item.mkdir(parents=True)
    (item / "scenario.json").write_text('{"premise":{"op":"bool","bool_value":true}}')
    dossier = {"item": "example", "mode": "classical", "trace_consistent": False,
               "evidence_sha256": "abc", "core_witnesses": [{"rule_id": "r-1",
               "source_quote": "Cannot pay", "relationship": "potential_negative_modal_witness",
               "assertion_antecedent": {"op": "bool", "bool_value": True},
               "guard": {"op": "bool", "bool_value": True}, "exceptions": []}],
               "overlapping_fragments": []}
    result = analyze_dossier(tmp_path, dossier)
    assert result["status"] == "trace_unbound"
    assert not result["release_certified"]
    assert not result["source_applicability_certified"]
    assert result["rules"][0]["premise_check"]["status"] == "entailed"


def test_dossier_hash_changes_when_scenario_changes(tmp_path):
    item = tmp_path / "frozen" / "example"
    item.mkdir(parents=True)
    scenario = item / "scenario.json"
    scenario.write_text('{"premise":{"op":"bool","bool_value":true}}')
    doc = {"item": "example", "mode": "classical", "trace_consistent": True,
           "evidence_sha256": "abc", "core_witnesses": [{"rule_id": "r-1",
           "source_quote": "Cannot pay", "relationship": "potential_negative_modal_witness",
           "assertion_antecedent": {"op": "bool", "bool_value": True},
           "guard": {"op": "bool", "bool_value": True}, "exceptions": []}],
           "overlapping_fragments": []}
    a = analyze_dossier(tmp_path, doc)
    scenario.write_text('{"premise":{"op":"ref","symbol_id":"new"}}')
    b = analyze_dossier(tmp_path, doc)
    assert a["evidence_sha256"] != b["evidence_sha256"]
    assert b["release_certified"] is False
