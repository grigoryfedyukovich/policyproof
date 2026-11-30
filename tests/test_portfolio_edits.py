import json

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_edits import collect, request
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical, digest


@pytest.fixture
def example():
    packet = Packet(question="Can I apply?", scenario="I made the transfer.", policy=(
        "Recipients of a transfer can apply.\n"
        "A sender can apply if they hold a permit."
    ))
    candidate = CandidateReply(answer="abstain", rationale="I made the transfer. Anyone can apply.",
                               criteria="An application form is available.", conditions=["This is the sender route."])
    selected = select_guarded(packet, {"initial": candidate})
    edit = {"target": packet.question, "field": "rationale", "original": "Anyone can apply.",
            "proposed": "A sender can apply if they hold a permit.", "reason": "The sender route requires a permit.",
            "evidence": [{"reference": "P2", "quote": "A sender can apply if they hold a permit."}]}
    return packet, selected, edit


def test_edit_produces_a_bound_draft_without_changing_selection(example):
    packet, selected, edit = example
    original = canonical(selected)
    wire = request(packet, selected)
    result = collect(packet, selected, wire, canonical({"edits": [edit]}))
    proposal, = result["proposals"]
    assert proposal["status"] == "bound"
    assert canonical(result["selected"]) == original
    assert proposal["draft"]["rationale"] == "I made the transfer. A sender can apply if they hold a permit."
    assert proposal["draft"]["answer"] == selected["answer"] == "abstain"
    assert proposal["draft"]["criteria"] == selected["criteria"]
    assert proposal["draft"]["conditions"] == selected["conditions"]
    assert json.loads(wire)["answer"]["rationale"] == selected["rationale"]
    binding, = proposal["evidence"]
    assert packet.policy[binding["start"]:binding["end"]] == binding["quote"]
    proposal["draft"]["conditions"].append("Only the draft changes.")
    assert canonical(result["selected"]) == original


@pytest.mark.parametrize(("update", "status"), [
    ({"target": "Will I receive a permit?"}, "unbound_target"),
    ({"original": "An applicant can apply."}, "unbound_original"),
    ({"evidence": [{"reference": "P2", "quote": "sends the funds"}]}, "unbound_source"),
    ({"evidence": [{"reference": "S1", "quote": "I made the transfer."}]}, "missing_policy_source"),
    ({"field": "answer", "proposed": "yes"}, "invalid_edit"),
    ({"field": "conditions", "original": None, "proposed": "This is the sender route."}, "duplicate_condition"),
    ({"proposed": "Anyone can apply."}, "unchanged"),
])
def test_invalid_proposal_does_not_erase_a_valid_sibling(example, update, status):
    packet, selected, edit = example
    result = collect(packet, selected, request(packet, selected), canonical({"edits": [edit | update, edit]}))
    assert [item["status"] for item in result["proposals"]] == [status, "bound"]
    assert result["selected"] == selected


def test_new_condition_is_independent_of_other_edits_and_reply_is_request_bound(example):
    packet, selected, edit = example
    add = edit | {"field": "conditions", "original": None}
    wire = request(packet, selected)
    raw = canonical({"edits": [edit, add]}) + b"}"
    result = collect(packet, selected, wire, raw)
    assert result["receipt"]["accepted_prefix_sha256"] == digest(raw[:-1])
    first, second = result["proposals"]
    assert first["draft"]["conditions"] == selected["conditions"]
    assert second["draft"]["conditions"] == [*selected["conditions"], add["proposed"]]
    assert second["draft"]["rationale"] == selected["rationale"]
    stale = collect(packet, selected, wire + b"\n", raw)
    assert stale["receipt"]["status"] == "unbound_request"
    assert stale["proposals"] == []
    assert stale["selected"] == selected
