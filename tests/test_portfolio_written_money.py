import json

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_monetary_premise import collect, request, route
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.portfolio_written_money import scan
from bench.roadmap_full_inputs import canonical


@pytest.mark.parametrize(("text", "unit", "number", "bound", "qualifier"), [
    ("just over fifty thousand pounds", "£", "50000", "gt", "just over"),
    ("at most one hundred and twenty-five euros", "€", "125", "le", "at most"),
    ("two million three hundred thousand and one dollars", "$", "2300001", "exact", None),
    ("a thousand pounds sterling", "£", "1000", "exact", None),
    ("£5,000 or more", "£", "5000", "ge", "or more"),
    ("below ninety-nine pounds", "£", "99", "lt", "below"),
    ("approximately fifty thousand pounds", "£", "50000", "indeterminate", "approximately"),
    ("fifty thousand pounds or so", "£", "50000", "indeterminate", "or so"),
    ("twenty pounds and fifty pence", "£", "20", "indeterminate", "and fifty pence"),
    ("not quite over fifty thousand pounds", "£", "50000", "indeterminate", "not quite"),
    ("£123456789012345678.123456789012345678", "£", "123456789012345678.123456789012345678", "exact", None),
])
def test_written_amount_preserves_source_and_bound(text, unit, number, bound, qualifier):
    amount, = scan(text)
    record = amount.record("S1")
    assert (record["unit"], record["number"], record["bound"], record["qualifier"]) == (unit, number, bound, qualifier)
    assert text[record["start"]:record["end"]] == record["literal"]


@pytest.mark.parametrize("text", [
    "fifty fifty pounds", "one point five million pounds", "half a million pounds", "minus fifty pounds",
    "forty to fifty thousand pounds", "£50k", "£1.2 million",
])
def test_incomplete_or_unsupported_notation_is_not_a_different_amount(text):
    assert scan(text) == []


def fixture(scenario, policy):
    packet = Packet(question="Can I apply?", scenario=scenario, policy=policy)
    captured = CandidateReply(answer="abstain", rationale="It is unclear whether the £50,000 limit applies.")
    return packet, select_guarded(packet, {"initial": captured})


def review(packet, answer, *, measure="M1", relation="same_measure", operator="le"):
    wire = request(packet, answer)
    reply = {"premise": "U1", "observed": "S1:1", "threshold": "P1:1", "measure": measure,
             "relation": relation, "operator": operator, "reason": "Check the amount and basis in the two cited sources."}
    return collect(packet, answer, wire, canonical({"findings": [reply]}))


@pytest.mark.parametrize(("text", "status", "outcome"), [
    ("fifty thousand pounds", "computed", "true"),
    ("just over fifty thousand pounds", "computed", "false"),
    ("at least fifty thousand pounds", "computed", "unknown"),
    ("up to fifty thousand pounds", "computed", "true"),
    ("around fifty thousand pounds", "unbound_measure_or_operator", None),
    ("£49,000 to 51,000", "indeterminate_amount", None),
])
def test_words_and_one_sided_bounds_are_checked_without_changing_the_answer(text, status, outcome):
    packet, answer = fixture(f"My annual turnover is {text}.",
                             "Applicants qualify if annual turnover is at most fifty thousand pounds.")
    result = review(packet, answer)
    finding, = result["findings"]
    assert finding["status"] == status
    assert finding.get("result") == outcome
    assert result["selected"] == answer


def test_household_income_does_not_bind_to_individual_income():
    packet, answer = fixture("Our combined income is just over fifty thousand pounds.",
                             "Applicants qualify if individual income is at most £50,000.")
    payload = json.loads(request(packet, answer))
    assert payload["observed"]["S1:1"]["bound"] == "gt"
    assert payload["measures"] == {}
    result = review(packet, answer, measure=None, relation="different_measure", operator=None)
    assert result["findings"][0]["status"] == "different_measure"
    assert "result" not in result["findings"][0]


def test_negated_comparator_cannot_be_rebound_as_positive():
    packet, answer = fixture("My annual turnover is fifty thousand pounds.",
                             "Applicants qualify if annual turnover is not over £50,000.")
    compared = review(packet, answer, operator="gt")
    assert compared["findings"][0]["status"] == "unbound_comparison"
    assert route(packet, answer, written=False)["status"] == "not_triggered"
