import json

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_monetary_premise import collect, request, route, run
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical


def selected(packet, rationale, conditions=()):
    return select_guarded(packet, {"initial": CandidateReply(answer="abstain", rationale=rationale, conditions=list(conditions))})


@pytest.mark.parametrize("transition", [". ", "; ", ", but "])
def test_settled_cap_does_not_trigger_when_another_premise_is_open(transition):
    packet = Packet(question="Do I need to pay tax?", scenario="I save £400 monthly.", policy="You can save up to £500 a month.")
    answer = selected(packet, f"The £400 contribution is within the £500 cap{transition}it is unclear when the shares are sold.")
    assert route(packet, answer) == {"status": "not_triggered", "reason": "no_unresolved_monetary_premise"}
    assert run(packet, answer, lambda _: pytest.fail("a skipped review dispatched"))["selected"] == answer


def test_anaphoric_basis_gets_a_bound_context_without_invented_measure_text():
    packet = Packet(question="Must I leave?", scenario="I expect revenue to increase to £200,000 next year.",
                    policy="Leave if your turnover is more than £230,000 (including VAT).")
    answer = selected(packet, "The rule uses £230,000 including VAT. It is unclear whether that threshold is met.")
    wire = request(packet, answer)
    payload = json.loads(wire)
    assert payload["premises"]["U1"]["quote"] == "It is unclear whether that threshold is met."
    assert payload["measures"] == {}
    raw = canonical({"findings": [{"premise": "U1", "observed": "S1:1", "threshold": "P1:1", "measure": None,
                                  "relation": "unresolved_basis", "operator": None, "reason": "VAT inclusion is unclear."}]})
    result = collect(packet, answer, wire, raw)
    finding, = result["findings"]
    assert finding["status"] == "unresolved_basis"
    assert finding["contexts"]["S1"]["text"] == packet.scenario
    assert finding["contexts"]["P1"]["text"] == packet.policy
    assert "result" not in finding
    assert result["selected"] == answer


@pytest.mark.parametrize(("update", "status"), [
    ({}, "computed"),
    ({"premise": "U99"}, "unbound_premise"),
    ({"threshold": "P99:1"}, "unbound_premise"),
    ({"observed": "S99:1"}, "unbound_operands"),
    ({"measure": "annual turnover"}, "unbound_measure_or_operator"),
    ({"operator": "gt"}, "unbound_comparison"),
    ({"relation": "unresolved_basis"}, "unexpected_comparison"),
])
def test_same_measure_requires_original_option_ids_and_checked_operator(update, status):
    packet = Packet(question="Can I apply?", scenario="My annual turnover is £90,000.",
                    policy="Applicants qualify if annual turnover is at most £100,000.")
    answer = selected(packet, "I cannot tell whether my annual turnover is at most £100,000.")
    wire = request(packet, answer)
    payload = json.loads(wire)
    assert payload["measures"]["M1"]["observed_phrase"] == "annual turnover"
    item = {"premise": "U1", "observed": "S1:1", "threshold": "P1:1", "measure": "M1", "relation": "same_measure",
            "operator": "le", "reason": "The annual turnover comparison addresses the unresolved requirement."}
    raw = canonical({"findings": [item | update]})
    result = run(packet, answer, lambda sent: raw if sent == wire else pytest.fail("request bytes changed"))
    finding, = result["findings"]
    assert finding["status"] == status
    assert result["selected"] == answer
    if status == "computed":
        assert finding["result"] == "true"
    else:
        assert "result" not in finding


@pytest.mark.parametrize("rule", [
    "Applicants qualify if weekly earnings are at most £100,000.",
    "Applicants qualify if annual earnings are at most £100,000 including VAT.",
])
def test_period_or_tax_basis_mismatch_cannot_create_same_measure_option(rule):
    packet = Packet(question="Can I apply?", scenario="My annual earnings are £90,000.", policy=rule)
    answer = selected(packet, "It is unclear whether the £100,000 limit applies.")
    wire = request(packet, answer)
    assert json.loads(wire)["measures"] == {}


def test_conditions_can_explicitly_link_threshold_to_the_missing_measure():
    packet = Packet(question="Can I qualify?", scenario="The lifetime allowance is £90,000.",
                    policy="You can qualify if your savings are no more than £100,000.")
    answer = selected(packet, "The policy depends on pension savings.",
                      ["Confirm that savings do not exceed the threshold; the policy states £100,000."])
    result = route(packet, answer)
    assert result["status"] == "triggered"
    assert result["premises"]["U1"]["field"] == "conditions:0"
