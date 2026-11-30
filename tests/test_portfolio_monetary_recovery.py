import json

import pytest

from bench import portfolio_monetary_recovery as recovery
from bench.portfolio_compact import CandidateReply
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical


def original(packet, rationale="It is unclear whether the £90,000 threshold is met.", answer="abstain"):
    return select_guarded(packet, {"initial": CandidateReply(
        answer=answer, rationale=rationale, conditions=["Keep the business records."])})


def comparison(packet, chosen, *, observed="total taxable turnover", threshold="total taxable turnover",
               operator="gt", update=None):
    wire = recovery.request(packet, chosen)
    item = {
        "premise": "U1", "observed": "S1:1", "threshold": "P1:1", "observed_quantity": observed,
        "threshold_quantity": threshold, "relation": "compare", "operator": operator,
        "target_scope": "exact_target", "reason": "The quantities share a basis.",
    }
    return wire, canonical({"target": json.loads(wire)["target"], "findings": [item | (update or {})]})


def vat(question="Does my turnover cross the threshold?"):
    return Packet(question=question, scenario="My total taxable turnover for the last 12 months is just over ninety thousand pounds.",
                  policy="You must register if your total taxable turnover for the last 12 months goes over £90,000.")


def test_constructs_binding_and_replaces_only_the_open_clause():
    packet = vat()
    chosen = original(packet, "Keep your records. It is unclear whether the £90,000 threshold is met.")
    wire, raw = comparison(packet, chosen)
    assert "measures" not in json.loads(wire)
    result = recovery.run(packet, chosen, lambda data: raw if data == wire else pytest.fail("request changed"))
    assert result["selected"]["answer"] == "yes"
    assert result["selected"]["rationale"].startswith("Keep your records. The stated total taxable turnover")
    assert result["selected"]["conditions"] == chosen["conditions"]
    assert result["original"] == chosen
    binding = result["findings"][0]["binding"]["threshold_quantity"]
    assert packet.policy[binding["start"]:binding["end"]] == binding["quote"]


@pytest.mark.parametrize("question", [
    "Can I register?", "Do I have to register if I cross the threshold?", "Does crossing the threshold make me eligible?",
    "Does my profit cross the turnover threshold?",
    "Does turnover cross the threshold, and do I have to register?", "Does my turnover not exceed the threshold?",
])
def test_checked_local_result_cannot_decide_a_broader_or_inverted_question(question):
    packet = vat(question)
    chosen = original(packet)
    result = recovery.collect(packet, chosen, *comparison(packet, chosen))
    assert result["findings"][0]["status"] == "computed"
    assert result["selected"] == chosen


@pytest.mark.parametrize(("scenario", "policy", "observed", "threshold", "status"), [
    ("My profit was £90,000.", "Revenue must be over £90,000.", "profit", "Revenue", "different_measure"),
    ("My total turnover is £90,000.", "Taxable turnover must be over £90,000.", "turnover", "turnover",
     "unresolved_taxable_basis"),
    ("Combined income is £90,000.", "Individual income must be over £90,000.", "income", "income",
     "unresolved_ownership"),
    ("Weekly income is £90,000.", "Annual income must be over £90,000.", "income", "income", "unresolved_period"),
    ("Revenue is £90,000.", "Revenue must be over £90,000 including VAT.", "Revenue", "Revenue", "unresolved_vat_basis"),
    ("He has a lifetime allowance of £85,000.", "Pension savings must be over £90,000.",
     "lifetime", "savings", "different_measure"),
])
def test_withholds_even_when_proposed_quantity_words_are_exact(scenario, policy, observed, threshold, status):
    packet = Packet(question="Do I cross the threshold?", scenario=scenario, policy=policy)
    chosen = original(packet)
    result = recovery.collect(packet, chosen, *comparison(packet, chosen, observed=observed, threshold=threshold))
    assert result["findings"][0]["status"] == status
    assert result["selected"] == chosen


@pytest.mark.parametrize(("update", "status"), [
    ({"observed_quantity": "months"}, "unbound_quantity_span"),
    ({"observed_quantity": "taxable revenue"}, "unbound_quantity_span"),
    ({"threshold_quantity": "£90,000"}, "unbound_quantity_span"),
    ({"operator": "ge"}, "unbound_comparison"),
    ({"observed": "P1:1"}, "unbound_operands"),
])
def test_rejects_unsupported_associations(update, status):
    packet = vat()
    chosen = original(packet)
    result = recovery.collect(packet, chosen, *comparison(packet, chosen, update=update))
    assert result["findings"][0]["status"] == status
    assert result["selected"] == chosen


def test_report_unknown_from_a_real_bound_without_promoting():
    packet = Packet(question="Are my HSA contributions within the limit?",
                    scenario="My HSA contributions are at least four thousand four hundred dollars.",
                    policy="If eligible, you can contribute up to $4,400.")
    chosen = original(packet, "It is unclear whether my contributions stay within the $4,400 limit.")
    inputs = comparison(packet, chosen, observed="HSA contributions", threshold="contribute", operator="le")
    result = recovery.collect(packet, chosen, *inputs)
    assert result["decision"] == "indeterminate_bound"
    assert result["selected"]["answer"] == "abstain"
    assert "at least four thousand four hundred dollars" in result["selected"]["rationale"]


def test_computes_after_amount_and_preserves_supported_binary():
    packet = Packet(question="Do I meet the capital limit?",
                    scenario="My money, savings and investments are sixteen thousand pounds.",
                    policy="have £16,000 or less in money, savings and investments")
    chosen = original(packet, "It is unclear whether I meet the £16,000 capital limit.")
    inputs = comparison(packet, chosen, observed="money, savings and investments",
                        threshold="money, savings and investments", operator="le")
    assert recovery.collect(packet, chosen, *inputs)["selected"]["answer"] == "yes"
    supported = original(packet, "My capital is within the £16,000 limit.", answer="yes")
    assert recovery.run(packet, supported, lambda _: pytest.fail("binary dispatched"))["selected"] == supported


def test_preserves_on_missing_stale_or_conflicting_reply():
    packet = vat()
    chosen = original(packet)
    wire, raw = comparison(packet, chosen)
    assert recovery.collect(packet, chosen, wire, None)["selected"] == chosen
    assert recovery.collect(packet, chosen, wire + b" ", raw)["selected"] == chosen
    reply = json.loads(raw)
    reply["findings"].append(reply["findings"][0] | {"operator": "ge"})
    result = recovery.collect(packet, chosen, wire, canonical(reply))
    assert result["selected"] == chosen
    assert result["decision"] == "no_unique_checked_premise"


def test_wont_treat_negated_strict_amount_as_positive():
    packet = vat().model_copy(update={
        "scenario": "My total taxable turnover for the last 12 months was not reported to be over ninety thousand pounds."
    })
    chosen = original(packet)
    result = recovery.collect(packet, chosen, *comparison(packet, chosen))
    assert result["findings"][0]["status"] == "unresolved_negated_amount"
    assert result["selected"] == chosen
