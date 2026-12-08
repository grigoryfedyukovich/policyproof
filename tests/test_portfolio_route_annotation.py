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
