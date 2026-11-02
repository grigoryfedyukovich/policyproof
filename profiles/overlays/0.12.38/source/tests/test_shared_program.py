import copy

import pytest
from app.translation.shared_program import execute_program


def ref(s):
    return {"op": "ref", "symbol_id": s}


def neg(s):
    return {"op": "not", "arg": ref(s)}


def cite(text, source=None):
    result = {"start": 0, "end": len(text), "quote": text}
    if source is not None:
        result["source"] = source
    return result


def fixture():
    policy = "Employees may enter."
    cases = [
        {"id": "yes-case", "question": "May I enter?", "scenario": "I am an employee."},
        {"id": "no-case", "question": "May I enter?", "scenario": "I am not an employee."},
    ]
    reply = {
        "declarations": [
            {
                "symbol_id": "employee",
                "sort": "Bool",
                "role": "fact",
                "description": "The subject is an employee",
            },
            {
                "symbol_id": "may_enter",
                "sort": "Bool",
                "role": "decision",
                "description": "The subject has permission to enter",
            },
        ],
        "rules": [
            {
                "rule_id": "grant",
                "assertion": {
                    "op": "implies",
                    "antecedent": ref("employee"),
                    "consequent": ref("may_enter"),
                },
                "evidence": [cite(policy)],
            }
        ],
        "outputs": ["may_enter"],
        "cases": [
            {
                "id": c["id"],
                "query": ref("may_enter"),
                "observations": [
                    {
                        "assertion": ref("employee") if n == 0 else neg("employee"),
                        "evidence": [cite(c["scenario"], "scenario")],
                        "interpretation": "Observed employment status",
                    }
                ],
                "question_evidence": [cite(c["question"])],
                "interpretation": "Permission for this subject",
                "uncertainties": [],
            }
            for n, c in enumerate(cases)
        ],
        "completions": [
            {
                "symbol_id": "may_enter",
                "route_rule_ids": ["grant"],
                "reason": "Hypothesize that this source lists the complete set of admission routes",
                "evidence": [cite(policy)],
            }
        ],
        "interpretation": "One shared employee permission program",
        "uncertainties": [],
    }
    return policy, cases, reply


def test_shared_theory_is_identical_and_observations_do_not_bleed_between_cases():
    policy, cases, reply = fixture()
    result = execute_program(policy, cases, reply)
    first, second = result["items"]
    assert first["answer"] == "yes"
    assert second["answer"] == "abstain"
    assert second["route_completed"]["answer"] == "no"
    for key in ("declarations", "rules", "outputs"):
        assert first["literal_formula"][key] == second["literal_formula"][key]
    assert first["literal_formula"]["premise"] != second["literal_formula"]["premise"]
    assert result["full_reply_schema_valid"]
    assert first["warnings"] == second["warnings"] == []
    assert reply == fixture()[2]


def test_question_given_fact_is_grounded_with_its_own_source_tag():
    policy, cases, reply = fixture()
    cases[0].update(question="I am an employee. May I enter?", scenario="")
    binding = reply["cases"][0]
    binding["observations"][0]["evidence"] = [cite("I am an employee.", "question")]
    binding["question_evidence"] = [cite(cases[0]["question"])]
    result = execute_program(policy, cases, reply)["items"][0]
    assert result["answer"] == "yes" and not result["warnings"]
    assert result["observation_evidence"][0][0]["source"] == "question"


def test_unknown_input_stays_free_even_under_route_completion():
    policy, cases, reply = fixture()
    reply["cases"][0]["observations"] = []
    result = execute_program(policy, cases, reply)["items"][0]
    assert result["answer"] == result["route_completed"]["answer"] == "abstain"
    assert result["literal_formula"]["premise"] == {"op": "and", "args": []}


@pytest.mark.parametrize("metadata", ["rule", "observation", "question"])
def test_malformed_citation_metadata_cannot_prevent_literal_sat(metadata):
    policy, cases, reply = fixture()
    if metadata == "rule":
        reply["rules"][0]["evidence"] = [{"quote": "missing offsets"}]
    elif metadata == "observation":
        reply["cases"][0]["observations"][0]["evidence"] = [{"quote": "missing source and offsets"}]
    else:
        reply["cases"][0]["question_evidence"] = "unavailable"
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["items"][0]["global"]["finding"] == "ENTAILED"
    assert result["items"][0]["warnings"]
    assert not result["full_reply_schema_valid"]


def test_wrong_source_or_derived_observation_is_disclosed_after_sat():
    policy, cases, reply = fixture()
    binding = reply["cases"][0]
    binding["observations"] = [
        {
            "assertion": ref("may_enter"),
            "evidence": [cite(policy, "policy_text")],
            "interpretation": "Deliberately unsupported outcome observation",
        }
    ]
    result = execute_program(policy, cases, reply)["items"][0]
    assert result["global"]["finding"] == "ENTAILED"
    assert any("question or scenario" in w for w in result["warnings"])
    assert "Observation asserts a derived/decision output" in result["warnings"]


def test_malformed_binding_does_not_block_its_sibling_case():
    policy, cases, reply = fixture()
    reply["cases"][1]["query"] = {"op": "ref"}
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["items"][1]["status"] == "ERROR"


@pytest.mark.parametrize("change", ["missing", "duplicate", "constant"])
def test_missing_duplicate_or_constant_query_is_explicit_case_error(change):
    policy, cases, reply = fixture()
    if change == "missing":
        reply["cases"].pop(1)
    elif change == "duplicate":
        reply["cases"].append(copy.deepcopy(reply["cases"][1]))
    else:
        reply["cases"][1]["query"] = {"op": "bool", "bool_value": True}
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["items"][1]["status"] == "ERROR"


def test_unknown_extra_binding_cannot_change_the_requested_cohort():
    policy, cases, reply = fixture()
    extra = copy.deepcopy(reply["cases"][0])
    extra["id"] = "not-requested"
    reply["cases"].append(extra)
    result = execute_program(policy, cases, reply)
    assert [x["id"] for x in result["items"]] == [c["id"] for c in cases]
    assert "Case bindings differ from the exact requested cohort" in result["source_warnings"]


def test_necessary_only_rule_never_becomes_a_grant():
    policy, cases, reply = fixture()
    reply["rules"][0]["assertion"] = {
        "op": "implies",
        "antecedent": ref("may_enter"),
        "consequent": ref("employee"),
    }
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "abstain"
    assert result["items"][0]["route_completed"]["answer"] == "abstain"
    assert result["completion_assumptions"] == []
    assert result["rejected_completion_proposals"]
    assert result["items"][1]["answer"] == "no"


def test_unmodeled_question_is_not_closed_to_false():
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {
            "symbol_id": "asked",
            "sort": "Bool",
            "role": "decision",
            "description": "An unmodeled asked proposition",
        }
    )
    reply["cases"][0]["query"] = ref("asked")
    reply["completions"][0]["symbol_id"] = "asked"
    result = execute_program(policy, cases, reply)
    assert (
        result["items"][0]["answer"] == result["items"][0]["route_completed"]["answer"] == "abstain"
    )
    assert result["rejected_completion_proposals"]
    assert result["items"][0]["grounding"]["query_symbols_absent_from_source_rules"] == ["asked"]


def test_completion_cannot_drop_an_alternative_positive_route():
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {
            "symbol_id": "member",
            "sort": "Bool",
            "role": "fact",
            "description": "The subject is a member",
        }
    )
    reply["rules"].append(
        {
            "rule_id": "alternative",
            "assertion": {
                "op": "implies",
                "antecedent": ref("member"),
                "consequent": ref("may_enter"),
            },
            "evidence": [cite(policy)],
        }
    )
    result = execute_program(policy, cases, reply)
    assert result["completion_assumptions"] == []
    assert result["items"][1]["route_completed"]["answer"] == "abstain"
    reply["completions"][0]["route_rule_ids"].append("alternative")
    result = execute_program(policy, cases, reply)
    assert len(result["completion_assumptions"]) == 1
    assert result["items"][1]["route_completed"]["answer"] == "abstain"  # member remains unknown


@pytest.mark.parametrize(
    "change", ["duplicate", "bad_cite", "fact_target", "self_route", "malformed"]
)
def test_bad_optional_completion_never_blocks_literal_prediction(change):
    policy, cases, reply = fixture()
    if change == "duplicate":
        reply["completions"].append(copy.deepcopy(reply["completions"][0]))
    elif change == "bad_cite":
        reply["completions"][0]["evidence"][0]["quote"] = "wrong"
    elif change == "fact_target":
        reply["declarations"][1]["role"] = "fact"
    elif change == "self_route":
        reply["rules"][0]["assertion"]["antecedent"] = ref("may_enter")
        reply["cases"][0]["observations"][0]["assertion"] = ref("may_enter")
    else:
        reply["completions"] = "unavailable"
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["completion_assumptions"] == []
    assert result["rejected_completion_proposals"]


def test_absence_of_a_prohibition_does_not_create_permission():
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {
            "symbol_id": "must_not_enter",
            "sort": "Bool",
            "role": "decision",
            "description": "The subject is prohibited from entering",
        }
    )
    reply["rules"] = []
    reply["cases"][0]["observations"][0]["assertion"] = neg("must_not_enter")
    result = execute_program(policy, cases, reply)["items"][0]
    assert result["answer"] == result["route_completed"]["answer"] == "abstain"


def test_source_exception_and_same_actor_guard_are_preserved():
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {
            "symbol_id": "suspended",
            "sort": "Bool",
            "role": "fact",
            "description": "The subject is suspended",
        }
    )
    reply["rules"][0]["assertion"]["antecedent"] = {
        "op": "and",
        "args": [ref("employee"), neg("suspended")],
    }
    reply["cases"][0]["observations"].append(
        {
            "assertion": ref("suspended"),
            "evidence": [cite(cases[0]["scenario"], "scenario")],
            "interpretation": "Synthetic exception fact",
        }
    )
    result = execute_program(policy, cases, reply)["items"][0]
    assert result["answer"] == "abstain"  # failed grant is not a ban
    assert (
        result["route_completed"]["answer"] == "no"
    )  # only with explicit exhaustive-route assumption


def test_numeric_bound_and_shared_threshold_project_correctly():
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {
            "symbol_id": "age_years",
            "sort": "Int",
            "role": "fact",
            "description": "Subject age in years",
        }
    )
    reply["rules"][0]["assertion"]["antecedent"] = {
        "op": "ge",
        "left": ref("age_years"),
        "right": {"op": "int", "int_value": 18},
    }
    for n, case in enumerate(reply["cases"]):
        case["observations"][0]["assertion"] = {
            "op": "eq",
            "left": ref("age_years"),
            "right": {"op": "int", "int_value": 18 if n == 0 else 17},
        }
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["items"][1]["answer"] == "abstain"
    assert result["items"][1]["route_completed"]["answer"] == "no"


def test_reconstructing_a_source_route_makes_a_previously_detached_goal_answerable():
    policy, cases, reply = fixture()
    old = copy.deepcopy(reply)
    old["rules"] = []
    old["completions"] = []
    assert execute_program(policy, cases, old)["items"][0]["answer"] == "abstain"
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert not result["items"][0]["grounding"]["query_symbols_absent_from_source_rules"]


@pytest.mark.parametrize("operator", ["and", "or"])
def test_unhandled_positive_constraint_cannot_be_omitted_from_completion(operator):
    policy, cases, reply = fixture()
    reply["declarations"].append(
        {"symbol_id": "other", "sort": "Bool", "role": "fact", "description": "Another condition"}
    )
    reply["rules"].append(
        {
            "rule_id": "complex",
            "assertion": {"op": operator, "args": [ref("may_enter"), ref("other")]},
            "evidence": [cite(policy)],
        }
    )
    result = execute_program(policy, cases, reply)
    assert not result["completion_assumptions"]
    assert result["rejected_completion_proposals"]


def test_malformed_first_response_is_explicit_error_for_its_cases():
    policy, cases, reply = fixture()
    for malformed in (None, "not an object", []):
        result = execute_program(policy, cases, malformed)
        assert len(result["items"]) == len(cases)
        assert all(r["status"] == "ERROR" for r in result["items"])


def test_optional_declaration_meaning_metadata_does_not_block_boolean_execution():
    policy, cases, reply = fixture()
    reply["declarations"][0]["description"] = None
    reply["declarations"][0]["actor"] = "Extra explanatory metadata"
    result = execute_program(policy, cases, reply)
    assert result["items"][0]["answer"] == "yes"
    assert result["source_warnings"]
    assert not result["full_reply_schema_valid"]
