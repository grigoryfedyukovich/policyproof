from copy import deepcopy

from bench.portfolio_interpretation_edit_contract import rationale_targets, request, select_proposal
from bench.roadmap_full_inputs import policy_id

POLICY = "A prior appointment is required to apply."
INPUTS = {
    "question": "Can I apply?", "scenario": "I do not have an appointment.",
    "policy": POLICY, "supplemental_evidence": [],
}
BASELINE = {
    "aggregate_decision": {"answer": "yes"},
    "selected_response": {"answer": "yes", "rationale": "You can apply. Keep the receipt."},
    "qualified_or_criteria": [{"conditions": ["Keep the receipt."]}],
}
PROPOSAL = {
    "target": {"wording": {"quote": INPUTS["question"]}, "actor": "person", "action": "apply", "object": "application",
               "applicability": "prior appointment", "kind": "eligibility", "negated": False, "ambiguous": False},
    "facts": {"appointment": {"kind": "reported", "description": "Has an appointment", "value": "false",
                              "evidence": {"quote": INPUTS["scenario"]}}},
    "rules": [{"id": "application", "source": [{"source": policy_id(POLICY), "quote": POLICY}],
               "scope": "target", "binding": "The appointment is necessary to apply.", "route": None,
               "direction": "necessary", "result": "yes", "applicability": [[]],
               "requirements": [["appointment"]], "exceptions": []}],
    "exhaustive": None, "unresolved_scope": False,
}


def test_action_schema_offers_only_this_baselines_exact_edit_targets():
    wire = request(INPUTS, BASELINE)
    assert wire["inputs"]["policy"] == POLICY
    assert wire["inputs"]["rationale_targets"]["r1"] == "You can apply."
    assert set(wire["schema"]["$defs"]["Keep"]["properties"]) == {"answer"}
    assert "copy the exact text to replace" not in wire["instruction"]
    schema = wire["schema"]["$defs"]["BinaryEdit"]["properties"]["replace_target"]
    assert schema["anyOf"][0]["enum"] == list(wire["inputs"]["rationale_targets"])
    empty = BASELINE | {"selected_response": None}
    assert request(INPUTS, empty)["schema"]["$defs"]["BinaryEdit"]["properties"]["replace_target"]["anyOf"] == [
        {"type": "null"}
    ]
    repeated = BASELINE | {"selected_response": {"rationale": "Repeat. Repeat."}}
    assert list(rationale_targets(repeated).values()) == ["Repeat. Repeat."]


def test_narrow_binary_edit_uses_the_existing_executor_and_preserves_other_guidance():
    proposed = {"answer": "no", "support": ["application"], "replace_target": "r1"}
    outcome = select_proposal(INPUTS, BASELINE, PROPOSAL | {"proposed": proposed})
    assert outcome["admission"] == "admitted"
    assert outcome["arms"]["p0"] == BASELINE
    for arm in ("raw_proposal", "integrated"):
        result = outcome["arms"][arm]
        assert result["aggregate_decision"]["answer"] == "no"
        assert result["selected_response"]["rationale"].endswith(" Keep the receipt.")
        assert "You can apply." not in result["selected_response"]["rationale"]
        assert result["qualified_or_criteria"] == BASELINE["qualified_or_criteria"]


def test_keep_can_execute_with_rule_evidence_without_putting_it_inside_the_edit():
    outcome = select_proposal(INPUTS, BASELINE, PROPOSAL | {"proposed": {"answer": "keep"}})
    assert outcome["derived"]["answer"] == "no"
    assert outcome["admission"] == "no_proposed_change"
    assert all(response == BASELINE for response in outcome["arms"].values())
    rejected = select_proposal(
        INPUTS, BASELINE, PROPOSAL | {"proposed": {"answer": "keep", "support": ["application"]}}
    )
    assert rejected["contract_failure"] == "action_proposal_schema"
    assert all(response == BASELINE for response in rejected["arms"].values())


def test_false_sources_unknown_targets_and_missing_correction_anchors_fall_back():
    edit = {"answer": "no", "support": ["application"]}
    for bad in (edit, edit | {"replace_target": "r999"}):
        result = select_proposal(INPUTS, BASELINE, PROPOSAL | {"proposed": bad})
        assert result["status"] == "invalid"
        assert all(response == BASELINE for response in result["arms"].values())
    invalid = deepcopy(PROPOSAL) | {"proposed": edit | {"replace_target": "r1"}}
    invalid["rules"][0]["source"][0]["quote"] = "Policy wording absent from the source."
    result = select_proposal(INPUTS, BASELINE, invalid)
    assert result["binding_failure"] == "quote_absent_from_source"
    assert all(response == BASELINE for response in result["arms"].values())


def test_conditional_and_local_actions_cannot_use_replacement_or_guess_fact_ids():
    candidates = [
        {"answer": "conditional", "support": ["application"], "conditions": ["appointment"], "replace_target": "r1"},
        {"answer": "conditional", "support": ["application"], "conditions": ["application"]},
        {"answer": "local", "rule": "application", "replace_target": "r1"},
    ]
    for edit in candidates:
        result = select_proposal(INPUTS, BASELINE, PROPOSAL | {"proposed": edit})
        assert result["status"] == "invalid"
        assert all(response == BASELINE for response in result["arms"].values())
