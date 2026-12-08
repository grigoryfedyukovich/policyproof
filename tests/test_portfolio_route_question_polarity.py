"""Keep route review polarity anchored to what the whole question asserts."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import request
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.portfolio_route_question_polarity import question_contract
from bench.roadmap_full_inputs import canonical, digest

POLICY = "Visitors doing an orientation are exempt from the parking fee."
SCENARIO = "I am attending an orientation."
QUESTION = "Do I have to pay the parking fee during orientation?"
ACTION = "pay the parking fee during orientation"
INPUTS = request({"question": QUESTION, "scenario": SCENARIO}, POLICY)["inputs"]
RATIONALE = "The policy exempts visitors doing an orientation from the parking fee."
PRIMARY = {"status": "valid", "surface": {"answer": "yes", "rationale": RATIONALE, "evidence": None, "gap": None}}
ROUTE = {"status": "valid", "route_finding_status": "bound", "surface": {"route_finding": {
    "route": "Orientation fee exemption", "status": "available", "condition": "Visitor is attending an orientation.",
    "policy_evidence": {"source": INPUTS["policy_id"], "quote": POLICY}, "scenario_quote": SCENARIO,
}}}
REVIEW = {
    "scope": "applicable", "coverage": "complete", "coherence": "coherent",
    "governing_rule": {"first": "p0001"},
    "prerequisites": [{"condition": "Attends orientation", "state": "established",
                       "policy_evidence": {"first": "p0001"}, "scenario_quote": {"first": "s0001"}}],
    "reason": "The orientation resolves the fee duty.",
    "question_polarity": {
        "question": QUESTION, "target_action": ACTION, "yes_commitment": "The parking fee is required.",
        "rationale_conclusion": "not_required", "rationale_quote": RATIONALE,
        "route_conclusion": "not_required",
    },
}


def admit(primary, response, *, check=True):
    offered = review_request(INPUTS, primary, INPUTS, ROUTE, use_passage_ids=True, check_question_polarity=check)
    captures = [Capture(session, digest(canonical(offered)), canonical(response), "gpt-6-luna")
                for session in ("one", "two")]
    return admit_route_finding(INPUTS, primary, INPUTS, ROUTE, captures,
                              use_passage_ids=True, check_question_polarity=check)


def test_obligation_uses_the_literal_required_and_not_required_orientation():
    supplied = review_request(INPUTS, PRIMARY, INPUTS, ROUTE, use_passage_ids=True, check_question_polarity=True)
    domain = supplied["inputs"]["question_conclusions"]
    assert domain == {"kind": "duty", "action_as_asked": ACTION,
                      "conclusion_to_answer": {"required": "yes", "not_required": "no", "unresolved": "unresolved"}}
    assert set(supplied["schema"]["$defs"]["QuestionPolarity"]["properties"]["route_conclusion"]["enum"]) == {
        "required", "not_required", "unresolved"
    }
    exempt = question_contract("Am I exempt from the parking fee during orientation?")
    multi = question_contract("Do I have to pay the fee or can I use another lot?")
    assert exempt["kind"] == multi["kind"] == "original_question"


def test_a_supported_exemption_cannot_be_attached_to_a_conflicting_yes_for_a_duty():
    # Deliberately pass the old coherence field to prove the independent
    # polarity check can block a review that otherwise would be accepted.
    result = admit(PRIMARY, REVIEW)
    assert result["route_admission"]["status"] == "withheld"
    assert result["route_admission"]["reviews"][0]["blockers"] == ["question_polarity_conflict"]
    assert result["surface"] == PRIMARY["surface"]
    compatible = PRIMARY | {"surface": PRIMARY["surface"] | {"answer": "no"}}
    assert admit(compatible, REVIEW)["route_admission"]["status"] == "admitted"
    assert admit(PRIMARY, {key: value for key, value in REVIEW.items() if key != "question_polarity"},
                 check=False)["route_admission"]["status"] == "admitted"


def test_review_cannot_retarget_the_question_or_invent_a_rationale_anchor():
    compatible = PRIMARY | {"surface": PRIMARY["surface"] | {"answer": "no"}}
    for edits, blocker in [
        ({"question": "Does the exemption apply?"}, "unbound_original_question"),
        ({"target_action": "apply the exemption"}, "unbound_duty_target"),
        ({"rationale_conclusion": "no"}, "invalid_question_polarity_vocabulary"),
        ({"rationale_quote": "The parking fee has been suspended."}, "unbound_primary_rationale"),
    ]:
        assessed = REVIEW | {"question_polarity": REVIEW["question_polarity"] | edits}
        result = admit(compatible, assessed)
        assert result["route_admission"]["reviews"][0]["blockers"] == [blocker]
        assert result["surface"] == compatible["surface"]


@pytest.mark.parametrize(("question", "action", "labels"), [
    (QUESTION, ACTION, ["required", "not_required", "unresolved"]),
    ("Does the orientation exemption apply?", None, ["yes", "no", "unresolved"]),
])
def test_effect_aligned_request_pins_question_target_and_label_domain(question, action, labels):
    inputs = INPUTS | {"question": question}
    opts = {"use_passage_ids": True, "check_question_polarity": True}
    original = review_request(inputs, PRIMARY, inputs, ROUTE, **opts, use_signed_prerequisites=True)
    aligned = review_request(inputs, PRIMARY, inputs, ROUTE, **opts, use_signed_prerequisites="effect_aligned")
    original_polarity = original["schema"]["$defs"]["QuestionPolarity"]["properties"]
    polarity = aligned["schema"]["$defs"]["QuestionPolarity"]["properties"]
    assert aligned["inputs"] == original["inputs"]
    assert "const" not in original_polarity["question"]
    assert "const" not in original_polarity["target_action"]
    assert polarity["question"]["const"] == question
    assert polarity["target_action"]["const"] == action
    assert polarity["rationale_conclusion"]["enum"] == polarity["route_conclusion"]["enum"] == labels
    assert "Choose the policy effect before recording the scenario facts." in aligned["instruction"]
    assert "copy an exact key" in aligned["instruction"]


def test_effect_aligned_request_rejects_legacy_pins_and_still_checks_semantics():
    primary = PRIMARY | {"surface": PRIMARY["surface"] | {"answer": "no"}}
    opts = {"use_passage_ids": True, "check_question_polarity": True}
    args = (INPUTS, primary, INPUTS, ROUTE)
    legacy = review_request(*args, **opts, use_signed_prerequisites=True)
    aligned = review_request(*args, **opts, use_signed_prerequisites="effect_aligned")
    raw = REVIEW | {"rule_effect": "excluded",
                    "prerequisites": [REVIEW["prerequisites"][0] | {"required_truth": True}]}
    wrong = raw | {"question_polarity": REVIEW["question_polarity"] | {"rationale_conclusion": "no"}}
    captures = [Capture("one", digest(canonical(legacy)), canonical(raw), "gpt-6-luna"),
                Capture("two", digest(canonical(aligned)), canonical(wrong), "gpt-6-luna")]
    result = admit_route_finding(*args, captures, **opts, use_signed_prerequisites="effect_aligned")
    assert result["surface"] == primary["surface"]
    assert [vote["blockers"] for vote in result["route_admission"]["reviews"]] == [
        ["unbound_or_reused_review"], ["invalid_question_polarity_vocabulary"],
    ]
