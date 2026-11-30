import json

import pytest

from bench import portfolio_applicability as guard
from bench.portfolio_compact import CandidateReply
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical

PACKET = Packet(question="Can I appeal this notice?", scenario="I was hired to build the shed.",
                policy="Appeals\nOnly an owner or lawful occupier can appeal.")
ANSWER = ("Only an owner or lawful occupier can appeal. "
          "The scenario does not say whether I lawfully occupy the property.")


def selection(packet=PACKET, rationale=ANSWER):
    return select_guarded(packet, {"initial": CandidateReply(
        answer="no", rationale=rationale, conditions=["Anyone can ask about the procedure."])})


def review(*, update=None, selected=None):
    selected = selected or selection()
    wire = guard.request(PACKET, selected)
    return wire, canonical({
        "target": PACKET.question, "disposition": "needs_abstention", "passage": "U1",
        "references": [{"reference": "P2", "quote": "Only an owner or lawful occupier can appeal."},
                       {"reference": "S1", "quote": "I was hired to build the shed."}],
        "reason": "Being hired does not establish ownership or lawful occupation.",
    } | (update or {}))


def test_withholds_only_the_commitment_and_keeps_a_source_trace():
    selected = selection()
    wire, raw = review()
    assert json.loads(wire)["passages"]["U1"]["quote"] in selected["rationale"]
    result = guard.run(PACKET, selected, lambda sent: raw if sent == wire else pytest.fail("request changed"))
    assert result["decision"] == "withheld_commitment"
    assert result["selected"]["answer"] == "abstain"
    assert {name: result["selected"][name] for name in guard.SURFACE[1:]} == {
        name: selected[name] for name in guard.SURFACE[1:]}
    assert result["original"] == selected
    policy = result["review"]["bindings"][0]
    assert PACKET.policy[policy["start"]:policy["end"]] == policy["quote"]


@pytest.mark.parametrize(("update", "status"), [
    ({"target": "Can I appeal?"}, "unbound_target_or_reason"),
    ({"passage": "U9"}, "unbound_passage"),
    ({"references": [{"reference": "P2", "quote": "owner"}]}, "missing_case_or_policy_source"),
    ({"references": [{"reference": "P2", "quote": "Owners may appeal."}]}, "unbound_source"),
    ({"references": [{"reference": "P2", "quote": "owner"}, {"reference": "P2", "quote": "owner"}]},
     "duplicate_source"),
    ({"disposition": "keep"}, "unexpected_binding"),
    ({"disposition": "keep", "references": [], "passage": None}, "keep"),
    ({"disposition": "other_error", "references": [], "passage": None}, "other_error"),
])
def test_preserves_on_unbound_or_noncorrective_findings(update, status):
    selected = selection()
    result = guard.collect(PACKET, selected, *review(update=update))
    assert result["selected"] == selected
    assert result["review"]["status"] == status


@pytest.mark.parametrize("question", ["Are there appeal rights?", "Does the policy let anyone appeal?",
                                      "Which conditions apply, and can I appeal?"])
def test_preserves_general_and_compound_questions(question):
    packet = PACKET.model_copy(update={"question": question})
    selected = selection(packet)
    assert guard.run(packet, selected, lambda _: pytest.fail("unexpected dispatch"))["selected"] == selected


@pytest.mark.parametrize(("surface", "reason"), [
    ({"verification": "checked"}, "existing_source_support"),
    ({"source_trace": {"v1": {"status": "supported", "lanes": ["initial"]}}}, "existing_source_support"),
    ({"answer": "abstain"}, "no_binary_commitment"),
    ({"rationale": "I own the shed and can appeal."}, "no_explicit_case_uncertainty"),
])
def test_unqualified_or_source_verified_surfaces_skip(surface, reason):
    selected = selection() | surface
    result = guard.run(PACKET, selected, lambda _: pytest.fail("unexpected dispatch"))
    assert result["selected"] == selected
    assert result["route"]["reason"] == reason


def test_missing_stale_and_failed_transport_preserve_the_surface():
    selected = selection()
    wire, raw = review()
    assert guard.collect(PACKET, selected, wire + b" ", raw)["selected"] == selected
    assert guard.collect(PACKET, selected, wire, None)["selected"] == selected

    def failed(_):
        raise OSError("closed")

    result = guard.run(PACKET, selected, failed)
    assert result["selected"] == selected
    assert result["receipt"]["status"] == "transport_error"


@pytest.mark.parametrize("qualification", [
    "The case records the hiring, but does not say they own the property.",
    "The case records the hiring, but does not establish that they occupy the property.",
])
def test_route_sees_unknown_fact_after_a_supplied_fact(qualification):
    selected = selection(rationale=qualification)
    assert guard.route(PACKET, selected)["passages"]["U1"]["quote"] == qualification


@pytest.mark.parametrize("rationale", [
    "The policy does not say that a worker must notify their employer.",
    "The policy addresses other work. It does not say you must tell the employer.",
    "The guidance does not establish whether the employer can ask for advance notice.",
])
def test_policy_silence_cannot_trigger_missing_case_fact_review(rationale):
    result = guard.run(PACKET, selection(rationale=rationale), lambda _: pytest.fail("unexpected dispatch"))
    assert result["route"]["reason"] == "no_explicit_case_uncertainty"
