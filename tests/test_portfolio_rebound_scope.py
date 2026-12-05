import json

import pytest

from bench.portfolio_case_records import INSTRUCTION as RECORD_INSTRUCTION
from bench.portfolio_rebound_scope import UNRESOLVED_GAP, collect, confirmation_request, request, run
from bench.portfolio_runtime import Packet
from bench.roadmap_full_inputs import canonical, policy_id


@pytest.fixture
def rebound_case():
    packet = Packet(question="Will the agency reject my application?",
                    scenario="My conviction was six years ago.",
                    policy="When deciding, the agency considers:\nconvictions in the last four years.")
    direct = {"answer": "no", "rationale": "My conviction falls outside the four-year period. The agency will approve me.",
              "gap": None, "evidence": {"source": policy_id(packet.policy), "quote": packet.policy}}
    captures = {
        "direct": {"status": "valid", "surface": direct,
                   "citation_rebind": {"method": "whitespace_only", "submitted_quote": packet.policy.replace("\n", " ")}},
        "compact": {"status": "valid", "surface": {"answer": "yes", "rationale": "The agency will reject it."}},
    }
    wire = request(packet, captures["direct"])
    body = json.loads(wire)
    review = {"candidate_id": body["candidate_id"], "question": packet.question, "verdict": "partial_supported",
              "retain": ["R1"], "uses_reported_facts": True, "reason": "The window settles only one factor.",
              "references": [{"reference": "P", "quote": packet.policy},
                             {"reference": "S", "quote": packet.scenario}]}
    return packet, captures, wire, review


def test_rebound_qualification_copies_only_the_selected_supported_sentence(rebound_case):
    packet, captures, wire, review = rebound_case
    calls = []

    def transport(offered):
        calls.append(offered)
        return canonical(review)

    result = run(packet, captures, transport)
    assert calls == [wire]
    original = captures["direct"]["surface"]
    assert result["status"] == "qualified_partial"
    assert result["original"]["surface"] == original
    assert result["selected"] == {"answer": "abstain", "lane": "direct", "surface": original | {
        "answer": "abstain", "rationale": "My conviction falls outside the four-year period.", "gap": UNRESOLVED_GAP,
    }}
    assert {item["source"] for item in result["references"]} == {"P", "S"}


@pytest.mark.parametrize("verdict", ["whole_supported", "unresolved"])
def test_other_scope_verdicts_preserve_original_selection(rebound_case, verdict):
    packet, captures, wire, review = rebound_case
    reply = canonical(review | {"verdict": verdict, "retain": [], "references": [], "uses_reported_facts": False})
    result = collect(packet, captures, wire, reply)
    assert result["status"] == verdict
    assert result["selected"] == result["original"]


def test_scope_qualification_rejects_stale_or_unbound_reviews(rebound_case):
    packet, captures, wire, review = rebound_case
    for changes, status in (
        ({"question": "Does the four-year window apply?"}, "unbound_review"),
        ({"candidate_id": "stale"}, "unbound_review"),
        ({"retain": ["R1", "R1"]}, "unbound_passage"),
        ({"retain": ["Made up text"]}, "unbound_passage"),
        ({"references": [{"reference": "S", "quote": packet.scenario}]}, "missing_policy_source"),
        ({"references": [{"reference": "P", "quote": packet.policy}]}, "missing_reported_context"),
        ({"references": [{"reference": "P", "quote": "No conviction matters."}]}, "unbound_source"),
    ):
        result = collect(packet, captures, wire, canonical(review | changes))
        assert result["status"] == status and result["selected"] == result["original"]
    result = collect(packet, captures, wire + b"\n", canonical(review))
    assert result["status"] == "unbound_request"
    assert collect(packet, captures, wire)["status"] == "missing_review"


def test_exact_sentence_selectors_rebind_to_unique_passage_ids(rebound_case):
    packet, captures, wire, review = rebound_case
    text = json.loads(wire)["passages"]["R1"]
    raw = canonical(review | {"retain": [text]})
    result = collect(packet, captures, wire, raw)
    assert result["status"] == "qualified_partial" and result["retained_ids"] == ["R1"]
    assert result["review"]["retain"] == [text]
    mixed_duplicate = canonical(review | {"retain": ["R1", text]})
    assert collect(packet, captures, wire, mixed_duplicate)["status"] == "unbound_passage"
    partial = canonical(review | {"retain": [text[:-1]]})
    assert collect(packet, captures, wire, partial)["status"] == "unbound_passage"
    captures["direct"]["surface"]["rationale"] = f"{text} {text}"
    repeated_wire = request(packet, captures["direct"])
    offered = json.loads(repeated_wire)
    ambiguous = canonical(review | {"candidate_id": offered["candidate_id"], "retain": [text]})
    assert collect(packet, captures, repeated_wire, ambiguous)["status"] == "unbound_passage"


@pytest.fixture
def trim_case(rebound_case):
    packet, captures, _, prior = rebound_case
    packet = packet.model_copy(update={"question": "Was my conviction within the four-year period?"})
    original = captures["direct"]["surface"]
    original["rationale"] = (
        "My conviction was six years ago. The policy considers convictions in the last four years; "
        "the agency will approve me."
    )
    wire = request(packet, captures["direct"], allow_binary_trim=True)
    body = json.loads(wire)
    assert body["trim_prefixes"] == {"R2a": "The policy considers convictions in the last four years"}
    review = prior | {"candidate_id": body["candidate_id"], "question": packet.question,
                      "verdict": "binary_supported_trim", "kept_answer": "no", "retain": ["R2a", "R1"],
                      "reason": "The dates settle the period, and approval is outside the question."}
    return packet, captures, wire, review


def test_scope_review_proposes_trim_and_waits_for_whole_question_confirmation(trim_case):
    packet, captures, wire, review = trim_case
    original = captures["direct"]["surface"]
    result = collect(packet, captures, wire, canonical(review), allow_binary_trim=True)
    assert result["status"] == "trim_confirmation_pending"
    assert result["original"]["surface"] == original
    assert result["selected"]["answer"] == "abstain"
    assert result["proposed"] == {"answer": "no", "lane": "direct", "surface": original | {
        "rationale": "My conviction was six years ago. The policy considers convictions in the last four years.",
    }}
    for patch, status in (
        ({"kept_answer": "yes"}, "unbound_polarity"),
        ({"kept_answer": None}, "unbound_polarity"),
        ({"retain": ["R2", "R2a"]}, "overlapping_passages"),
        ({"retain": ["R1", "R2"]}, "unchanged_rationale"),
        ({"verdict": "partial_supported"}, "unexpected_polarity"),
        ({"verdict": "partial_supported", "kept_answer": None}, "unbound_passage"),
    ):
        result = collect(packet, captures, wire, canonical(review | patch), allow_binary_trim=True)
        assert result["status"] == status and result["selected"] == result["original"]
    baseline = request(packet, captures["direct"])
    assert "trim_prefixes" not in json.loads(baseline)
    assert collect(packet, captures, wire, canonical(review))["status"] == "unbound_request"
    assert collect(packet, captures, baseline, canonical(review))["status"] == "invalid_reply"


def _followup(trim_case):
    packet, captures, wire, review = trim_case
    pending = collect(packet, captures, wire, canonical(review), allow_binary_trim=True)
    proposed = pending["proposed"]["surface"]
    confirmation = confirmation_request(packet, proposed)
    (row,) = json.loads(confirmation.removeprefix(RECORD_INSTRUCTION))["rows"]
    payload = row["request"]
    assert "review" not in payload
    assert "change_id" not in payload
    assert payload["proposed"] == proposed
    reply = {"question": packet.question, "answer": proposed["answer"], "verdict": "settled",
             "support": {"basis": "reported_facts", "policy_quote": packet.policy,
                         "reported_facts": [{"source": "scenario", "quote": packet.scenario}]},
             "reason": "The reported date resolves the requested time-window question."}
    return pending, confirmation, reply


def _framed(wire, reply):
    (row,) = json.loads(wire.removeprefix(RECORD_INSTRUCTION))["rows"]
    return b"CASE " + row["id"].encode() + b" " + canonical(reply)


def test_independent_confirmation_admits_only_the_exact_supported_polarity(trim_case):
    packet, captures, wire, review = trim_case
    pending, confirmation, reply = _followup(trim_case)
    calls = []

    def scope_transport(offered):
        calls.append(offered)
        return canonical(review)

    def source_transport(offered):
        calls.append(offered)
        return _framed(confirmation, reply)

    result = run(packet, captures, scope_transport, allow_binary_trim=True, confirmation_transport=source_transport)
    assert calls == [wire, confirmation]
    assert result["status"] == "trimmed_binary"
    assert result["selected"] == pending["proposed"]
    assert {entry["source"] for entry in result["confirmation_references"]} == {"P", "S"}


def test_confirmation_keeps_narrower_supported_rationale_as_abstention(trim_case):
    packet, captures, wire, review = trim_case
    pending, confirmation, reply = _followup(trim_case)
    outcome = collect(packet, captures, wire, canonical(review), allow_binary_trim=True,
                      confirmation_wire=confirmation, confirmation_raw=_framed(confirmation, reply | {"verdict": "limited"}))
    assert outcome["status"] == "confirmed_partial"
    assert outcome["selected"]["surface"] == pending["proposed"]["surface"] | {
        "answer": "abstain", "gap": UNRESOLVED_GAP,
    }


def test_confirmation_restores_unique_whitespace_only_source_quotes(trim_case):
    packet, captures, wire, review = trim_case
    _, confirmation, reply = _followup(trim_case)
    submitted = packet.policy.replace("\n", " ")
    support = reply["support"] | {"policy_quote": submitted}
    outcome = collect(packet, captures, wire, canonical(review), allow_binary_trim=True,
                      confirmation_wire=confirmation, confirmation_raw=_framed(confirmation, reply | {"support": support}))
    assert outcome["status"] == "trimmed_binary"
    binding = outcome["confirmation_references"][0]
    assert binding["quote"] == packet.policy and binding["submitted_quote"] == submitted


def test_missing_or_unbound_confirmation_withholds_the_proposed_binary(trim_case):
    packet, captures, wire, review = trim_case
    pending, confirmation, reply = _followup(trim_case)
    valid = _framed(confirmation, reply)
    other_confirmation = confirmation_request(packet, pending["proposed"]["surface"] | {"rationale": "Changed."})
    missing_facts = reply["support"] | {"reported_facts": []}
    missing_policy = {key: val for key, val in reply["support"].items() if key != "policy_quote"}
    bad_fact = reply["support"] | {"reported_facts": [{"source": "scenario", "quote": "It happened yesterday."}]}
    unresolved = {key: value for key, value in reply.items() if key != "support"} | {"verdict": "unresolved"}
    for offered, response, status in (
        (confirmation, None, "missing_trim_confirmation"),
        (confirmation, b"{}", "confirmation_record_missing"),
        (confirmation, _framed(confirmation, {}), "invalid_confirmation_reply"),
        (confirmation + b"\n", valid, "unbound_confirmation_request"),
        (confirmation, _framed(other_confirmation, reply), "confirmation_record_missing"),
        (confirmation, valid + b"\n" + valid, "confirmation_record_ambiguous_duplicate"),
        (confirmation, _framed(confirmation, reply | {"answer": "yes"}), "unbound_confirmation"),
        (confirmation, _framed(confirmation, reply | {"question": "Will my application be rejected?"}), "unbound_confirmation"),
        (confirmation, _framed(confirmation, reply | {"change_id": "extra"}), "invalid_confirmation_reply"),
        (confirmation, _framed(confirmation, reply | {"support": missing_facts}), "invalid_confirmation_reply"),
        (confirmation, _framed(confirmation, reply | {"support": missing_policy}), "invalid_confirmation_reply"),
        (confirmation, _framed(confirmation, reply | {"support": bad_fact}), "confirmation_unbound_source"),
        (confirmation, _framed(confirmation, unresolved), "trim_unresolved"),
    ):
        result = collect(packet, captures, wire, canonical(review), allow_binary_trim=True,
                         confirmation_wire=offered, confirmation_raw=response)
        assert result["status"] == status and result["selected"] == pending["selected"]


def test_non_rebound_and_failed_captures_do_not_request_scope_review(rebound_case):
    packet, captures, _, _ = rebound_case
    direct = captures["direct"]

    def transport(_wire):
        raise AssertionError("Scope review is ineligible")

    exact = dict(direct)
    exact.pop("citation_rebind")
    stale = direct | {"citation_rebind": {"method": "whitespace_only", "submitted_quote": "invented"}}
    for capture, status, lane in (
        (exact, "no_citation_rebind", "direct"),
        (stale, "unbound_citation_rebind", "direct"),
        ({"status": "failure", "surface": None}, "no_direct_binary", "compact"),
    ):
        result = run(packet, captures | {"direct": capture}, transport)
        assert result["status"] == status and result["selected"]["lane"] == lane
