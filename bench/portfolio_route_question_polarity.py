"""Check a route review's polarity against the wording of the original question."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from bench.portfolio_runtime import Strict, Text
from bench.roadmap_full_inputs import _valid_citation

INSTRUCTION = """Complete question_polarity before judging overall coherence.
Copy the entire original question exactly. State what saying YES to that question would
commit the answer to, including any negation and any distinction between a duty, a
permission, an exemption, and an outcome. Keep the original target. For instance, a
question about whether an action is required has answer NO when an exemption removes
the duty. The fact that the exemption applies does not answer YES to a duty question.
For a duty question with action_as_asked, copy this exact action in target_action.
In other questions, use null for target_action.

Use the supplied conclusion vocabulary. Read the primary rationale on its own,
ignoring its answer label when setting rationale_conclusion. Cite an exact phrase of
that rationale when it entails one polarity. For route_conclusion, decide what the
route finding establishes about the whole original question. Use unresolved if it
only settles a narrower issue or if the evidence leaves the question open. A clearly
unavailable route does not generally settle whether another route is available."""

# Only simple, positive duty questions receive a predetermined orientation.
# In particular, an "or" alternative or a negated auxiliary is left to review.
_DUTY = re.compile(
    r"(?:(?:do (?:i|we|you|they)|does (?:he|she|it)) have to|"
    r"(?:am i|are (?:we|you|they)|is (?:he|she|it)) required to|"
    r"must (?:i|we|you|they|he|she|it)) (?P<action>[^?\n]+)\?",
    re.IGNORECASE,
)
_ALTERNATIVE = re.compile(r"\b(?:or|and)\b", re.IGNORECASE)


class QuestionPolarity(Strict):
    question: Text
    target_action: Text | None
    yes_commitment: Text
    rationale_conclusion: Literal["yes", "no", "required", "not_required", "unresolved"]
    rationale_quote: Text | None
    route_conclusion: Literal["yes", "no", "required", "not_required", "unresolved"]


def question_contract(question: str) -> dict[str, Any]:
    match = _DUTY.fullmatch(question.strip())
    if match and not _ALTERNATIVE.search(match["action"]):
        action = match["action"]
        return {
            "kind": "duty",
            "action_as_asked": action,
            "conclusion_to_answer": {"required": "yes", "not_required": "no", "unresolved": "unresolved"},
        }
    return {"kind": "original_question",
            "conclusion_to_answer": {"yes": "yes", "no": "no", "unresolved": "unresolved"}}


def bind_schema(schema: dict[str, Any], question: str, *, pin_question: bool = False) -> None:
    contract = question_contract(question)
    review = QuestionPolarity.model_json_schema()
    fields = review["properties"]
    if pin_question:
        fields["question"]["const"] = question
        fields["target_action"]["const"] = contract.get("action_as_asked")
    for name in ("rationale_conclusion", "route_conclusion"):
        fields[name]["enum"] = list(contract["conclusion_to_answer"])
    schema.setdefault("$defs", {})["QuestionPolarity"] = review
    schema["properties"]["question_polarity"] = {"$ref": "#/$defs/QuestionPolarity"}
    schema["required"].append("question_polarity")


def blockers(
    question: str, primary: Mapping[str, Any], review: QuestionPolarity
) -> list[str]:
    if review.question != question:
        return ["unbound_original_question"]
    contract = question_contract(question)
    if review.target_action != contract.get("action_as_asked"):
        return ["unbound_duty_target"]
    domain = contract["conclusion_to_answer"]
    if review.rationale_conclusion not in domain or review.route_conclusion not in domain:
        return ["invalid_question_polarity_vocabulary"]
    evidence = review.rationale_quote
    rationale = domain[review.rationale_conclusion]
    route = domain[review.route_conclusion]
    states = {rationale, route} - {"unresolved"}
    failures = []
    if evidence is None and rationale != "unresolved" or evidence is not None and not _valid_citation(
        {"source": "rationale", "quote": evidence}, {"rationale": primary.get("rationale") or ""}
    ):
        failures.append("unbound_primary_rationale")
    answer = primary["answer"]
    if answer in {"yes", "no"}:
        if rationale == "unresolved":
            failures.append("primary_rationale_polarity_unresolved")
        if states - {answer}:
            failures.append("question_polarity_conflict")
    elif len(states) > 1:
        failures.append("question_polarity_conflict")
    return failures
