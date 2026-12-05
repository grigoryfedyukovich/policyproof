import json

import pytest

from bench.portfolio_abstention_guard import collect, request, run
from bench.portfolio_runtime import Packet
from bench.roadmap_full_inputs import canonical


@pytest.fixture
def captured():
    packet = Packet(question="Can I claim the fee refund?",
                    scenario="My permit was issued on 20 April.",
                    policy="You can claim a fee refund if your permit was issued before 1 May.")
    direct = {"answer": "abstain", "rationale": "The permit date needs checking.",
              "gap": "Whether the permit was issued before 1 May.", "evidence": None}
    compact = {"answer": "yes", "rationale": "The permit date of 20 April is before 1 May.",
               "conditions": ["The date is the issue date of the permit."], "uncertain": False, "criteria": None}
    surfaces = {"direct": direct, "compact": compact}
    wire = request(packet, surfaces)
    review = json.loads(wire)
    reply = {key: review[key] for key in ("change_id", "question", "gap", "answer")}
    reply.update(verdict="definitive", basis="reported_fact", reason="The reported date meets the cutoff.",
                 references=[{"reference": "P1", "quote": packet.policy},
                             {"reference": "S1", "quote": packet.scenario}])
    return packet, surfaces, wire, reply


def test_bound_definitive_review_releases_the_exact_captured_replacement(captured):
    packet, surfaces, wire, reply = captured
    seen = []

    def transport(offered):
        seen.append(offered)
        return canonical(reply)

    result = run(packet, surfaces, transport)
    assert seen == [wire]
    assert result["status"] == "reviewed_definitive"
    assert result["original"]["surface"] == surfaces["direct"]
    assert result["selected"] == {"answer": "yes", "lane": "compact", "surface": surfaces["compact"]}
    assert [r["source"] for r in result["references"]] == ["P", "S"]


@pytest.mark.parametrize("verdict", ["qualified", "unresolved"])
def test_qualified_or_unresolved_reviews_preserve_the_complete_abstention(captured, verdict):
    packet, surfaces, wire, reply = captured
    raw = canonical(reply | {"verdict": verdict, "basis": None, "references": []})
    result = collect(packet, surfaces, wire, raw)
    assert result["status"] == verdict
    assert result["selected"]["surface"] == surfaces["direct"]


def test_missing_or_mismatched_receipts_and_invented_facts_cannot_release(captured):
    packet, surfaces, wire, reply = captured
    raw = canonical(reply)
    cases = [
        (wire, None, "missing_review"),
        (wire, b"{}", "invalid_reply"),
        (wire + b"\n", raw, "unbound_request"),
        (wire, canonical(reply | {"change_id": "stale"}), "unbound_review"),
        (wire, canonical(reply | {"gap": "Some different premise"}), "unbound_review"),
        (wire, canonical(reply | {"question": "Could anyone apply?"}), "unbound_review"),
        (wire, canonical(reply | {"answer": "no"}), "unbound_review"),
        (wire, canonical(reply | {"references": reply["references"][:1]}), "missing_required_source"),
        (wire, canonical(reply | {"references": [*reply["references"][:1],
                                                   {"reference": "S1", "quote": "My permit was issued on 1 April."}]}),
         "unbound_reference"),
    ]
    for offered, response, why in cases:
        result = collect(packet, surfaces, offered, response)
        assert result["status"] == why
        assert result["selected"]["surface"] == surfaces["direct"]
    altered_case = packet.model_copy(update={"scenario": "My permit was issued on 2 May."})
    assert collect(altered_case, surfaces, wire, raw)["status"] == "unbound_request"


def test_routing_keeps_operational_fallback_separate_and_skips_uncertain_binaries(captured):
    packet, surfaces, _, _ = captured

    def unexpected(_wire):
        raise AssertionError("No review should be dispatched")

    for pool, lane, status in (
        (surfaces | {"direct": None}, "compact", "no_direct_abstention"),
        (surfaces | {"direct": surfaces["direct"] | {"answer": "no"}}, "direct", "no_direct_abstention"),
        (surfaces | {"direct": surfaces["direct"] | {"gap": None}}, "direct", "no_stated_gap"),
        (surfaces | {"compact": surfaces["compact"] | {"uncertain": True}}, "direct", "replacement_declares_uncertainty"),
        (surfaces | {"compact": None}, "direct", "no_binary_replacement"),
    ):
        result = run(packet, pool, unexpected)
        assert result["status"] == status
        assert result["selected"]["lane"] == lane


def test_transport_error_keeps_the_abstention(captured):
    packet, surfaces, _, _ = captured

    def broken(_wire):
        raise OSError("capture unavailable")

    result = run(packet, surfaces, broken)
    assert result["status"] == "transport_error"
    assert result["selected"]["surface"] == surfaces["direct"]
