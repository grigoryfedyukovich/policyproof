from copy import deepcopy

import pytest

from bench.portfolio_question_interpreter import build_packet, select


def example():
    inputs = {"question": "Can I qualify for any housing route?", "scenario": "I am 21 years old.",
              "policy": "The youth route is available to people under 21 years old.\n"
                        "An adult route is available if the applicant is an enrolled student.",
              "supplemental_evidence": []}
    baseline = {"aggregate_decision": {"answer": "abstain", "historic_marker": 1},
                "selected_response": {"answer": "abstain", "rationale": "Check whether the adult route applies.",
                                      "gap": "Enrollment is unstated."},
                "qualified_or_criteria": [{"conditions": ["Keep guidance"]}]}
    source = build_packet(inputs, baseline)["primary_source_id"]
    raw = {
        "target": {"wording": {"quote": inputs["question"]}, "actor": "I", "action": "qualify",
                   "object": "any housing route", "applicability": "current housing eligibility",
                   "kind": "eligibility", "negated": False, "ambiguous": False},
        "facts": {
            "youth": {"kind": "comparison", "description": "Under 21", "scenario": {"quote": "21 years old"},
                      "threshold": {"source": source, "first": 1, "quote": "21 years old"},
                      "measure": "number", "operation": "lt", "unit": "years old"},
            "student": {"kind": "unknown", "description": "Enrolled student"},
        },
        "rules": [{
            "id": "youth_route", "source": [{"source": source, "first": 1,
                                               "quote": "The youth route is available to people under 21 years old."}],
            "scope": "route_implies_target", "binding": "Qualifying for the youth route suffices for one route.",
            "route": "youth", "direction": "sufficient", "result": "yes",
            "applicability": [[]], "requirements": [["youth"]], "exceptions": [],
        }, {
            "id": "adult_route", "source": [{"source": source, "first": 2,
                                             "quote": "An adult route is available if the applicant is an enrolled student."}],
            "scope": "route_implies_target", "binding": "Qualifying for the adult route suffices for one route.",
            "route": "adult", "direction": "sufficient", "result": "yes",
            "applicability": [[]], "requirements": [["student"]], "exceptions": [],
        }],
        "exhaustive": None, "unresolved_scope": False,
        "proposed": {"answer": "no", "support": ["youth_route"], "conditions": [], "replace_quote": None},
    }
    return inputs, baseline, raw


def test_failed_sufficient_route_preserves_full_baseline_in_integrated_arm():
    inputs, baseline, raw = example()
    result = select(inputs, baseline, raw)
    assert result["status"] == "valid"
    assert result["arms"]["raw_proposal"]["aggregate_decision"]["answer"] == "no"
    assert result["arms"]["integrated"] == baseline
    assert result["derived"]["material_unknowns"] == ["student"]
    assert result["facts"]["youth"]["operands"] == ["21", "21"]
    assert result["arms"]["raw_proposal"]["qualified_or_criteria"] == baseline["qualified_or_criteria"]


def test_conditional_change_retains_existing_guidance_and_material_unknown():
    inputs, baseline, raw = example()
    raw["proposed"] = {"answer": "conditional", "support": ["adult_route"], "conditions": ["student"],
                       "replace_quote": None}
    result = select(inputs, baseline, raw)
    assert result["admission"] == "admitted"
    assert result["arms"]["raw_proposal"] == result["arms"]["integrated"]
    selected = result["arms"]["integrated"]["selected_response"]
    assert selected["answer"] == "abstain"
    assert selected["rationale"].startswith(baseline["selected_response"]["rationale"])
    assert selected["interpretation_conditions"] == ["Enrolled student"]


@pytest.mark.parametrize("defect", ("occurrence", "direction", "bad_quote", "capture"))
def test_failures_are_distinct_from_substantive_abstention(defect):
    inputs, baseline, raw = example()
    before = deepcopy(baseline)
    if defect == "occurrence":
        raw["rules"][0]["source"][0]["first"] = 2
    elif defect == "direction":
        raw["facts"]["youth"]["operation"] = "ge"
    elif defect == "bad_quote":
        raw["facts"]["youth"]["scenario"]["quote"] = "30 years old"
    state = "delivery_failure" if defect == "capture" else "present"
    result = select(inputs, baseline, raw, capture_status=state)
    assert result["status"] == ("delivery_failure" if defect == "capture" else "invalid")
    assert all(response == before for response in result["arms"].values())
    assert baseline == before


def test_necessary_rule_refutes_the_target_only_under_bound_applicability():
    inputs, baseline, raw = example()
    raw["rules"] = [raw["rules"][0] | {"scope": "target", "direction": "necessary"}]
    raw["target"]["negated"] = True
    raw["proposed"]["answer"] = "yes"
    assert select(inputs, baseline, raw)["admission"] == "admitted"
    raw["rules"][0]["scope"] = "ambiguous"
    result = select(inputs, baseline, raw)
    assert result["arms"]["integrated"] == baseline
    assert result["derived"]["status"] == "unresolved"


def test_exception_materiality_and_distinct_occurrences():
    inputs, baseline, raw = example()
    inputs["policy"] += "\n" + inputs["policy"].splitlines()[1]
    source = build_packet(inputs, baseline)["primary_source_id"]
    raw["rules"] = [raw["rules"][1] | {
        "scope": "target", "requirements": [[]], "exceptions": [["student"]],
    }]
    raw["rules"][0]["source"][0].update(source=source, first=3)
    raw["facts"] = {"student": raw["facts"]["student"]}
    raw["proposed"] = {"answer": "conditional", "support": ["adult_route"],
                       "conditions": ["student"], "replace_quote": None}
    result = select(inputs, baseline, raw)
    assert result["derived"]["material_unknowns"] == ["student"]
    assert result["sources"]["adult_route"][0]["occurrences"] == [3]
