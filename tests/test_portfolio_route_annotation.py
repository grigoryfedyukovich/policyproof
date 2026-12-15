"""Use a second capture only to annotate the route of the preserved primary answer."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import request
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.portfolio_route_annotation import attach_route_finding
from bench.roadmap_full_inputs import canonical, digest

POLICY = "People who have a permit may use the registered route."
SCENARIO = "I do not have a permit."
INPUTS = request({"question": "Can I enter?", "scenario": SCENARIO}, POLICY)["inputs"]
PRIMARY = {"answer": "abstain", "rationale": "The registered route is closed; other routes are unresolved.",
           "evidence": None, "gap": "Whether another route exists."}
FINDING = {"route": "Registered route", "status": "unavailable", "condition": "Hold a permit.",
           "policy_evidence": {"source": INPUTS["policy_id"], "quote": POLICY},
           "scenario_quote": SCENARIO}
ORIGINAL = {"surface": PRIMARY, "status": "valid"}
ROUTE = {"surface": {"answer": "no", "route_finding": FINDING}, "status": "valid", "route_finding_status": "bound"}


def test_attachment_preserves_primary_when_route_reply_gives_a_different_answer():
    assert attach_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE) == {
        "surface": PRIMARY | {"route_finding": FINDING}, "status": "valid", "route_finding_status": "bound",
    }
    assert "route_finding" not in PRIMARY
    assert attach_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE | {"surface": {"route_finding": {}}}) == {
        "surface": PRIMARY | {"route_finding": None}, "status": "valid", "route_finding_status": "invalid",
    }


def test_attachment_rejects_cross_case_capture_and_never_adopts_route_readers_primary():
    with pytest.raises(ValueError, match="same question, scenario and evidence"):
        attach_route_finding(INPUTS, ORIGINAL, INPUTS | {"scenario": "I have a permit."}, ROUTE)
    failed = {"surface": None, "status": "capture_failed"}
    assert attach_route_finding(INPUTS, failed, INPUTS, ROUTE) == failed
    assert attach_route_finding(INPUTS, ORIGINAL, INPUTS, failed) == {
        "surface": PRIMARY | {"route_finding": None}, "status": "valid",
        "route_finding_status": "route_capture_failed",
    }


def _reviews(inputs=INPUTS, primary=ORIGINAL, route=ROUTE, *, first=None, second=None):
    wire = canonical(review_request(inputs, primary, inputs, route))
    supported = {"scope": "applicable", "coherence": "coherent", "coverage": "complete",
                 "governing_rule": FINDING["policy_evidence"], "reason": "The reported condition controls this route.",
                 "prerequisites": [{"condition": "Has a permit", "policy_evidence": FINDING["policy_evidence"],
                                    "scenario_quote": SCENARIO, "state": "contradicted"}]}
    return [Capture(f"test-{i}", digest(wire), canonical(vote or supported), "gpt-6-luna")
            for i, vote in enumerate((first, second))], supported


def test_two_source_bound_reviews_admit_a_specific_route_without_changing_abstain():
    reviews, _ = _reviews()
    selected = admit_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE, reviews)
    assert selected["route_admission"]["status"] == "admitted"
    assert selected["surface"] == PRIMARY | {"route_finding": FINDING}


def test_same_polarity_labels_are_insufficient_when_rationale_conflicts():
    reviews, good = _reviews()
    dissent, _ = _reviews(second=good | {"coherence": "contrary"})
    result = admit_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE, [reviews[0], dissent[1]])
    assert result["route_admission"]["status"] == "withheld"
    assert result["route_admission"]["reviews"][1]["blockers"] == ["conflicts_with_primary"]
    assert result["surface"] == PRIMARY


def test_exact_policy_and_scenario_quotes_cannot_bypass_an_unreported_prerequisite():
    inputs = INPUTS | {"scenario": "An organiser called me a participant in the programme."}
    route = ROUTE | {"surface": {"route_finding": FINDING | {
        "status": "available", "scenario_quote": inputs["scenario"],
    }}}
    _, good = _reviews(inputs, route=route)
    vote = good | {"prerequisites": [
        good["prerequisites"][0] | {"state": "unreported", "scenario_quote": None}
    ]}
    reviews, _ = _reviews(inputs, route=route, first=vote, second=vote)
    result = admit_route_finding(inputs, ORIGINAL, inputs, route, reviews)
    assert result["route_admission"]["status"] == "withheld"
    assert result["route_admission"]["reviews"][0]["blockers"] == ["unestablished_prerequisite"]
    assert result["surface"] == PRIMARY

    conditional = route | {"surface": {"route_finding": route["surface"]["route_finding"] | {
        "status": "conditional", "scenario_quote": None,
    }}}
    reviews, _ = _reviews(inputs, route=conditional, first=vote, second=vote)
    result = admit_route_finding(inputs, ORIGINAL, inputs, conditional, reviews)
    assert result["route_admission"]["status"] == "admitted"
    assert result["surface"]["route_finding"]["status"] == "conditional"


def test_missing_mismatched_and_reused_reviews_withhold_the_route():
    reviews, good = _reviews()
    for pair, reason in [
        ([reviews[0], None], "missing_review"),
        ([reviews[0], reviews[0]], "unbound_or_reused_review"),
        ([reviews[0], Capture("other", "0" * 64, reviews[1].response, "gpt-6-luna")], "unbound_or_reused_review"),
    ]:
        result = admit_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE, pair)
        assert result["route_admission"]["reviews"][1]["blockers"] == [reason]
        assert result["surface"] == PRIMARY

    bad = good | {"prerequisites": [
        good["prerequisites"][0] | {"scenario_quote": "The applicant refused a permit."}
    ]}
    supplied, _ = _reviews(second=bad)
    result = admit_route_finding(INPUTS, ORIGINAL, INPUTS, ROUTE, supplied)
    assert result["route_admission"]["reviews"][1]["blockers"] == ["unbound_prerequisite_fact"]
    assert result["surface"] == PRIMARY


@pytest.fixture
def extension():
    rule = "An appellant may ask the tribunal for more time after receiving permission to appeal."
    explain = "You must tell the tribunal why you need more time."
    notify = "You must also tell the other party in writing that you’re going to ask for an extension."
    deadline = "You must request an extension before the appeal period expires."
    scenario = "I received permission to appeal. The appeal period has not expired. I was hospitalized."
    inputs = request({"question": "Can I request an extension?", "scenario": scenario},
                     "\n".join((rule, explain, notify, deadline)))["inputs"]
    primary = {"status": "valid", "surface": {"answer": "yes", "rationale": "You can ask for an extension."}}
    finding = {"route": "Request more time for the appeal", "status": "available",
               "condition": "Explain why you need more time and notify the other party.",
               "policy_evidence": {"source": inputs["policy_id"], "quote": rule},
               "scenario_quote": "I received permission to appeal."}
    route = {"status": "valid", "route_finding_status": "bound", "surface": {"route_finding": finding}}
    vote = {"scope": "applicable", "coherence": "coherent", "coverage": "complete",
            "governing_rule": {"first": "p0001"}, "reason": "Permission and an open period are reported.",
            "prerequisites": [
                {"condition": "The appellant received permission", "policy_evidence": {"first": "p0001"},
                 "state": "established", "scenario_quote": {"first": "s0001"}},
                {"condition": "The appeal window is still open", "policy_evidence": {"first": "p0004"},
                 "state": "established", "scenario_quote": {"first": "s0002"}},
            ],
            "request_steps": ["step1", "step2"]}
    return (inputs, primary, inputs, route), vote, (explain, notify)


def _extension_pair(args, first, second, **extra_options):
    options = {"use_passage_ids": True, "separate_request_steps": True} | extra_options
    req = review_request(*args, **options)
    pin = digest(canonical(req))
    pair = [Capture(f"reviewer-{i}", pin, canonical(vote), "gpt-6-luna")
            for i, vote in enumerate((first, second))]
    return req, admit_route_finding(*args, pair, **options)


def test_available_request_preserves_future_steps_and_the_primary_answer(extension):
    args, vote, steps = extension
    req, result = _extension_pair(args, vote, vote)
    assert tuple(row["quote"] for row in req["inputs"]["request_step_options"].values()) == steps
    assert result["route_admission"]["status"] == "admitted"
    assert result["surface"] == args[1]["surface"] | {"route_finding": args[3]["surface"]["route_finding"]}
    for review in result["route_admission"]["reviews"]:
        assert tuple(row["quote"] for row in review["request_steps"].values()) == steps


def test_request_steps_cannot_waive_an_unknown_filing_deadline(extension):
    args, vote, _ = extension
    vote["prerequisites"][1].update(state="unreported", scenario_quote=None)
    _, result = _extension_pair(args, vote, vote)
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["reviews"][0]["blockers"] == ["unestablished_prerequisite"]


@pytest.mark.parametrize("actor", ["requester", "person"])
def test_duplicate_request_step_is_not_treated_as_an_unreported_eligibility_fact(extension, actor):
    args, vote, _ = extension
    vote["prerequisites"].append({
        "condition": f"The {actor} tells the tribunal why more time is needed.",
        "policy_evidence": {"first": "p0002"}, "state": "unreported", "scenario_quote": None,
    })
    _, result = _extension_pair(args, vote, vote)
    assert result["route_admission"]["status"] == "admitted"
    premise = result["route_admission"]["reviews"][0]["assessment"]["prerequisites"][-1]
    assert premise["state"] == "unreported"
    assert premise["also_recorded_as_request_step"] is True

    vote["prerequisites"][-1]["condition"] = "The tribunal has granted permission to appeal."
    _, result = _extension_pair(args, vote, vote)
    assert result["route_admission"]["reviews"][0]["blockers"] == ["unestablished_prerequisite"]


@pytest.mark.parametrize(("notice", "deadline_expired", "expected"), [
    ("I have not yet notified the other party.", False, "admitted"),
    ("I have not yet notified the other party.", True, "withheld"),
    ("I have not yet notified the tribunal.", False, "withheld"),
    ("I cannot notify the other party.", False, "withheld"),
])
@pytest.mark.parametrize("signed_review", [False, True], ids=["plain", "signed-with-polarity"])
def test_explicitly_pending_notice_does_not_waive_eligibility(
    extension, notice, deadline_expired, expected, signed_review,
):
    args, vote, _ = extension
    inputs, primary, _, route = args
    scenario = inputs["scenario"]
    if deadline_expired:
        scenario = scenario.replace("has not expired", "has expired")
        vote["prerequisites"][1]["state"] = "contradicted"
    inputs = inputs | {"scenario": f"{scenario} {notice}"}
    vote["prerequisites"].append({
        "condition": "The requester tells the other party in writing that they are going to ask for an extension.",
        "policy_evidence": {"first": "p0003"}, "state": "contradicted", "scenario_quote": {"first": "s0004"},
    })
    options = {}
    if signed_review:
        options = {"use_signed_prerequisites": "conditional_scope", "check_question_polarity": True}
        vote["rule_effect"] = "applies"
        vote["question_polarity"] = {
            "question": inputs["question"], "target_action": None,
            "yes_commitment": "The appellant may ask for an extension.",
            "rationale_conclusion": "yes", "rationale_quote": primary["surface"]["rationale"],
            "route_conclusion": "yes",
        }
        for premise in vote["prerequisites"]:
            premise.update(required_truth=True, question_fact_id=None)
    _, result = _extension_pair((inputs, primary, inputs, route), vote, vote, **options)
    assert result["route_admission"]["status"] == expected
    for review in result["route_admission"]["reviews"]:
        premise = review["assessment"]["prerequisites"][-1]
        assert premise["state"] == "contradicted"
        assert premise.get("also_recorded_as_request_step", False) == notice.startswith(
            "I have not yet notified the other party"
        )
        assert review["blockers"] == ([] if expected == "admitted" else ["unestablished_prerequisite"])
    if expected == "withheld":
        assert result["surface"] == primary["surface"]


@pytest.mark.parametrize(("steps", "blocker"), [
    (["step3"], "unbound_request_steps"),
    (["step1", "step1"], "unbound_request_steps"),
    (["step1"], "request_step_disagreement"),
])
def test_unbound_or_disputed_request_steps_withhold_the_route(extension, steps, blocker):
    args, vote, _ = extension
    _, result = _extension_pair(args, vote, vote | {"request_steps": steps})
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["reviews"][1]["blockers"] == [blocker]


def test_request_step_opt_in_leaves_other_route_contracts_unchanged():
    assert review_request(INPUTS, ORIGINAL, INPUTS, ROUTE, separate_request_steps=True) == (
        review_request(INPUTS, ORIGINAL, INPUTS, ROUTE)
    )
