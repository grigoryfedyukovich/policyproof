"""Collect independently bound route findings alongside whole-question answers."""

import pytest

from bench.portfolio_direct_contract import prepare, request
from bench.portfolio_fresh_selection import collect_batch
from bench.roadmap_full_inputs import canonical, policy_id

POLICY = "A shareholder may apply for a discretionary grant."
SCENARIO = "I was never a shareholder."
PACKET = {"question": "Can I obtain the assets?", "scenario": SCENARIO, "url": "original"}
PRIMARY = {"answer": "abstain", "gap": "Other routes are unsettled.", "rationale": "This condition is not met.",
           "evidence": {"source": policy_id(POLICY), "quote": POLICY}}
FINDING = {"route": "Discretionary grant as a shareholder", "status": "unavailable",
           "condition": "Applicant was a shareholder.", "scenario_quote": SCENARIO,
           "policy_evidence": {"source": policy_id(POLICY), "quote": POLICY}}


def collect(reply, *, opt_in=True):
    batch, = prepare({"c": PACKET}, {"original": POLICY}, with_route_status=opt_in)["batches"]
    identity, = batch["members"]
    raw = f"CASE {identity} ".encode() + canonical(reply)
    return collect_batch("direct", batch["members"], batch["wire"].encode(), raw)["cases"]["c"]


def test_route_unavailability_does_not_turn_broader_abstention_into_no():
    wire = request(PACKET, POLICY, with_route_status=True)
    route = wire["schema"]["properties"]["route_finding"]["anyOf"][0]
    assert route["properties"]["policy_evidence"]["properties"]["source"]["enum"] == [policy_id(POLICY)]
    assert "route_finding" in wire["schema"]["required"]
    assert "Use exactly answer" not in wire["instruction"]
    assert collect(PRIMARY | {"route_finding": FINDING}) == {
        "status": "valid", "surface": PRIMARY | {"route_finding": FINDING}, "route_finding_status": "bound",
    }
    yes = PRIMARY | {"answer": "yes", "gap": None}
    assert collect(yes | {"route_finding": FINDING})["surface"]["answer"] == "yes"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("scenario_quote", "I was a shareholder."),
        ("scenario_quote", None),
        ("policy_evidence", {"source": "S", "quote": SCENARIO}),
        ("policy_evidence", {"source": policy_id(POLICY), "quote": "Anyone may apply."}),
        ("status", "no"),
        ("condition", " "),
    ],
)
def test_invalid_route_finding_is_visible_and_preserves_valid_primary_response(field, value):
    failure = collect(PRIMARY | {"route_finding": FINDING | {field: value}})
    assert failure == {
        "status": "valid", "surface": PRIMARY | {"route_finding": None}, "route_finding_status": "invalid",
    }


def test_conditional_null_and_omitted_findings_have_distinct_receipts():
    conditional = FINDING | {"status": "conditional", "scenario_quote": None}
    assert collect(PRIMARY | {"route_finding": conditional})["surface"]["route_finding"] == conditional
    assert collect(PRIMARY | {"route_finding": None})["route_finding_status"] == "empty"
    assert collect(PRIMARY)["route_finding_status"] == "omitted"
    assert collect(PRIMARY, opt_in=False) == {"status": "valid", "surface": PRIMARY}
