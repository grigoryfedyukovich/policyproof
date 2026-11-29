"""Compact ordinary-input recovery backed by the source-bound portfolio kernel."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_aggregate import ORDER, candidate, choose
from bench.portfolio_runtime import (
    CRITERIA_REQUEST,
    PACKET_BYTES,
    POLAR_FOLLOWUP,
    RESPONSE_BYTES,
    Fact,
    Ground,
    Key,
    Mode,
    Packet,
    Strict,
    Text,
    _check,
    _span,
)
from bench.roadmap_full_inputs import canonical, digest, read

Polarity = Literal["yes", "no"]
Ref = Annotated[int, Field(ge=-8, le=8)]
Refs = Annotated[list[Ref], Field(max_length=8)]
Clauses = Annotated[list[Text], Field(min_length=1, max_length=4)]
Rationale = Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")]
Term = frozenset[int]
Expr = set[Term]
ATOMS = "abcdefgh"


class CandidateReply(Strict):
    answer: Literal["yes", "no", "abstain"]
    rationale: Rationale
    uncertain: bool = False
    criteria: Text | None = None
    conditions: Annotated[list[Text], Field(max_length=4)] = Field(default_factory=list)


class Condition(Strict):
    all: Refs = Field(default_factory=list)
    alternatives: Annotated[list[Refs], Field(max_length=4)] = Field(default_factory=list)


class ExceptionRule(Strict):
    quote: Text
    when: Condition


class Rule(Strict):
    toward: Polarity
    direction: Literal["sufficient", "necessary"]
    scope: Literal["target", "route"]
    clauses: Clauses
    when: Condition
    exceptions: Annotated[list[ExceptionRule], Field(max_length=4)] = Field(default_factory=list)


class Target(Strict):
    mode: Mode
    span: Text


class Proof(Strict):
    target: Target
    facts: Annotated[list[Fact], Field(max_length=8)]
    rules: Annotated[list[Rule], Field(max_length=4)]


class GuidedReply(CandidateReply):
    proof: Proof | None = None


INITIAL = """Answer the actual user question using the supplied policy and scenario only.
Return answer yes, no, or abstain and a short rationale. If the question asks for a
list or explanation, put it in criteria and use abstain for the binary field. On a
mixed question, give both the criteria explanation and the binary answer. Give useful
conditional guidance when facts are missing. Mark uncertain if the binary answer
needs reconsideration due to an unresolved fact, scope, exception, or alternative."""

ORDINARY = INITIAL + """
You are reconsidering an initial candidate. Independently check it against the same
policy and scenario. Look for overlooked clauses, alternatives, exceptions and scope
changes. Provide the best answer now. Keep missing facts unresolved."""

GUIDED = ORDINARY + """
If you can substantiate your reconsideration, supply proof. Identify the target once
with a verbatim question span; for a mixed question quote its binary component.
A duty such as 'Do I have to pay?' is personal_obligation, and a request to list
requirements is criteria. Give a list of case facts, referenced by position starting
at 1. True or false facts need exact evidence from S (scenario) or Q (reported
question facts); do not add policy claims as facts. A missing fact is unknown.
If a quantity or date matters use a typed comparison, with observed and limit exactly
as written, unit, operator, quoted rule_span, and observed_bound/observed_unit when
needed. A supported bound can still be inconclusive.
Give independent rules separately. Cite exact policy clauses. Each rule has one
direction: sufficient when the condition implies toward, necessary when toward
requires the condition. A clause that says 'may ... if' supplies sufficiency.
Do not use it to infer necessity. Give a necessary requirement its own explicit
source clause. Scope is target only when the rule concerns that entire binary
claim. A failed local route does not rule out alternatives.
In when, use all for conjunctive fact positions. If alternatives are present,
at least one listed conjunction must also hold. Negative positions negate facts.
Put each applicable exception in exceptions with its exact quote and when. Do not
distribute or negate exception formulas yourself. Use only the provided evidence."""


def reconsideration_request(packet: Packet, phase: str, initial: dict | None = None) -> bytes:
    instructions = {"initial": INITIAL, "ordinary": ORDINARY, "guided": GUIDED}
    if phase not in instructions or (phase == "initial") != (initial is None):
        raise ValueError("reconsideration requires the same initial candidate for both follow-ups")
    schema = GuidedReply if phase == "guided" else CandidateReply
    wire = canonical({
        "instruction": instructions[phase],
        "schema": schema.model_json_schema(),
        "inputs": packet.model_dump(),
        "initial": initial,
    })
    if len(wire) > PACKET_BYTES:
        raise ValueError("request exceeds the packet limit")
    return wire


def parse_reply(raw: bytes | None, *, guided: bool = False) -> CandidateReply | None:
    if raw is None or len(raw) > RESPONSE_BYTES:
        return None
    schema = GuidedReply if guided else CandidateReply
    try:
        return schema.model_validate(_strict(raw))
    except (ValueError, RecursionError):
        return None


def needs_reconsideration(initial: CandidateReply | None, saved: Sequence[CandidateReply] = ()) -> bool:
    if initial is None or initial.answer == "abstain" or initial.uncertain:
        return True
    return any(item.answer in {"yes", "no"} and item.answer != initial.answer for item in saved)


def _minimize(terms: Expr) -> Expr:
    return {term for term in terms if not any(other < term for other in terms)}


def _conjoin(left: Expr, right: Expr) -> Expr:
    return _minimize({
        a | b for a in left for b in right
        if not any(-ref in b for ref in a)
    })


def _negate(terms: Expr) -> Expr:
    result: Expr = {frozenset()}
    for term in terms:
        result = _conjoin(result, {frozenset({-ref}) for ref in term})
    return result


def _terms(condition: Condition, fact_count: int) -> Expr:
    terms = [condition.all + other for other in condition.alternatives or [[]]]
    if any(not term or any(not 1 <= abs(ref) <= fact_count for ref in term) for term in terms):
        raise ValueError("unbound condition reference")
    if any(len(set(term)) != len({abs(ref) for ref in term}) for term in terms):
        raise ValueError("contradictory condition")
    return _minimize({frozenset(term) for term in terms})


def _dnf(terms: Expr) -> list[list[str]]:
    if not 1 <= len(terms) <= 8 or any(not term for term in terms):
        raise ValueError("condition exceeds verifier limits or has no contingent rule")
    return [[("!" if n < 0 else "") + ATOMS[abs(n) - 1] for n in term]
            for term in sorted(tuple(sorted(term)) for term in terms)]


def _ground(rule: Rule, target: Key, facts: list[Fact], rationale: str) -> Ground:
    required = r"\b(?:must|shall|required|requires?|only if|only when|need to|necessary)\b"
    sufficient = r"\b(?:can|may|allowed to)\b[^.!?\n]*\bif\b"
    negative = r"\b(?:not|never|don.t|doesn.t)\s+(?:required|need to|necessary)\b"
    if rule.direction == "necessary" and (
        len(rule.clauses) != 1
        or not re.search(required, rule.clauses[0], re.I)
        or re.search(sufficient, rule.clauses[0], re.I)
        or re.search(negative, rule.clauses[0], re.I)
    ):
        raise ValueError("necessity requires a separate explicit requirement")
    terms = _terms(rule.when, len(facts))
    clauses = list(dict.fromkeys(rule.clauses + [item.quote for item in rule.exceptions]))
    exceptions = []
    for item in rule.exceptions:
        condition = _terms(item.when, len(facts))
        if rule.direction == "sufficient":
            terms = _conjoin(terms, _negate(condition))
            exceptions.append({"quote": item.quote, "when": _dnf(condition)})
        else:
            # A requirement with an exemption is satisfied by the requirement OR the exemption.
            terms = _minimize(terms | condition)
    formula = _dnf(terms)
    used = {ref.removeprefix("!") for term in formula for ref in term}
    if any(ref.removeprefix("!") not in used for item in exceptions for term in item["when"] for ref in term):
        raise ValueError("exception must remain grounded in the compiled rule")
    opposite = {"yes": "no", "no": "yes"}
    return Ground.model_validate({
        "claim": target.model_dump(), "argument": rationale,
        "polarity": rule.toward if rule.direction == "sufficient" else opposite[rule.toward],
        "formula_for": rule.toward, "scope": rule.scope, "direction": rule.direction,
        "clauses": clauses, "formula": formula, "exceptions": exceptions,
        "facts": {atom: facts[ATOMS.index(atom)].model_dump() for atom in sorted(used)},
    })


def target_question_span(question: str) -> str:
    followup = POLAR_FOLLOWUP.search(question)
    if followup and CRITERIA_REQUEST.search(question):
        return question[followup.start(1):].strip()
    return question.strip()


def check_proof(packet: Packet, reply: GuidedReply) -> list[dict]:
    proof = reply.proof
    if proof is None:
        return []
    target_span = target_question_span(packet.question)
    if proof.target.span != target_span or not _span(packet.question, target_span):
        return [{"status": "uncovered", "reason": "unbound_question"}]
    target = Key(
        mode=proof.target.mode, subject="original question", operation=proof.target.span,
        route="", time="", jurisdiction="", quantity="", modality="as asked", condition="",
    )
    trace = []
    for index, rule in enumerate(proof.rules):
        try:
            ground = _ground(rule, target, proof.facts, reply.rationale)
        except ValueError as error:
            trace.append({"status": "uncovered", "reason": str(error), "rule_index": index})
            continue
        checked = _check(packet, target, ground)
        trace.append(checked | {"rule_index": index, "direction": rule.direction, "toward": rule.toward})
    return trace


def _render(packet: Packet, reply: CandidateReply | None, status: str) -> dict:
    if reply is None:
        return {"answer": "failure", "kind": "failure", "rationale": None,
                "criteria": None, "conditions": [], "verification": "incomplete_response"}
    criteria_only = CRITERIA_REQUEST.search(packet.question) and not POLAR_FOLLOWUP.search(packet.question)
    kind = "criteria" if criteria_only else "mixed" if reply.criteria else "binary"
    return {
        "answer": "abstain" if criteria_only else reply.answer,
        "kind": kind, "rationale": reply.rationale,
        "criteria": reply.criteria or (reply.rationale if criteria_only else None),
        "conditions": reply.conditions,
        "verification": "criteria_response" if criteria_only else status,
    }


def _pool(initial: CandidateReply | None, followup: CandidateReply | None,
          saved: Sequence[CandidateReply | None] = ()) -> CandidateReply | None:
    replies = [initial, followup, *saved][:len(ORDER)]
    candidates = {
        lane: candidate({"status": "completed", "result": item.model_dump()})
        for lane, item in zip(ORDER, replies, strict=False) if item is not None
    }
    _, selected = choose(candidates, ORDER)
    if selected:
        return replies[ORDER.index(selected)]
    return next((item for item in replies if item is not None), None)


def comparison(packet: Packet, initial: CandidateReply | None, ordinary: CandidateReply | None,
               guided: GuidedReply | None, saved: Sequence[CandidateReply] = ()) -> dict:
    """Select answers from the recorded candidates; never schedule a model call."""
    initial_out = _render(packet, initial, "unverified")
    unchecked = _pool(initial, guided, saved)
    integrated = _render(packet, unchecked, "unverified")
    trace = check_proof(packet, guided) if guided and integrated["kind"] != "criteria" else []
    supported = {row["polarity"] for row in trace if row["status"] == "supported_under_bindings"}
    if guided and len(supported) == 1:
        answer = next(iter(supported))
        criteria = guided.criteria or (initial.criteria if initial else None)
        rationale = guided.rationale
        if guided.answer != answer:
            ground = next(row for row in trace if row["status"] == "supported_under_bindings")
            quotations = " ".join(item["quote"] for item in ground["rule"]["evidence"])
            rationale = f"The checked bindings support {answer.upper()}. {quotations}"
        integrated = _render(packet, guided.model_copy(update={
            "answer": answer, "criteria": criteria, "rationale": rationale,
        }), "supported_under_bindings")
    elif len(supported) > 1:
        integrated |= {"answer": "abstain", "verification": "conflicting_checks",
                       "rationale": "The supplied bindings support conflicting answers."}
    elif guided and integrated["answer"] in {"yes", "no"} and any(
        row["status"] == "material_unknown" and row.get("direction") == "necessary"
        and row.get("toward") == integrated["answer"] for row in trace
    ):
        integrated |= {"answer": "abstain", "verification": "material_unknown",
                       "rationale": guided.rationale, "conditions": guided.conditions}
    return {
        "initial": initial_out,
        "ordinary": _render(packet, ordinary or initial, "unverified"),
        "integrated": integrated | {"trace": trace},
        "unchecked_pool": _render(packet, _pool(initial, ordinary, [guided, *saved]), "unverified"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("initial", "ordinary", "guided", "compare"))
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    envelope = read(args.input)
    packet = Packet.model_validate(envelope["inputs"])
    if args.mode != "compare":
        sys.stdout.buffer.write(reconsideration_request(packet, args.mode, envelope.get("initial")))
        return
    initial = CandidateReply.model_validate(envelope["initial"]) if envelope.get("initial") else None
    ordinary = CandidateReply.model_validate(envelope["ordinary"]) if envelope.get("ordinary") else None
    guided = GuidedReply.model_validate(envelope["guided"]) if envelope.get("guided") else None
    saved = [CandidateReply.model_validate(item) for item in envelope.get("saved", [])]
    print(json.dumps(comparison(packet, initial, ordinary, guided, saved), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
