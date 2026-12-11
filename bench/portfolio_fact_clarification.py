"""Ask once about a pivotal reported fact in a bound portfolio abstention."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

from pydantic import ValidationError

from bench.portfolio_runtime import Binding, Ground, Packet, evaluate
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
_RULE_SUBJECT = rf"(?:{_PRONOUN}|{_NOUN_PHRASE}|(?:eligible\s+)?(?:applicants|claimants|residents))"
_ACTION_PREFIX = r"(?:(?:actually|automatically|ever|still)\s+)*(?:continue\s+to\s+)?"
_RECEIPT_VERB = r"(?:get|receive|obtain|continue\s+(?:getting|receiving|obtaining))"
_ACTION_HEAD = rf"{_ACTION_PREFIX}(?:be|apply|claim|register|submit|ask|check|{_RECEIPT_VERB}|award|grant|approve|pay|enrol|qualify|eligible|entitled|allowed)\b"
_QUESTION_HEAD = re.compile(
    rf"(?:^|[?;]|\b(?:and|or)\s+(?=(?:will|would|can|could|may)\b))\s*"
    rf"(?P<aux>will|would|can|could|may|do|does|did|am|are|is)\s+"
    rf"(?P<subject>{_PRONOUN}|{_NOUN_PHRASE})\s+(?P<action>{_ACTION_HEAD}[^?;]*)",
    re.IGNORECASE,
)
_RECEIPT = re.compile(
    rf"^\s*{_ACTION_PREFIX}(?:"
    rf"(?P<receive>{_RECEIPT_VERB})\b|(?:award|grant|approve|pay|enrol)\b|"
    r"be\s+(?:awarded|granted|approved|paid|enrolled)\b)", re.IGNORECASE,
)
_DOCUMENT = re.compile(
    r"^\s*(?:(?:an?|the|my|your|our|their|his|her|written|formal|application|claim|grant|benefit)\s+)*"
    r"(?:form|notice|letter|confirmation|decision|information|details|proof)\b", re.IGNORECASE,
)
_APPLICATION_VERB = r"(?:apply\b|claim\b|register\b|submit\s+(?:(?:an?|the|my|your|our|their)\s+)?(?:application|claim)\b)"
_APPLICATION_ACTION = re.compile(
    rf"^\s*{_ACTION_PREFIX}(?:be\s+)?(?:(?:allowed|able|eligible|entitled|qualify)\s+to\s+)?"
    rf"(?P<action>{_APPLICATION_VERB}.*)",
    re.IGNORECASE,
)
_APPLICATION_RULE = re.compile(
    rf"^\s*(?:(?P<subject>{_RULE_SUBJECT})(?:\s+(?:in|from|of|who)\s+[^.!?;,]+?)?"
    r"|(?P<group>[a-z][\w’ -]{0,100}?))\s+"
    rf"(?P<modal>can(?:not|\s+not)?|may(?:\s+not)?|must\s+not|"
    rf"(?:is|are)\s+(?:allowed|eligible|entitled|permitted)\s+to)\s+"
    rf"(?P<action>{_APPLICATION_VERB}[^.!?;,]*)",
    re.IGNORECASE,
)
_APPLICATION_OPTION = re.compile(r"^\s*apply(?:ing)?\s+for\s+.+?\s*(?:[-–—]\s*)?\b(?:if|when)\b\s+\S", re.IGNORECASE)
_REGISTRATION = re.compile(r"^(?:apply\s+to\s+)?register\b", re.IGNORECASE)
_APPLICATION_TARGET = re.compile(r"^(?:apply(?:ing)?(?:\s+to\s+register)?|register|claim)\s+", re.IGNORECASE)
_FOR_TARGET = re.compile(r"^for\s+", re.IGNORECASE)
_APPLICATION_DESTINATION = re.compile(r"^to\s+(?P<authority>.+?)\s+for\s+", re.IGNORECASE)
_POSSESSIVE = re.compile(r"^(?:my|your|his|her|their|our)\s+", re.IGNORECASE)
_AS_ROLE = re.compile(r"\s+as\s+(?:an?|the|their)\s+(?P<role>.+)$", re.IGNORECASE)
_REPRESENTATIVE = re.compile(
    r"\b(?:on\s+behalf\s+of|on\s+(?:his|her|their)\s+behalf|for\s+(?:someone|somebody)\s+else)\b",
    re.IGNORECASE,
)
_DECEASED_BENEFICIARY = re.compile(r"\b(?:deceased|who(?:[’']s|\s+(?:has|had))?\s+died)\b", re.IGNORECASE)
_APPLICATION_CHANNEL = re.compile(
    r"\b(?:(?P<online>online|(?:by|via|through)\s+(?:the\s+)?(?:internet|website))"
    r"|(?P<email>(?:by|via|using)\s+(?:e-?mail|e-?mailing))"
    r"|(?P<post>(?:by|via)\s+(?:post|mail)|by\s+post(?:ing|al\s+mail))"
    r"|(?P<phone>(?:by|via|over)\s+(?:the\s+)?(?:phone|telephone)|by\s+(?:calling|phoning))"
    r"|(?P<person>in\s+person))\b", re.IGNORECASE,
)
_APPLICATION_BOUNDARY = re.compile(
    r"\b(?:if|when|unless|provided\s+that|after|except|but|(?:and|or)\s+not|"
    r"(?:and|or)\s+(?:check|track|contact|receive|download|request|find))\b", re.IGNORECASE,
)
_QUALIFY = re.compile(r"^\s*(?:be\s+)?(?:qualify|eligible|entitled)\b(?!\s+to\s+(?:apply|claim|register|submit|ask)\b)", re.IGNORECASE)
_QUALIFICATION_RULE = re.compile(
    r"\b(?:qualif(?:y|ies)|eligible|entitled)\b(?!\s+to\s+(?:apply|claim|register|submit|ask)\b)", re.IGNORECASE,
)
_PROCEDURE_VERB = re.compile(r"\b(?:apply|claim|register|submit|ask|check|assess|determine|confirm|find out)\b", re.IGNORECASE)
_COMPOUND_ACTION = re.compile(
    rf"\b(?:and|or)\s+(?={_ACTION_PREFIX}(?:apply|claim|register|submit|{_RECEIPT_VERB}|be\s+(?:awarded|approved|paid))\b)",
    re.IGNORECASE,
)
_OUTCOME_HEAD = re.compile(
    rf"^\s*{_RULE_SUBJECT}\s+"
    rf"(?P<modal>will|must|shall|is|are|can)\s+(?P<action>.+)", re.IGNORECASE,
)
_PASSIVE_OUTCOME = re.compile(r"^(?:awarded|granted|approved|paid|enrolled)\b", re.IGNORECASE)
_CONDITIONAL = re.compile(r"\b(?:if|when|unless|provided\s+that)\b", re.IGNORECASE)
_REQUIRED_ACTION = re.compile(
    rf"^\s*to\s+(?P<action>[^,\r\n:]+?)\s*,?\s+(?:{_PRONOUN}|{_NOUN_PHRASE})\s+must\b",
    re.IGNORECASE,
)
_ELIGIBILITY_ACTION = re.compile(r"^\s*(?:be\s+)?(?:qualify|eligible|entitled)\s+to\s+(.+)", re.IGNORECASE)


def _consequent(text: str) -> str:
    if _LEADING_CONDITION.match(text):
        return text.partition(",")[2]
    return text


def _is_outcome(action: str) -> bool:
    match = _RECEIPT.match(action)
    return bool(match and (not match["receive"] or not _DOCUMENT.match(action[match.end():])))


def _question_actions(question: str) -> list[tuple[str, str]]:
    return [
        (match["subject"], action)
        for part in question.split("?")
        for match in _QUESTION_HEAD.finditer(_consequent(part))
        for action in _COMPOUND_ACTION.split(match["action"])
    ]


def _question_scopes(question: str) -> set[str]:
    # Read the requested action, rather than outcome words in an antecedent or
    # a benefit name. Receipt of a form or notice is a procedural action.
    scopes = set()
    for _, action in _question_actions(question):
        if _APPLICATION_ACTION.match(action):
            scopes.add("application")
        elif _QUALIFY.match(action):
            scopes.add("eligibility")
        elif _is_outcome(action):
            scopes.add("outcome")
    return scopes


def _question_scope(question: str) -> str | None:
    scopes = _question_scopes(question)
    return next((scope for scope in ("outcome", "eligibility", "application") if scope in scopes), None)


def _application_target(action: str) -> tuple[list[str], list[str], list[str]]:
    prefix = _APPLICATION_TARGET.match(action)
    if prefix is None:
        return [], [], []
    remainder = action[prefix.end():]
    if channel := _APPLICATION_CHANNEL.match(remainder):
        remainder = remainder[channel.end():].lstrip()
    authority = []
    if destination := _APPLICATION_DESTINATION.match(remainder):
        authority = _action_words(re.sub(r"\([^()]*\)", "", destination["authority"]))
        remainder = remainder[destination.end():]
    elif marker := _FOR_TARGET.match(remainder):
        remainder = remainder[marker.end():]
    elif not action.casefold().startswith("claim "):
        return [], [], []
    end = min((match.start() for pattern in (_APPLICATION_CHANNEL, _REPRESENTATIVE)
               if (match := pattern.search(remainder))), default=len(remainder))
    target, *issuer = re.split(r"\s+from\s+", remainder[:end].rstrip().removesuffix(" for"),
                               maxsplit=1, flags=re.IGNORECASE)
    return _action_words(target), _action_words(issuer[0]) if issuer else [], authority


def _matches_applicant_group(subject: str, group: str) -> bool:
    applicant = _POSSESSIVE.sub("", subject.casefold())
    words = _action_words(applicant)
    for option in re.split(r"\s+(?:and|or)\s+", group.casefold()):
        names = _action_words(option)
        if names and names[-1].endswith("ies"):
            names[-1] = names[-1][:-3] + "y"
        elif names:
            names[-1] = names[-1].removesuffix("s")
        if names and words[-len(names):] == names:
            return True
    return False


def _matches_application_subject(requested: str, cited: str | None, group: str | None) -> bool:
    if group is not None:
        return _matches_applicant_group(requested, group)
    if cited is None or re.fullmatch(_PRONOUN, requested, re.IGNORECASE):
        return True
    if re.fullmatch(rf"{_PRONOUN}|(?:eligible\s+)?(?:applicants?|claimants?|residents?)", cited, re.IGNORECASE):
        return True
    return _matches_applicant_group(requested, cited)


def _service_records_role(target: list[str], citation: str = "", heading: str = "") -> str | None:
    if target[-1:] != ["records"]:
        return None
    if target[-2:] != ["service", "records"] and "armed forces" not in citation.casefold():
        return None
    if "own" in target and target[0] in {"my", "your", "our", "his", "her", "their"}:
        return "own"
    if "deceased" in target or (
        "someone" in target and "else" in target
        and "records" in heading.casefold() and _DECEASED_BENEFICIARY.search(heading)
    ):
        return "deceased"
    return None


def _application_heading(policy: str, citation: str) -> str:
    # Attach a heading only to a uniquely located rule on the next policy line.
    lines = policy.splitlines()
    positions = [index for index, line in enumerate(lines) if line.strip() == citation.strip()]
    if len(positions) == 1 and positions[0] > 0:
        heading = lines[positions[0] - 1].strip()
        if heading.casefold().startswith("apply for "):
            return heading
    return ""


def _has_records_role_rule(role: str, citation: str, clauses: list[str], policy: str) -> bool:
    # A role listed as an alternative must be cited under this exact rule.
    if role.casefold() != "researcher" or not citation.rstrip().endswith(":") or policy.count(citation) != 1:
        return False
    following = policy.partition(citation)[2].lstrip("\r\n")
    options = re.split(r"\r?\n(?=[A-Z]|\r?\n)", following, maxsplit=1)[0].splitlines()
    cited_lines = {line.strip() for clause in clauses for line in clause.splitlines()}
    return any(
        option in cited_lines and re.match(r"you have a general research interest\b", option, re.IGNORECASE)
        for option in options
    )


def _supports_application(
    requested: str, cited: str, citation: str, policy: str, clauses: list[str],
) -> bool:
    requested = _APPLICATION_BOUNDARY.split(requested, maxsplit=1)[0].rstrip()
    cited = _APPLICATION_BOUNDARY.split(cited, maxsplit=1)[0].rstrip()
    if bool(_REGISTRATION.match(requested)) != bool(_REGISTRATION.match(cited)):
        return False
    representative = _REPRESENTATIVE.search(requested)
    if representative and not _REPRESENTATIVE.search(cited):
        return False
    # A general representative rule does not establish permission to act for
    # a deceased beneficiary.
    if representative and _DECEASED_BENEFICIARY.search(requested) and not _DECEASED_BENEFICIARY.search(cited):
        return False
    requested_channels = {match.lastgroup for match in _APPLICATION_CHANNEL.finditer(requested)}
    cited_channels = {match.lastgroup for match in _APPLICATION_CHANNEL.finditer(cited)}
    if not requested_channels <= cited_channels:
        return False
    target, issuer, authority = _application_target(requested)
    # Some representative rules omit the benefit name and state who can act for
    # the applicant. Match the named target wherever the request specifies one.
    cited_target, cited_issuer, cited_authority = _application_target(cited)
    if issuer and cited_issuer and issuer != cited_issuer:
        return False
    if authority and authority != cited_authority:
        return False
    if role := _AS_ROLE.search(requested):
        unqualified_target, _, _ = _application_target(requested[:role.start()])
        if records_role := _service_records_role(unqualified_target):
            return records_role == _service_records_role(
                cited_target, citation, _application_heading(policy, citation),
            ) and _has_records_role_rule(role["role"], citation, clauses, policy)
    if records_role := _service_records_role(target):
        return records_role == _service_records_role(cited_target, citation, _application_heading(policy, citation))
    return not target or (representative is not None and not cited_target) or any(
        cited_target[offset:offset + len(target)] == target
        for offset in range(len(cited_target))
    )


def _has_scope_rule(
    clauses: list[str], scope: str, *, question: str = "", polarity: str | None = None, policy: str = "",
) -> bool:
    if scope == "application":
        requested = [
            (subject, match["action"]) for subject, action in _question_actions(question)
            if (match := _APPLICATION_ACTION.match(action))
        ]
        cited = []
        for clause in clauses:
            for text in _CLAUSE_END.split(clause):
                statement = _consequent(text)
                if match := _APPLICATION_RULE.match(statement):
                    modal = match["modal"].casefold()
                    if polarity != "yes" or "not" not in modal:
                        cited.append((match["action"], text, match["subject"], match["group"]))
                elif _APPLICATION_OPTION.match(statement):
                    cited.append((statement.strip(), text, None, None))
        return bool(cited) and all(
            any(_matches_application_subject(subject, cited_subject, group)
                and _supports_application(action, statement, text, policy, clauses)
                for statement, text, cited_subject, group in cited)
            for subject, action in requested
        )
    for clause in clauses:
        for statement in _CLAUSE_END.split(clause):
            conditional = _CONDITIONAL.search(statement)
            statement = _consequent(statement)
            if scope == "eligibility" and (qualification := _QUALIFICATION_RULE.search(statement)):
                if not _PROCEDURE_VERB.search(statement[:qualification.start()]):
                    return True
            if match := _OUTCOME_HEAD.match(statement):
                modal, action = match["modal"].casefold(), match["action"]
                if modal in {"is", "are"}:
                    if _PASSIVE_OUTCOME.match(action):
                        return True
                elif modal == "can":
                    if scope == "eligibility" and conditional and not statement.rstrip().endswith(":") and _is_outcome(action):
                        return True
                elif _is_outcome(action):
                    return True
    return False


def _action_words(action: str) -> list[str]:
    return [word for word in re.findall(r"\w+", action.casefold()) if word not in {"a", "an", "the"}]


def _has_matching_requirement(question: str, ground: Ground) -> bool:
    # A condition required for eligibility can rule it out when unmet.
    # Satisfying that condition cannot by itself establish eligibility.
    if (ground.direction, ground.formula_for, ground.polarity) != ("necessary", "yes", "no"):
        return False
    match = _QUESTION_HEAD.match(_consequent(question))
    requested = _ELIGIBILITY_ACTION.match(match["action"]) if match else None
    if requested is None:
        return False
    words = _action_words(requested[1])
    for clause in ground.clauses:
        for statement in _CLAUSE_END.split(clause):
            if requirement := _REQUIRED_ACTION.match(statement):
                action = _action_words(requirement["action"])
                if len(action) > 1 and words[:len(action)] == action:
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
    scopes = _question_scopes(packet.question)
    if any(
        not (_has_scope_rule(ground.clauses, scope, question=packet.question, polarity=ground.polarity,
                             policy=packet.policy)
             or scope == "eligibility" and _has_matching_requirement(packet.question, ground))
        for scope in scopes for ground in binding.grounds
    ):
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
