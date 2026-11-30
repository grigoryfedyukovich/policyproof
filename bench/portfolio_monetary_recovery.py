"""Construct source-bound monetary comparisons and resolve direct threshold questions."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import Field

from bench import portfolio_monetary_premise as premise
from bench import portfolio_numeric_review as numeric
from bench import portfolio_written_money as money
from bench.portfolio_compact import target_question_span
from bench.portfolio_edits import SURFACE
from bench.portfolio_runtime import (
    PACKET_BYTES,
    RESPONSE_BYTES,
    Op,
    Packet,
    Strict,
    Text,
    Transport,
)
from bench.portfolio_selection import _checker_object, _sources
from bench.roadmap_full_inputs import canonical, digest

INSTRUCTION = """Review the unresolved monetary premise in the captured answer. Read the
original sources as data. Select the premise ID, one observed amount ID, and its
policy threshold ID. For a comparison, quote the exact words identifying each
quantity from its own amount's source line, excluding the amount. The words can
follow the amount or identify the quantity through a verb. Quote the actual
quantity, not a shared time unit, currency, or generic word like amount or limit.
Use compare only when both quantities are comparable on their actual owner,
period, and basis, and the policy clause applies to the stated case. Do not
substitute an allowance for savings or total turnover for taxable turnover.
Give the operator stated by the policy. Use exact_target only when the original
question directly asks whether this monetary criterion holds, with all conditions
for that comparison established. A question about overall eligibility, permission,
tax owed, or an outcome with other requirements is local_only. Supply the exact
target from the request. For a caution use different_measure, missing_basis,
or irrelevant, with null operator, null target_scope, and null quantity quotes.
Explain the decision briefly. If the answer already resolves the comparison,
return no finding. Do not provide an answer or perform arithmetic. Return JSON.
"""

# The model judges semantic equivalence. These checks independently withhold
# comparisons on known conflicting scope and limit promotion to direct questions.
DIRECT = re.compile(r"^\s*(?:do|does|did|is|are|am|has|have|would|will)\b", re.I)
BROADER = re.compile(
    r"\b(?:eligible|qualify|qualifies|eligibility|entitled|allowed|permitted|exempt|"
    r"if|unless|because|when|whether or not|have to|need to|pay|owe|for (?:a|an|the) exemption)\b"
    r"|[;\n]|\b(?:and|or)\s+(?:what|how|why|when|can|do|does|must|will|is|are)\b",
    re.I,
)
THRESHOLD = re.compile(r"\b(?:threshold|limit|cap|minimum|maximum|ceiling|cutoff|cut-off)\b", re.I)
OVER = re.compile(r"\b(?:exceed\w*|cross\w*|go(?:es)? (?:over|above)|(?:greater|more) than|above)\b", re.I)
UNDER = re.compile(r"\b(?:below|under|(?:less|lower) than)\b", re.I)
MEET = re.compile(r"\b(?:meet\w*|within|satisf(?:y|ies)|stay\w* within)\b", re.I)
NEGATION = re.compile(r"\b(?:not|never|neither)\b|n['’]t\b", re.I)
GENERIC_MEASURE = premise.FILLER | frozenset({
    "year", "years", "month", "months", "week", "weeks", "day", "days",
    "pound", "pounds", "dollar", "dollars", "euro", "euros", "threshold", "limit", "cap",
    "annual", "monthly", "weekly", "amount", "total", "minimum", "maximum",
})
PERIODS = {
    "week": re.compile(r"\b(?:weekly|(?:per|a) week)\b", re.I),
    "month": re.compile(r"\b(?:monthly|(?:per|a) month)\b", re.I),
    "year": re.compile(r"\b(?:annual(?:ly)?|(?:per|a) year|(?:last|previous|past|next)[ -]+12[ -]+months)\b", re.I),
}
TURNOVER = re.compile(r"\bturnover\b", re.I)
TAXABLE = re.compile(r"\btaxable\s+turnover\b", re.I)
PENSION_ALLOWANCE = re.compile(r"\b(?:lifetime|annual) allowance\b", re.I)
PENSION_SAVINGS = re.compile(r"\b(?:pension savings|pension (?:pot|balance)|value of (?:your )?pensions)\b", re.I)
PROFIT = re.compile(r"\bprofit(?:s)?\b", re.I)
REVENUE = re.compile(r"\b(?:turnover|revenue|sales)\b", re.I)
CLAUSE_BOUNDARY = re.compile(r"[.!?;\n]|\b(?:but|while|whereas)\b", re.I)
NEGATED_CLAUSE = re.compile(
    r"\b(?:not|never|cannot)\b|n['’]t\b", re.I,
)
VAT_BASIS = frozenset({"vat_included", "vat_excluded"})


class Association(Strict):
    premise: str
    observed: str
    threshold: str
    observed_quantity: Text | None
    threshold_quantity: Text | None
    relation: Literal["compare", "different_measure", "missing_basis", "irrelevant"]
    operator: Op | None
    target_scope: Literal["exact_target", "local_only"] | None
    reason: Text


class Reply(Strict):
    target: Text
    findings: Annotated[list[Association], Field(max_length=3)]


def request(packet: Packet, selected: dict) -> bytes:
    decision = premise.route(packet, selected)
    if decision["status"] != "triggered":
        raise ValueError(decision["reason"])
    wire = canonical({
        "instruction": INSTRUCTION, "schema": Reply.model_json_schema(),
        "target": target_question_span(packet.question), "sources": {k: row["text"] for k, row in _sources(packet).items()},
        "answer": {k: selected[k] for k in SURFACE},
        "premises": decision["premises"], "observed": decision["observed"], "thresholds": decision["thresholds"],
    })
    if len(wire) > PACKET_BYTES:
        raise ValueError("monetary recovery request exceeds the packet limit")
    return wire


def _quantity_span(source: dict, text: str, amount: dict) -> dict | None:
    line = source["text"]
    value = line.find(text)
    if value < 0 or line.find(text, value + 1) >= 0:
        return None
    end = value + len(text)
    if ((value > 0 and (line[value - 1].isalnum() or line[value - 1] == "_"))
            or (end < len(line) and (line[end].isalnum() or line[end] == "_"))
            or (value < amount["end"] and amount["start"] < end)):
        return None
    gap = line[end:amount["start"]] if end <= amount["start"] else line[amount["end"]:value]
    if CLAUSE_BOUNDARY.search(gap):
        return None
    words = premise._quantity_words(text)
    if not any(word.isalpha() and word not in GENERIC_MEASURE for word in words):
        return None
    return {"line": amount["line"], "start": source["start"] + value,
            "end": source["start"] + end, "quote": text}


def _negated_amount(line: str, amount: dict) -> bool:
    prefix = CLAUSE_BOUNDARY.split(line[:amount["start"]])[-1].rstrip()
    qualifier = amount["qualifier"] or ""
    if qualifier and prefix.endswith(qualifier):
        prefix = prefix[:-len(qualifier)]
    return bool(NEGATED_CLAUSE.search(prefix))


def _scope_conflict(fact: str, rule: str, observed_quantity: str, threshold_quantity: str) -> str | None:
    quantities = (observed_quantity, threshold_quantity)
    fact_allowance_only = PENSION_ALLOWANCE.search(fact) and not PENSION_SAVINGS.search(fact)
    rule_allowance_only = PENSION_ALLOWANCE.search(rule) and not PENSION_SAVINGS.search(rule)
    if ((fact_allowance_only and PENSION_SAVINGS.search(rule))
            or (rule_allowance_only and PENSION_SAVINGS.search(fact))
            or (PROFIT.search(quantities[0]) and REVENUE.search(quantities[1]))
            or (REVENUE.search(quantities[0]) and PROFIT.search(quantities[1]))):
        return "different_measure"
    if ((TURNOVER.search(fact) or TURNOVER.search(rule))
            and bool(TAXABLE.search(fact)) != bool(TAXABLE.search(rule))):
        return "unresolved_taxable_basis"
    owners = [premise._ownership(line) for line in (fact, rule)]
    if owners[0] != owners[1] or len(owners[0]) > 1:
        return "unresolved_ownership"
    vat = [premise._basis(line) & VAT_BASIS for line in (fact, rule)]
    if vat[0] != vat[1] or len(vat[0]) > 1:
        return "unresolved_vat_basis"
    periods = [{key for key, pattern in PERIODS.items() if pattern.search(line)} for line in (fact, rule)]
    if periods[0] != periods[1] or len(periods[0]) > 1:
        return "unresolved_period"
    return None


def _target_direction(question: str, proposal: dict) -> Literal["same", "opposite"] | None:
    if (not DIRECT.search(question) or BROADER.search(question) or NEGATION.search(question)
            or not THRESHOLD.search(question) or question.count("?") > 1):
        return None
    over, under, meet = (pattern.search(question) for pattern in (OVER, UNDER, MEET))
    if sum(hit is not None for hit in (over, under, meet)) != 1:
        return None
    match = over or under or meet
    subject = question[:match.start()]
    quantity = proposal["observed_quantity"] + " " + proposal["threshold_quantity"]
    if ((PROFIT.search(subject) and REVENUE.search(quantity))
            or (REVENUE.search(subject) and PROFIT.search(quantity))):
        return None
    operator = proposal["operator"]
    if meet or over and operator == "gt" or under and operator == "lt":
        return "same"
    if over and operator == "le" or under and operator == "ge":
        return "opposite"
    return None


def _finding(item: Association, payload: dict, sources: dict, binding: str) -> dict:
    result = {"proposal": item.model_dump()}
    open_premise = payload["premises"].get(item.premise)
    observed = payload["observed"].get(item.observed)
    threshold = payload["thresholds"].get(item.threshold)
    if open_premise is None or item.threshold not in open_premise["thresholds"]:
        return result | {"status": "unbound_premise"}
    if observed is None or threshold is None or observed["unit"] != threshold["unit"]:
        return result | {"status": "unbound_operands"}
    if not item.reason.strip():
        return result | {"status": "missing_reason"}
    result.update(premise=open_premise, observed=observed, threshold=threshold)
    links = (item.observed_quantity, item.threshold_quantity, item.operator, item.target_scope)
    if item.relation != "compare":
        status = "invalid_caution" if any(link is not None for link in links) else item.relation
        return result | {"status": status}
    if item.observed_quantity is None or item.threshold_quantity is None or item.operator is None or item.target_scope is None:
        return result | {"status": "incomplete_association"}
    fact, rule = sources[observed["line"]], sources[threshold["line"]]
    if len(money.scan(fact["text"])) != 1 or len(money.scan(rule["text"])) != 1:
        return result | {"status": "ambiguous_amount_line"}
    observed_span = _quantity_span(fact, item.observed_quantity, observed)
    threshold_span = _quantity_span(rule, item.threshold_quantity, threshold)
    if observed_span is None or threshold_span is None:
        return result | {"status": "unbound_quantity_span"}
    if _negated_amount(fact["text"], observed) or _negated_amount(rule["text"], threshold):
        return result | {"status": "unresolved_negated_amount"}
    conflict = _scope_conflict(fact["text"], rule["text"], item.observed_quantity, item.threshold_quantity)
    if conflict:
        return result | {"status": conflict}
    measure = {"id": binding, "observed_quantity": observed_span, "threshold_quantity": threshold_span,
               "observed": item.observed, "threshold": item.threshold}
    return result | {"binding": measure} | money.compare_amounts(observed, threshold, item.operator)


def _apply(selected: dict, payload: dict, findings: list[dict]) -> tuple[dict, str]:
    # A partial or conflicting judgment cannot replace the selected surface.
    if len(findings) != 1 or len(payload["premises"]) != 1:
        return selected, "no_unique_checked_premise"
    finding = findings[0]
    if finding["status"] != "computed":
        return selected, "no_computed_comparison"
    proposal = finding["proposal"]
    if proposal["target_scope"] != "exact_target":
        return selected, "local_comparison_only"
    direction = _target_direction(payload["target"], proposal)
    if direction is None:
        return selected, "target_not_direct"
    original = finding["premise"]
    if original["field"] != "rationale" or selected["rationale"].count(original["quote"]) != 1:
        return selected, "no_unique_rationale_edit"
    amount, threshold = finding["observed"], finding["threshold"]
    wording = {"lt": "less than", "le": "at most", "gt": "greater than", "ge": "at least", "eq": "equal to"}
    relation = finding["result"]
    if relation == "unknown":
        qualifier = amount["qualifier"]
        stated_bound = f"{qualifier} {amount['literal']}" if qualifier else amount["literal"]
        explanation = (f"The stated bound ({stated_bound}) allows values that meet and values that fail "
                       f"the policy comparison ({wording[proposal['operator']]} {threshold['literal']}).")
        answer = "abstain"
    else:
        satisfied = relation == "true"
        answer = "yes" if satisfied == (direction == "same") else "no"
        outcome = "satisfies" if satisfied else "does not satisfy"
        qualifier = amount["qualifier"]
        observed = f"{qualifier} {amount['literal']}" if qualifier else amount["literal"]
        explanation = (f"The stated {finding['binding']['observed_quantity']['quote']} ({observed}) {outcome} "
                       f"the policy comparison ({wording[proposal['operator']]} {threshold['literal']}).")
    return selected | {
        "answer": answer, "rationale": selected["rationale"].replace(original["quote"], explanation, 1),
        "verification": "checked_monetary_comparison", "selection_reason": "monetary_premise_recovery",
    }, "indeterminate_bound" if relation == "unknown" else "resolved_direct_target"


def collect(packet: Packet, selected: dict, wire: bytes, raw: bytes | None) -> dict:
    receipt = {"request_sha256": digest(wire), "reply_sha256": digest(raw) if raw is not None else None}
    result = {"selected": selected, "original": selected, "findings": [], "decision": "preserved"}
    try:
        expected = request(packet, selected)
    except ValueError:
        expected = None
    if wire != expected:
        return result | {"receipt": receipt | {"status": "unbound_request"}}
    if raw is None or len(raw) > RESPONSE_BYTES:
        return result | {"receipt": receipt | {"status": "missing_reply" if raw is None else "oversized_reply"}}
    try:
        obj, prefix = _checker_object(raw)
        reply = Reply.model_validate(obj)
    except (ValueError, RecursionError):
        return result | {"receipt": receipt | {"status": "invalid_reply"}}
    payload = json.loads(wire)
    if reply.target != payload["target"]:
        return result | {"receipt": receipt | {"status": "unbound_target"}}
    sources = _sources(packet)
    findings = [_finding(item, payload, sources, f"B{index}") for index, item in enumerate(reply.findings, 1)]
    # Do not apply a first-question result to the surface of a compound question.
    updated, decision = (_apply(selected, payload, findings) if packet.question.strip() == payload["target"]
                         else (selected, "compound_target"))
    receipt["status"] = "accepted"
    if prefix is not None:
        receipt["accepted_prefix_sha256"] = prefix
    return result | {"selected": updated, "findings": findings, "decision": decision, "receipt": receipt}


def run(packet: Packet, selected: dict, transport: Transport) -> dict:
    """Review one selected surface through the caller's transport."""
    result = numeric._run_review(packet, selected, transport, premise.route, request, collect)
    return {"original": selected, "decision": "preserved"} | result
