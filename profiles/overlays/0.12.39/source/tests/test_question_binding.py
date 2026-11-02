"""Synthetic semantic controls, with no benchmark IDs or evaluator fixtures."""

import copy

import pytest
from app.translation.question_binding import QuestionBindingReply, execute_bindings


def ref(sid):
    return {"op": "ref", "symbol_id": sid}


def not_(x):
    return {"op": "not", "arg": x}


def number(value):
    return {"op": "int", "int_value": value}


def cite(text):
    return {"start": 0, "end": len(text), "quote": text}


def meaning(action="owe", obj="levy", modality="obligation", actor="member"):
    return {
        "actor": actor,
        "action": action,
        "object": obj,
        "modality": modality,
        "stage": "current duty",
        "time": "current period",
        "scope": ["members"],
    }


def declaration(sid, role="decision", sort="Bool", unit=None):
    result = {"symbol_id": sid, "sort": sort, "role": role, "description": sid.replace("_", " ")}
    if unit is not None:
        result["unit"] = unit
    return result


def fixture():
    text = "Members owe no levy."
    question = "Does the member owe the levy?"
    program = {
        "declarations": [declaration("no_levy")],
        "rules": [
            {"rule_id": "no_levy_rule", "assertion": ref("no_levy"), "evidence": [cite(text)]}
        ],
        "outputs": ["no_levy"],
    }
    public = [
        {"id": "member", "policy_text": text, "question": question, "scenario": "A member asks."}
    ]
    old = {
        "member": {
            **program,
            "premise": {"op": "bool", "bool_value": True},
            "query": ref("no_levy"),
        }
    }
    intent = {
        "statement": "The member owes the levy.",
        "target": {"kind": "atom", "sign": "positive", "atom_id": "owed"},
        "atoms": [{"atom_id": "owed", "meaning": meaning()}],
        "comparisons": [],
        "question_evidence": [cite(question)],
    }
    binding = {
        "id": "member",
        "intent": intent,
        "atoms": [
            {
                "atom_id": "owed",
                "symbol_id": "no_levy",
                "symbol_sign": "negative",
                "meaning": meaning(),
                "evidence": [{**cite(text), "source": "policy_text"}],
                "explanation": "The source states nonpayment, the negation of owing.",
            }
        ],
        "comparisons": [],
        "observations": [],
        "disposition": "bind",
        "explanation": "Answer the signed debt proposition.",
        "uncertainties": [],
    }
    raw = {
        "added_declarations": [],
        "added_rules": [],
        "inherited_numeric_units": {},
        "cases": [binding],
        "interpretation": "Keep the source program and reconstruct the asked target.",
        "uncertainties": [],
    }
    return program, public, old, raw


def run(data):
    return execute_bindings(*data)


def test_positive_payment_question_compiles_negative_alias_and_exposes_old_wrong_sign():
    data = fixture()
    assert QuestionBindingReply.model_validate(data[3])
    r = run(data)["items"][0]
    assert r["answer"] == "no" and r["inherited"]["answer"] == "yes"
    assert r["formula"]["query"] == not_(ref("no_levy"))
    assert r["inherited_query_comparison"]["status"] == "always_disagree_in_this_context"
    assert r["inherited_query_comparison"]["countermodel_query_values"] == {
        "compiled_query": False,
        "inherited_query": True,
    }


def test_question_negation_and_source_alias_sign_are_independent():
    data = fixture()
    data[3]["cases"][0]["intent"]["target"]["sign"] = "negative"
    r = run(data)["items"][0]
    assert r["answer"] == "yes"  # Does the member NOT owe the levy?
    assert r["inherited_query_comparison"]["status"] == "equivalent_in_this_context"
    assert "not" in str(r["formula"]["query"])


def test_negated_rights_question_is_not_replaced_by_positive_rights():
    data = fixture()
    case = data[3]["cases"][0]
    case["intent"]["target"]["sign"] = "negative"
    case["atoms"][0]["symbol_sign"] = "positive"
    assert run(data)["items"][0]["answer"] == "no"


def test_negating_disjunction_uses_de_morgan_truth_conditions():
    data = fixture()
    case = data[3]["cases"][0]
    case["intent"]["target"] = {
        "kind": "any",
        "sign": "negative",
        "args": [
            {"kind": "atom", "sign": "positive", "atom_id": "owed"},
            {"kind": "atom", "sign": "negative", "atom_id": "owed"},
        ],
    }
    assert run(data)["items"][0]["answer"] == "no"


def comparison_fixture(domain="entity", unit="authority", relation="eq", right=2):
    data = fixture()
    raw = data[3]
    raw["added_declarations"] = [
        declaration(
            "left_term",
            sort="Int",
            role="derived",
            unit="entity:authority" if domain == "entity" else unit,
        ),
        declaration(
            "right_term",
            sort="Int",
            role="derived",
            unit="entity:authority" if domain == "entity" else unit,
        ),
    ]
    raw["added_rules"] = [
        {
            "rule_id": name,
            "assertion": {"op": "eq", "left": ref(sid), "right": number(value)},
            "evidence": [cite(data[1][0]["policy_text"])],
        }
        for name, sid, value in (
            ("left_identity", "left_term", 1),
            ("right_identity", "right_term", right),
        )
    ]
    c = raw["cases"][0]
    c["intent"]["target"] = {"kind": "compare", "sign": "positive", "comparison_id": "relation"}
    c["intent"]["atoms"] = []
    m = meaning("identify", "authority", "identity")
    c["intent"]["comparisons"] = [
        {
            "comparison_id": "relation",
            "relation": relation,
            "domain": domain,
            "unit": unit,
            "left": m,
            "right": m,
        }
    ]
    c["atoms"] = []
    c["comparisons"] = [
        {
            "comparison_id": "relation",
            "left": {
                "expression": ref("left_term"),
                "meaning": m,
                "evidence": [{**cite(data[1][0]["policy_text"]), "source": "policy_text"}],
                "explanation": "First authority/quantity from source.",
            },
            "right": {
                "expression": ref("right_term"),
                "meaning": m,
                "evidence": [{**cite(data[1][0]["policy_text"]), "source": "policy_text"}],
                "explanation": "Second authority/quantity from source.",
            },
        }
    ]
    return data


@pytest.mark.parametrize("right,answer", [(1, "yes"), (2, "no")])
def test_same_authority_compares_two_identity_terms_not_route_availability(right, answer):
    data = comparison_fixture(right=right)
    assert QuestionBindingReply.model_validate(data[3])
    r = run(data)["items"][0]
    assert r["answer"] == answer
    assert r["formula"]["query"]["op"] == "eq"


def test_entity_comparison_rejects_boolean_or_even_when_both_licensing_routes_exist():
    data = comparison_fixture()
    data[3]["cases"][0]["comparisons"][0]["left"]["expression"] = {
        "op": "or",
        "args": [ref("no_levy"), ref("no_levy")],
    }
    r = run(data)["items"][0]
    assert r["status"] == "ERROR"
    assert r["inherited"]["answer"] == "yes"
    assert r["execution_fallback"]["basis"] == "inherited_after_unexecutable_binding"


def test_nominal_identity_does_not_allow_arithmetic_or_ordering():
    for use_arithmetic in (False, True):
        data = comparison_fixture(relation="lt")
        if use_arithmetic:
            data[3]["cases"][0]["comparisons"][0]["left"]["expression"] = {
                "op": "add",
                "args": [ref("left_term"), number(1)],
            }
        assert run(data)["items"][0]["status"] == "ERROR"


@pytest.mark.parametrize("value,answer", [(14, "yes"), (15, "no")])
def test_numeric_deadline_boundary_is_compared_as_a_number(value, answer):
    data = comparison_fixture(domain="quantity", unit="days", relation="le", right=14)
    data[3]["added_rules"][0]["assertion"]["right"] = number(value)
    assert run(data)["items"][0]["answer"] == answer


def test_mixed_units_are_rejected_even_when_smt_sorts_match():
    data = comparison_fixture(domain="quantity", unit="days", relation="le", right=14)
    data[3]["added_declarations"][1]["unit"] = "months"
    assert run(data)["items"][0]["status"] == "ERROR"


def test_numeric_literal_inherits_comparison_unit_but_not_entity_identity():
    data = comparison_fixture(domain="quantity", unit="days", relation="le", right=14)
    data[3]["cases"][0]["comparisons"][0]["right"]["expression"] = number(14)
    assert run(data)["items"][0]["answer"] == "yes"
    data = comparison_fixture()
    data[3]["cases"][0]["comparisons"][0]["right"]["expression"] = number(2)
    assert run(data)["items"][0]["status"] == "ERROR"


def test_stage_and_modality_differences_are_diagnostics_after_execution():
    data = fixture()
    m = data[3]["cases"][0]["atoms"][0]["meaning"]
    m["stage"] = "refund after payment"
    m["modality"] = "permission"
    r = run(data)["items"][0]
    assert r["answer"] == "no"
    assert {d["field"] for d in r["semantic_differences"]} == {"stage", "modality"}


def test_missing_meaning_and_bad_evidence_do_not_veto_an_executable_signed_query():
    data = fixture()
    data[3]["cases"][0]["intent"]["atoms"][0]["meaning"] = None
    data[3]["cases"][0]["atoms"][0]["evidence"] = [{"bad": "citation"}]
    result = run(data)
    r = result["items"][0]
    assert r["answer"] == "no" and r["warnings"] and r["semantic_differences"]
    assert not result["full_reply_schema_valid"]


def test_bad_optional_numeric_annotation_cannot_veto_a_boolean_question():
    data = fixture()
    data[3]["inherited_numeric_units"] = []
    assert run(data)["items"][0]["answer"] == "no"


def test_invalid_unused_declaration_metadata_is_reported_after_boolean_execution():
    data = fixture()
    extra = declaration("extra", role="derived")
    extra["role"] = ["invalid metadata"]
    extra["description"] = None
    data[3]["added_declarations"] = [extra]
    result = run(data)
    assert result["items"][0]["answer"] == "no"
    assert result["items"][0]["warnings"] and not result["full_reply_schema_valid"]


def test_comparison_meaning_domain_mismatch_is_visible_after_sat():
    data = comparison_fixture()
    data[3]["cases"][0]["intent"]["comparisons"][0]["left"]["modality"] = "permission"
    item = run(data)["items"][0]
    assert item["answer"] == "no"
    assert any("Comparison domain" in warning for warning in item["warnings"])


def test_missing_sign_is_an_explicit_error_with_inherited_sat_not_a_positive_default():
    for field in ("question", "source"):
        data = fixture()
        if field == "question":
            del data[3]["cases"][0]["intent"]["target"]["sign"]
        else:
            del data[3]["cases"][0]["atoms"][0]["symbol_sign"]
        r = run(data)["items"][0]
        assert r["status"] == "ERROR" and r["inherited"]["answer"] == "yes"


def test_explicit_abstention_occurs_after_sat_and_is_never_undone_by_fallback():
    data = fixture()
    data[3]["cases"][0]["disposition"] = "abstain"
    r = run(data)["items"][0]
    assert r["compiled_diagnostic"]["answer"] == "no"
    assert r["answer"] == r["execution_fallback"]["answer"] == "abstain"
    assert r["withheld_after_sat"]


def test_open_new_binding_is_not_silently_replaced_by_an_old_decisive_answer():
    data = fixture()
    data[3]["added_declarations"] = [declaration("permission")]
    data[3]["cases"][0]["atoms"][0]["symbol_id"] = "permission"
    r = run(data)["items"][0]
    assert r["answer"] == r["execution_fallback"]["answer"] == "abstain"
    assert r["inherited"]["answer"] == "yes"


def test_no_modal_closure_or_unknown_fact_defaults_are_introduced():
    data = fixture()
    data[3]["added_declarations"] = [declaration("may_act"), declaration("must_act")]
    data[3]["added_rules"] = [
        {
            "rule_id": "duty",
            "assertion": ref("must_act"),
            "evidence": [cite(data[1][0]["policy_text"])],
        }
    ]
    data[3]["cases"][0]["atoms"][0]["symbol_id"] = "may_act"
    assert run(data)["items"][0]["answer"] == "abstain"


def test_question_given_observation_is_preserved_with_its_own_evidence_source():
    data = fixture()
    data[3]["added_declarations"] = [
        declaration("member_present", role="fact"),
        declaration("may_enter"),
    ]
    data[3]["added_rules"] = [
        {
            "rule_id": "entry",
            "assertion": {
                "op": "implies",
                "antecedent": ref("member_present"),
                "consequent": ref("may_enter"),
            },
            "evidence": [cite(data[1][0]["policy_text"])],
        }
    ]
    case = data[3]["cases"][0]
    case["atoms"][0].update(symbol_id="may_enter", symbol_sign="positive")
    case["observations"] = [
        {
            "assertion": ref("member_present"),
            "evidence": [{**cite(data[1][0]["question"]), "source": "question"}],
            "interpretation": "The question supplies the hypothetical membership.",
        }
    ]
    assert run(data)["items"][0]["answer"] == "yes"


def test_source_additions_cannot_redeclare_symbols_or_delete_inherited_rules():
    data = fixture()
    data[3]["added_declarations"] = [declaration("no_levy")]
    r = run(data)["items"][0]
    assert r["status"] == "ERROR" and r["inherited"]["answer"] == "yes"
    data = fixture()
    data[3]["rules"] = []  # Unadvertised wrapper cannot delete the actual base.
    result = run(data)
    assert result["items"][0]["answer"] == "no" and not result["full_reply_schema_valid"]


def test_malformed_case_affects_only_that_case_and_unknown_ids_do_not_expand_cohort():
    data = fixture()
    public = copy.deepcopy(data[1][0])
    public["id"] = "second"
    data[1].append(public)
    data[2]["second"] = copy.deepcopy(data[2]["member"])
    bad = copy.deepcopy(data[3]["cases"][0])
    bad["id"] = "second"
    del bad["intent"]["target"]["sign"]
    extra = copy.deepcopy(bad)
    extra["id"] = "unrequested"
    data[3]["cases"] += [bad, extra]
    result = run(data)
    assert [(r["id"], r["status"]) for r in result["items"]] == [
        ("member", "PROVISIONAL"),
        ("second", "ERROR"),
    ]
    assert result["unknown_or_duplicate_case_ids"] == ["unrequested"]


@pytest.mark.parametrize("response", [None, "invalid", []])
def test_invalid_first_body_preserves_inherited_solver_evidence(response):
    data = list(fixture())
    data[3] = response
    r = run(data)["items"][0]
    assert r["status"] == "ERROR" and r["inherited"]["answer"] == "yes"


def test_inconsistent_context_is_not_reported_as_proven_equivalence():
    data = fixture()
    data[3]["cases"][0]["observations"] = [
        {
            "assertion": not_(ref("no_levy")),
            "evidence": [{**cite(data[1][0]["scenario"]), "source": "scenario"}],
            "interpretation": "Contradictory input, retained for diagnostics.",
        }
    ]
    r = run(data)["items"][0]
    assert r["answer"] == "abstain"
    assert r["inherited_query_comparison"]["status"] == "undefined_inconsistent_context"


def test_conditional_vacuity_is_visible_without_becoming_a_new_preflight_veto():
    data = fixture()
    data[3]["added_declarations"] = [declaration("other", role="fact")]
    case = data[3]["cases"][0]
    case["intent"]["atoms"].append({"atom_id": "other", "meaning": meaning()})
    case["atoms"].append(
        {**case["atoms"][0], "atom_id": "other", "symbol_id": "other", "symbol_sign": "positive"}
    )
    case["intent"]["target"] = {
        "kind": "if",
        "sign": "positive",
        "antecedent": {"kind": "atom", "sign": "positive", "atom_id": "other"},
        "consequent": {"kind": "atom", "sign": "positive", "atom_id": "owed"},
    }
    case["observations"] = [
        {
            "assertion": not_(ref("other")),
            "evidence": [{**cite(data[1][0]["scenario"]), "source": "scenario"}],
            "interpretation": "Antecedent absent.",
        }
    ]
    r = run(data)["items"][0]
    assert r["answer"] == "yes" and any("vacuous" in w for w in r["warnings"])
