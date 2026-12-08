"""Bind exact reviewer citations to case-local passages without changing admission."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import request
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.portfolio_route_review_references import PassageCatalogue, PassageRef
from bench.roadmap_full_inputs import canonical, digest

POLICY = "Registered route\r\n\r\nA permit is required. Bring the permit to the appointment."
CASE = {"question": "Can I enter?", "scenario": "I do not have a permit. I booked an appointment."}
INPUTS = request(CASE, POLICY)["inputs"]
PRIMARY = {"status": "valid", "surface": {"answer": "abstain", "rationale": "Other routes are unresolved.",
                                          "gap": "Another route.", "evidence": None}}
ROUTE = {
    "status": "valid", "route_finding_status": "bound", "surface": {"route_finding": {
        "route": "registered route", "condition": "Have a permit", "status": "unavailable",
        "policy_evidence": {"source": INPUTS["policy_id"], "quote": "A permit is required."},
        "scenario_quote": "I do not have a permit.",
    }},
}
REVIEW = {
    "coherence": "coherent", "scope": "applicable", "coverage": "complete",
    "governing_rule": {"first": "p0001", "last": "p0002"},
    "prerequisites": [{"condition": "Has a permit", "state": "contradicted", "scenario_quote": {"first": "s0001"},
                       "policy_evidence": {"first": "p0002"}}],
    "reason": "The reported fact closes this route and leaves the original question open.",
}


def test_range_resolves_exact_original_text_across_a_blank_line():
    catalogue = PassageCatalogue(INPUTS)
    refs = review_request(INPUTS, PRIMARY, INPUTS, ROUTE, use_passage_ids=True)
    assert refs["inputs"]["policy"].replace("[p0001] ", "").replace("[p0002] ", "").replace("[p0003] ", "") == POLICY
    assert catalogue.resolve(PassageRef(first="p0001", last="p0002")) == {
        "source": INPUTS["policy_id"], "quote": "Registered route\r\n\r\nA permit is required.",
    }
    definitions = refs["schema"]["$defs"]
    assert definitions["PolicyPassage"]["properties"]["first"]["enum"] == ["p0001", "p0002", "p0003"]
    assert definitions["ScenarioPassage"]["properties"]["first"]["enum"] == ["s0001", "s0002"]
    legacy = review_request(INPUTS, PRIMARY, INPUTS, ROUTE)
    assert legacy["inputs"]["policy"] == POLICY
    assert legacy["inputs"]["scenario"] == CASE["scenario"]


def test_range_cannot_cross_sources_reverse_order_or_use_other_field_domain():
    packet = INPUTS | {"evidence": [{"candidate_id": "supplement", "text": "See an alternate route.",
                                    "source_url": "https://example.test/other"}]}
    catalogue = PassageCatalogue(packet)
    for ref in (PassageRef(first="p0003", last="p0004"), PassageRef(first="p0002", last="p0001"),
                PassageRef(first="p9999"), PassageRef(first="p0001", last=""), PassageRef(first="s0001")):
        with pytest.raises(ValueError, match="invalid route review passage reference"):
            catalogue.resolve(ref)
    with pytest.raises(ValueError, match="invalid route review passage reference"):
        catalogue.resolve(PassageRef(first="p0001"), scenario=True)


def test_indexed_review_reuses_existing_gate_and_cannot_be_replayed_as_legacy():
    indexed = review_request(INPUTS, PRIMARY, INPUTS, ROUTE, use_passage_ids=True)
    reviews = [Capture(name, digest(canonical(indexed)), canonical(REVIEW), "gpt-6-luna") for name in ("a", "b")]
    result = admit_route_finding(INPUTS, PRIMARY, INPUTS, ROUTE, reviews, use_passage_ids=True)
    assert result["route_admission"]["status"] == "admitted"
    assert result["surface"] == PRIMARY["surface"] | {"route_finding": ROUTE["surface"]["route_finding"]}
    assert result["route_admission"]["reviews"][0]["assessment"]["prerequisites"][0]["scenario_quote"] == (
        "I do not have a permit."
    )
    legacy = admit_route_finding(INPUTS, PRIMARY, INPUTS, ROUTE, reviews)
    assert legacy["route_admission"]["reviews"][0]["blockers"] == ["unbound_or_reused_review"]
    contrary = Capture("b", reviews[1].request_sha256, canonical(REVIEW | {"coherence": "contrary"}), "gpt-6-luna")
    blocked = admit_route_finding(INPUTS, PRIMARY, INPUTS, ROUTE, [reviews[0], contrary], use_passage_ids=True)
    assert blocked["surface"] == PRIMARY["surface"]
    assert blocked["route_admission"]["reviews"][1]["blockers"] == ["conflicts_with_primary"]
    foreign = canonical(REVIEW | {"governing_rule": {"first": "p9999"}})
    wrong = Capture("b", reviews[1].request_sha256, foreign, "gpt-6-luna")
    blocked = admit_route_finding(INPUTS, PRIMARY, INPUTS, ROUTE, [reviews[0], wrong], use_passage_ids=True)
    assert blocked["surface"] == PRIMARY["surface"]
    assert blocked["route_admission"]["reviews"][1]["blockers"] == ["unbound_passage_reference"]
