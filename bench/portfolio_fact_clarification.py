"""Ask once about a pivotal reported fact in a bound portfolio abstention."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

from pydantic import ValidationError

from bench.portfolio_runtime import Binding, Packet, evaluate
from bench.roadmap_full_inputs import canonical, digest

FactReply = Literal["yes", "no", "unknown"]

_CLAUSE_END = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
_LEADING_CONDITION = re.compile(r"^\s*(?:if|when|once|unless|where|after)\b", re.IGNORECASE)
_OPEN_AMOUNT = re.compile(
    r"(?:^|[?,;]|\b(?:and|or)\b)\s*(?:if\s+so[\s,]+)?"
    r"(?:how\s+(?:much|many)|what\s+(?:(?:is|are|will\s+be|would\s+be)\s+"
    r"(?:(?:the|my|our|their)\s+)?(?:total\s+)?)?(?:amount|sum|rate|percentage|value))\b",
    re.IGNORECASE,
)
_PRONOUN = r"(?:i|we|you|he|she|they|it)"
_NOUN_PHRASE = r"(?:(?:the|a|an|my|your|their|our|his|her|this|these)\s+)(?:[\w’-]+\s+){0,3}?[\w’-]+"
_ACTION_PREFIX = r"(?:(?:actually|automatically|ever|still)\s+)*(?:continue\s+to\s+)?"
_RECEIPT_VERB = r"(?:get|receive|obtain|continue\s+(?:getting|receiving|obtaining))"
_ACTION_HEAD = rf"{_ACTION_PREFIX}(?:be|apply|submit|ask|check|{_RECEIPT_VERB}|award|grant|approve|pay|enrol|qualify|eligible|entitled)\b"
_QUESTION_HEAD = re.compile(
    rf"(?:^|[?;]|\b(?:and|or)\s+(?=(?:will|would|can|could)\b))\s*"
    rf"(?P<aux>will|would|can|could|do|does|did|am|are|is)\s+"
    rf"(?:{_PRONOUN}|{_NOUN_PHRASE})\s+(?P<action>{_ACTION_HEAD}[^?;]*)",
    re.IGNORECASE,
)
_RECEIPT = re.compile(
    rf"^\s*{_ACTION_PREFIX}(?:"
    rf"(?P<receive>{_RECEIPT_VERB})\b|(?:award|grant|approve|pay|enrol)\b|"
    r"be\s+(?:awarded|granted|approved|paid|enrolled)\b)", re.IGNORECASE,
)
_DOCUMENT = re.compile(
    r"^\s*(?:(?:an?|the|my|your|our|their|his|her|written|formal|application|grant|benefit)\s+)*"
    r"(?:form|notice|letter|confirmation|decision|information|details|proof)\b", re.IGNORECASE,
)
_QUALIFY = re.compile(r"^\s*(?:be\s+)?(?:qualify|eligible|entitled)\b(?!\s+to\s+(?:apply|submit|ask)\b)", re.IGNORECASE)
_QUALIFICATION_RULE = re.compile(
    r"\b(?:qualif(?:y|ies)|eligible|entitled)\b(?!\s+to\s+(?:apply|submit|ask)\b)", re.IGNORECASE,
)
_PROCEDURE_VERB = re.compile(r"\b(?:apply|submit|ask|check|assess|determine|confirm|find out)\b", re.IGNORECASE)
_COMPOUND_ACTION = re.compile(
    rf"\b(?:and|or)\s+(?={_ACTION_PREFIX}(?:{_RECEIPT_VERB}|be\s+(?:awarded|approved|paid))\b)",
    re.IGNORECASE,
)
_OUTCOME_HEAD = re.compile(
    rf"^\s*(?:{_PRONOUN}|{_NOUN_PHRASE}|(?:eligible\s+)?(?:applicants|claimants))\s+"
    rf"(?P<modal>will|must|shall|is|are)\s+(?P<action>.+)", re.IGNORECASE,
)
_PASSIVE_OUTCOME = re.compile(r"^(?:awarded|granted|approved|paid|enrolled)\b", re.IGNORECASE)


def _consequent(text: str) -> str:
    if _LEADING_CONDITION.match(text):
        return text.partition(",")[2]
    return text


def _is_outcome(action: str) -> bool:
    match = _RECEIPT.match(action)
    return bool(match and (not match["receive"] or not _DOCUMENT.match(action[match.end():])))


def _question_scope(question: str) -> str | None:
    # Read the requested action, rather than outcome words in an antecedent or
    # a benefit name. Receipt of a form or notice is a procedural action.
    scopes = set()
    for part in question.split("?"):
        for match in _QUESTION_HEAD.finditer(_consequent(part)):
            action = match["action"]
            if _QUALIFY.match(action):
                scopes.add("eligibility")
            if any(_is_outcome(item) for item in _COMPOUND_ACTION.split(action)):
                scopes.add("outcome")
    return "outcome" if "outcome" in scopes else "eligibility" if scopes else None


def _has_scope_rule(clauses: list[str], scope: str) -> bool:
    for clause in clauses:
        for statement in _CLAUSE_END.split(clause):
            statement = _consequent(statement)
            if scope == "eligibility" and (qualification := _QUALIFICATION_RULE.search(statement)):
                if not _PROCEDURE_VERB.search(statement[:qualification.start()]):
                    return True
            if match := _OUTCOME_HEAD.match(statement):
                action = match["action"]
                if match["modal"].casefold() in {"is", "are"}:
                    if _PASSIVE_OUTCOME.match(action):
                        return True
                elif _is_outcome(action):
                    return True
    return False


def _complete(packet: Packet, raw: dict, binding: Binding, condition: str, reply: str) -> dict:
    # The caller reports the truth value of this exact proposition. Preserve the
    # original policy, question, and facts, and record the added answer explicitly.
    quote = f"Clarification answer: {reply}."
    scenario = f"{packet.scenario}\n\nClarified statement: {condition}\n{quote}"
    completed = binding.model_dump()
    for ground in completed["grounds"]:
        for fact in ground["facts"].values():
            if fact["status"] == "unknown":
                fact.update(status="true" if reply == "yes" else "false", source="S", quote=quote)
    checked = evaluate(packet.model_copy(update={"scenario": scenario}), [raw | {"binding": completed}],
                       current_contract=True)
    if checked["verification"] != "supported_under_bindings":
        return {"answer": "abstain", "rationale": "The reported clarification leaves the original question unresolved.",
                "status": "unresolved"}
    return {"answer": checked["answer"], "rationale": checked["rationale"], "status": "supported_under_bindings"}


def prepare(packet: Packet, replies: list[dict]) -> dict | None:
    """Offer one exact, case-bound question if its answer can change the checked decision."""
    if len(replies) != 1 or replies[0].get("answer") != "abstain" or _OPEN_AMOUNT.search(packet.question):
        return None
    raw = replies[0]
    try:
        binding = Binding.model_validate(raw.get("binding"))
    except ValidationError:
        return None
    if binding.obligation != "missing_fact":
        return None
    scope = _question_scope(packet.question)
    if scope is not None and any(not _has_scope_rule(ground.clauses, scope) for ground in binding.grounds):
        return None
    original = evaluate(packet, replies, current_contract=True)
    if original["verification"] != "material_unknown" or any(
        row["status"] not in {"material_unknown", "defeated_ground"} for row in original["trace"]
    ):
        return None
    unknown = {fact.condition for ground in binding.grounds for fact in ground.facts.values()
               if fact.status == "unknown"}
    if len(unknown) != 1:
        return None
    condition, = unknown
    if (not condition.isprintable() or not condition.strip() or condition != condition.strip()
            or len(condition) > 200 or "?" in condition):
        return None
    key = " ".join(condition.casefold().split())
    if any(fact.status != "unknown" and " ".join(fact.condition.casefold().split()) == key
           for ground in binding.grounds for fact in ground.facts.values()):
        return None
    outcomes = {reply: _complete(packet, raw, binding, condition, reply)["answer"] for reply in ("yes", "no")}
    if outcomes["yes"] == outcomes["no"]:
        return None
    return {"status": "clarification_required", "question": f"Is this statement true? “{condition}”",
            "condition": condition, "case_sha256": digest(canonical(packet.model_dump())),
            "reply_sha256": digest(canonical(raw))}


def resolve(packet: Packet, replies: list[dict], clarification: Mapping[str, object], reply: FactReply) -> dict:
    """Apply an explicitly reported yes/no to the exact offered proposition."""
    expected = prepare(packet, replies)
    if expected is None or clarification != expected:
        raise ValueError("clarification does not bind the original case and reply")
    if reply not in ("yes", "no", "unknown"):
        raise ValueError("expected yes, no, or unknown")
    raw = replies[0]
    if reply == "unknown":
        return {"answer": "abstain", "rationale": raw["rationale"], "status": "unresolved"}
    return _complete(packet, raw, Binding.model_validate(raw["binding"]), expected["condition"], reply)
