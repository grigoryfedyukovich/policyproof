import json

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_numeric_review import collect, request, route, run
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical


def sample(*, facts="My annual turnover is £90,000.", rule="Applicants qualify if annual turnover is at most £100,000.",
           rationale="The annual turnover limit is £100,000. I cannot tell whether the requirement is met.", answer="abstain"):
    packet = Packet(question="Can I apply?", scenario=facts, policy=rule)
    candidate = CandidateReply(answer=answer, rationale=rationale)
    return packet, select_guarded(packet, {"initial": candidate})


@pytest.mark.parametrize(("facts", "rule", "rationale", "answer", "reason"), [
    ("My annual turnover is $90,000.", "Applicants qualify if annual turnover is at most £100,000.",
     "The annual turnover limit is £100,000.", "abstain", "no_source_amount_and_matching_policy_bound"),
    ("My annual turnover is £90,000.", "The annual turnover amount is £100,000.",
     "The figure is £100,000.", "abstain", "no_source_amount_and_matching_policy_bound"),
    ("My annual turnover is £90,000.", "Applicants qualify if annual turnover is at most £100,000.",
     "The figure is £100,000.", "yes", "no_binary_abstention"),
    ("My annual turnover is £90,000.", "Applicants qualify if annual turnover is at most £100,000.",
     "The figure is unresolved.", "abstain", "no_written_threshold_in_answer"),
    ("My annual turnover is £9 million.", "Applicants qualify if annual turnover is at most £100,000.",
     "The figure is £100,000.", "abstain", "no_source_amount_and_matching_policy_bound"),
    ("My annual turnover is −£90,000.", "Applicants qualify if annual turnover is at most £100,000.",
     "The figure is £100,000.", "abstain", "no_source_amount_and_matching_policy_bound"),
])
def test_numeric_route_bounds_dispatch(facts, rule, rationale, answer, reason):
    packet, selected = sample(facts=facts, rule=rule, rationale=rationale, answer=answer)
    assert route(packet, selected) == {"status": "not_triggered", "reason": reason}
    with pytest.raises(ValueError, match=reason):
        request(packet, selected)


def reply(packet, wire, **updates):
    payload = json.loads(wire)
    return canonical({"target": packet.question, "findings": [{
        "observed": next(iter(payload["observed"])), "threshold": next(iter(payload["thresholds"])),
        "observed_measure": "annual turnover", "threshold_measure": "annual turnover",
        "relation": "same_measure", "operator": "le", "reason": "Both sources refer to annual turnover.",
    } | updates]})


@pytest.mark.parametrize(("facts", "result"), [
    ("My annual turnover is £90,000.", "true"),
    ("My annual turnover is £100,000.", "true"),
    ("My annual turnover is £100,000.01.", "false"),
])
def test_same_measure_reuses_exact_decimal_comparison_without_changing_answer(facts, result):
    packet, selected = sample(facts=facts)
    wire = request(packet, selected)
    output = collect(packet, selected, wire, reply(packet, wire))
    assert output["receipt"]["status"] == "accepted"
    assert output["findings"][0]["status"] == "computed"
    assert output["findings"][0]["result"] == result
    assert output["selected"] == selected


def test_allowance_is_not_savings_even_with_matching_currency():
    packet, selected = sample(facts="My lifetime allowance is £90,000.",
                              rule="Applicants qualify if pension savings are at most £100,000.")
    wire = request(packet, selected)
    raw = reply(packet, wire, observed_measure="lifetime allowance", threshold_measure="pension savings",
                relation="different_measure", operator=None)
    output = collect(packet, selected, wire, raw)
    assert output["findings"][0]["status"] == "different_measure"
    assert "result" not in output["findings"][0]
    assert output["selected"]["answer"] == "abstain"


@pytest.mark.parametrize(("updates", "status"), [
    ({"observed": "P1:1"}, "unbound_operands"),
    ({"operator": "gt"}, "unbound_comparison"),
    ({"observed_measure": "turnover", "threshold_measure": "turnover"}, "unbound_measures"),
    ({"threshold_measure": "mortgage balance"}, "unbound_measures"),
    ({"relation": "unclear", "operator": None}, "unresolved_measure_or_operator"),
])
def test_bad_binding_yields_no_arithmetic(updates, status):
    packet, selected = sample()
    wire = request(packet, selected)
    output = collect(packet, selected, wire, reply(packet, wire, **updates))
    assert output["findings"][0]["status"] == status
    assert "result" not in output["findings"][0]


def test_context_rejects_a_range_and_preserves_the_stale_request_fallback():
    packet, selected = sample(facts="My annual turnover is £90,000 to £110,000.")
    wire = request(packet, selected)
    raw = reply(packet, wire)
    output = collect(packet, selected, wire, raw)
    assert output["findings"][0]["status"] == "ambiguous_amount_line"
    stale = collect(packet, selected, wire + b"\n", raw)
    assert stale["receipt"]["status"] == "unbound_request"
    assert stale["findings"] == []
    assert stale["selected"] == selected


def test_numeric_runner_skips_ineligible_answers_and_dispatches_one_exact_request():
    calls = []

    def transport(wire):
        calls.append(wire)
        raise TimeoutError

    packet, selected = sample(answer="yes")
    assert run(packet, selected, transport)["receipt"]["status"] == "not_triggered"
    assert calls == []
    packet, selected = sample()
    output = run(packet, selected, transport)
    assert calls == [request(packet, selected)]
    assert output["receipt"]["status"] == "transport_error"
    assert output["selected"] == selected
    assert output["findings"] == []
