"""Recover a blind source hold using pinned, applicable rule excerpts."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, cast

from bench import answer_specific_affirmative_support as affirmative
from bench import answer_specific_denial_support as denial_support
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_record_answer as records
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-dated-rule-recovery-v5"
_SCOPE_BINDING = "policy-qa-dated-rule-recovery-v4"
Action = Literal["lookup_rule", "clarify_fact", "pass_through"]
EvidenceRole = Literal[
    "contact_channel", "payment_channel", "arrangement_procedure", "substantive_rule"
]
LookupRole = EvidenceRole | Literal["case_decision"]
Channel = Literal["postal", "email", "phone", "webchat", "web_form"]
CombinedDenial = bool | Literal["refutation", "satisfied_requirement"]
_QUOTED_DENIAL_PROTOCOLS = {
    "refutation": denial_support.REFUTATION_PROTOCOL,
    "satisfied_requirement": denial_support.SATISFIED_REQUIREMENT_PROTOCOL,
}
AffirmativeMode = Literal[True, "literal_modality"]
Ranking = Literal["lexical", "weighted"]
RuleEvidence = records.DatedPolicyText | tuple[records.DatedPolicyText, ...]

_CHANNEL_PATTERNS: tuple[tuple[Channel, str], ...] = (
    (
        "postal",
        r"^(?:post|mail)$|\b(?:postal|(?:(?:by|via|through) (?:the )?|in the )post(?!-)|"
        r"(?:by|via) (?:u\.?s\.? )?mail|by mailing|"
        r"(?:certified|registered|regular|first[- ]class) mail|"
        r"mailing address|(?:post|mail|send|sending|write|writing) "
        r"(?:a |the |my |our |your )?letter)\b",
    ),
    (
        "email",
        r"\be[ -]?mail(?:s|ed|ing)?\b|"
        r"\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b",
    ),
    ("phone", r"\b(?:phone|telephone|call|calling|ring)\b"),
    ("webchat", r"\b(?:web[ -]?chat|live chat)\b"),
    (
        "web_form",
        r"\b(?:online forms?|online portal|web forms?|online case management system|"
        r"(?:through|via) (?:the )?world wide web)\b",
    ),
)
_WRITTEN_CHANNELS: frozenset[Channel] = frozenset({"postal", "email"})
_DIGITAL_ACTION = re.compile(
    r"\b(?P<action>apply|claim|file|submit|fill in|update|renew|register|request|appeal|report|pay)"
    r"(?: (?!(?:i|we|he|she|you|they|who|which|that|if|because|after|before|"
    r"made|bought|purchased|received|submitted)\b)[\w'’-]+){0,8}"
    r" (?:online|electronically|(?:on|via|through|using) (?:[\w'’-]+ ){0,4}website)"
    r"(?=$|[?,.;:]| (?:if|when|while|from|without|rather|instead|or|and|today|before|after|with)\b)"
)
_CHANNEL_AS_EVIDENCE = re.compile(
    r"\b(?:use|provide|submit|cite|treat|rely on) (?:an? |the |my |our |their |this |these )?"
    r"(?:e[ -]?mails?|letters?|correspondence|(?:telephone|phone) numbers?)\b"
    r"[^?;,.]{0,72}\bas (?:evidence|proof)\b"
)
_RECEIPT_CHANNEL = re.compile(
    r"\b(?:got|receiv(?:ed|ing)) (?:[\w'’-]+ ){0,8}(?:by|via|over) "
    r"(?:e[ -]?mail|mail|post|(?:the )?(?:telephone|phone))\b"
)
_DIGITAL_OPERATIONS = {
    "apply": "submit",
    "file": "submit",
    "fill in": "submit",
    "report": "update",
}
_RANK_STOP_WORDS = frozenset(
    "the and but for are you have has been was were from with this that your they their will "
    "would could should how why can may must did does had out into there than what when where "
    "whether under about over through case supplier applicable evidence supplied policy rule "
    "leaves open".split()
)


@dataclass(frozen=True)
class GapRoute:
    answer: source.Answer
    action: Action
    basis: str
    dependency: str


@dataclass(frozen=True)
class RuleRecovery:
    request: dict[str, Any]
    source_snapshot_sha256: str
    excerpt_span: tuple[int, int]
    additional_spans: tuple[tuple[int, int], ...] = ()

    @property
    def excerpt_spans(self) -> tuple[tuple[int, int], ...]:
        return (self.excerpt_span, *self.additional_spans)


@dataclass(frozen=True)
class RuleCandidate:
    """A pinned rule with caller-supplied evidence role and optional channel scope.

    Set channel_scope_complete only if the excerpt cannot answer the request
    for channels outside the set. Include channels covered by prohibitions.
    Extracted mentions and headings alone do not establish completeness.
    """

    rule: records.DatedPolicyText
    role: EvidenceRole
    channels: frozenset[Channel] = frozenset()
    channel_scope_complete: bool = False


def channel_labels(text: str) -> frozenset[Channel]:
    """Find channel mentions for ranking. The set can be incomplete."""
    text = qa._normalize(text)
    return frozenset(channel for channel, pattern in _CHANNEL_PATTERNS if re.search(pattern, text))


def _routing_text(question: str) -> str:
    """Keep the requested channel distinct from a channel in the case history."""
    return _RECEIPT_CHANNEL.sub("", _CHANNEL_AS_EVIDENCE.sub("", qa._normalize(question)))


def _channel_preference(question: str) -> tuple[frozenset[Channel], bool]:
    question = _routing_text(question)
    primary = re.split(r"\b(?:instead of|rather than)\b", question, maxsplit=1)[0]
    if not primary.strip() and "," in question:
        primary = question.split(",", 1)[1]
    explicit = channel_labels(primary)
    if _DIGITAL_ACTION.search(primary) and (not explicit or " or " in primary):
        # Digital submission is broader than a web form. It can prioritize one but cannot
        # exclude email or other channels that satisfy the question.
        return explicit | {"web_form"}, False
    if explicit:
        return explicit, True
    if re.search(r"\b(?:write|writing|written|letter|correspondence)\b", primary):
        return _WRITTEN_CHANNELS, False
    return frozenset(), False


def lookup_role(question: str) -> LookupRole:
    """Classify explicit channel and arrangement questions from the literal ask."""
    question = _routing_text(question)
    arrangement = re.search(
        r"\b(?:install?ments?|arrangements?|payment plan|time to pay)\b", question
    )
    if arrangement and re.search(
        r"^(?:did|has|have|is|are|was|were)\b.*\b(?:accept(?:ed)?|approv(?:e|ed)|agree(?:d)?|grant(?:ed)?)\b",
        question,
    ):
        return "case_decision"
    if arrangement and re.search(
        r"\b(?:arrang(?:e|ing)|set(?:ting)? up|enough|suffic(?:e|ient)|secure|finali[sz]e)\b",
        question,
    ):
        return "arrangement_procedure"
    if re.search(
        r"\b(?:pay(?:ment)? (?:by|with|using|via|online|in person)|"
        r"pay\b(?: (?!because\b|after\b|before\b|if\b|when\b|which\b|but\b|unless\b|while\b)"
        r"[\w’'-]+){0,8} (?:by|with|using|via)\b|(?:post|mail|send) (?:a |the |my )?payment|"
        r"payment methods?|ways? to pay|"
        r"(?:use|using) (?:[\w'’-]+ ){0,5}(?:credit|debit) card to pay|"
        r"set ?up (?:a )?direct debit)\b",
        question,
    ):
        return "payment_channel"
    if digital := _DIGITAL_ACTION.search(question):
        return "payment_channel" if digital["action"] == "pay" else "contact_channel"
    if channel_labels(question) or re.search(
        r"\b(?:write|writing|written|letter|mail|contact(?:ing|ed)?|correspondence|"
        r"enquir(?:y|ies)|inquir(?:y|ies))\b",
        question,
    ):
        return "contact_channel"
    return "substantive_rule"


def _lookup_words(text: str, *, weighted: bool = False) -> set[str]:
    words = set(re.findall(r"[a-z0-9]{2,}" if weighted else r"[a-z]{4,}", text.casefold()))
    if weighted:
        words.difference_update(_RANK_STOP_WORDS)
    postal = {"write", "writing", "written", "letter", "letters", "postal", "post"}
    return (words - postal) | ({"written-channel"} if words & postal else set())


def _route_operation(question: str) -> str | None:
    routed = _routing_text(question)
    if match := _DIGITAL_ACTION.search(routed):
        action = match["action"]
        return _DIGITAL_OPERATIONS.get(action, action)
    if re.search(r"\brequest\b[^?]*\bcontact(?:ing)?\b", routed):
        return "request"
    if re.search(r"\b(?:who(?:m)?|how)\b[^?]*\bcontact\b|\bhelpline\b[^?]*\bcall\b", routed):
        return "contact"
    if re.search(r"\bwrite (?:an? |the )?(?:statement|letter)\b", routed):
        return "written_request"
    return None


def _supports_route_operation(excerpt: str, action: str) -> bool:
    lines = [qa._normalize(line) for line in excerpt.splitlines()]
    for line in lines:
        if line.startswith("get help "):
            continue
        if match := _DIGITAL_ACTION.search(line):
            if _DIGITAL_OPERATIONS.get(match["action"], match["action"]) == action:
                return True
    if action == "contact":
        return any(
            re.search(
                r"\bcontact (?!(?:details|form|information|number|page)\b)[a-z][a-z0-9-]*\b", line
            )
            or re.search(
                r"\b(?:call(?:ing)?|phone|telephone) (?:us|your|the|[0-9][0-9 -]+)\b", line
            )
            for line in lines
        )
    if action == "written_request":
        return any(
            re.search(r"\bwrite to\b|\b(?:send|post) (?:an? |the )?letter\b", line)
            for line in lines
        )
    # Written requests sometimes give the action and address in separate
    # paragraphs. The whole eligible excerpt must provide both.
    return (
        action == "request"
        and (
            bool(channel_labels(excerpt) & _WRITTEN_CHANNELS)
            or any(re.search(r"\bwrite to\b", line) for line in lines)
        )
        and any(re.search(r"\brequest\b", line) for line in lines)
    )


def rank_rule_candidates(
    first: source.SourceReviewCapture,
    *,
    operative_on: date,
    candidates: tuple[RuleCandidate, ...],
    ranking: Ranking = "lexical",
) -> tuple[RuleCandidate, ...]:
    """Rank new, operative excerpts within the registered requested evidence role."""
    route = route_gap(first)
    if route.action != "lookup_rule":
        return ()
    public = qa._strict(first.request_bytes)["public"]
    role = lookup_role(public["question"])
    if role == "case_decision":
        return ()
    if type(operative_on) is not date:
        raise ValueError("an exact operative date is required")
    if ranking not in {"lexical", "weighted"}:
        raise ValueError("unknown rule ranking")
    weighted = ranking == "weighted"
    question_words = _lookup_words(public["question"], weighted=weighted)
    scenario_words = _lookup_words(public["scenario"], weighted=True) if weighted else set()
    query = question_words | scenario_words | _lookup_words(route.dependency, weighted=weighted)
    channels, explicit = (
        _channel_preference(public["question"])
        if role in {"contact_channel", "payment_channel"}
        else (frozenset(), False)
    )
    operation = (
        _route_operation(public["question"])
        if role in {"contact_channel", "payment_channel"}
        else None
    )
    eligible = []
    for candidate in candidates:
        role_matches = candidate.role == role
        if not role_matches and (operation is None or candidate.role != "substantive_rule"):
            continue
        matches_channel = not channels.isdisjoint(candidate.channels)
        if explicit and candidate.channel_scope_complete and not matches_channel:
            continue
        rule = candidate.rule
        # Validate dates before filtering inapplicable editions.
        start, end, published = rule.effective_from, rule.effective_until, rule.source.document_date
        if (
            type(start) is not date
            or type(published) is not date
            or (end is not None and (type(end) is not date or end <= start))
        ):
            raise ValueError("invalid rule candidate dates")
        if operative_on < max(start, published) or (end is not None and operative_on >= end):
            continue
        view = _new_rule_view(public, operative_on, rule)
        if view is None:
            continue
        augmented, _, ((start_offset, end_offset),) = view
        body = augmented["policy_text"][start_offset:end_offset]
        operation_matches = operation is not None and _supports_route_operation(body, operation)
        if not role_matches and not operation_matches:
            continue
        excerpt = qa._normalize(body)
        vocabulary = _lookup_words(excerpt, weighted=weighted)
        eligible.append((matches_channel, operation_matches, excerpt, candidate, vocabulary))
    weights = {}
    if weighted:
        passages = {excerpt: vocabulary for _, _, excerpt, _, vocabulary in eligible}
        frequency = Counter(term for vocabulary in passages.values() for term in vocabulary)
        weights = {
            term: (1.0 if term in question_words else 0.35 if term in scenario_words else 0.2)
            * math.log1p((len(passages) + 1) / (frequency[term] + 1))
            for term in query
        }
    ranked = []
    for matches_channel, operation_matches, excerpt, candidate, vocabulary in eligible:
        matched = query & vocabulary
        overlap = math.fsum(weights[term] for term in sorted(matched)) if weighted else len(matched)
        if matched or matches_channel or operation_matches:
            ranked.append(
                (
                    matches_channel,
                    operation_matches,
                    overlap / math.sqrt(max(1, len(vocabulary))),
                    excerpt,
                    candidate,
                )
            )
    ranked.sort(
        key=lambda entry: (
            -entry[0],
            -entry[1],
            -entry[2],
            entry[4].rule.source.document_id,
            entry[4].rule.source.spans,
        )
    )
    unique: dict[str, RuleCandidate] = {}
    for _, _, _, excerpt, candidate in ranked:
        unique.setdefault(excerpt, candidate)
    return tuple(unique.values())


def _blind_review(
    capture: source.SourceReviewCapture,
    request: dict[str, Any],
    scope: source.ScopeAssessment | None = None,
) -> source.SourceReviewReply:
    source.verify_source_review_request(request)
    if capture.request_bytes != io._canonical(request):
        raise ValueError("source capture does not match its reconstructed request")
    assessments = {}
    if scope is not None:
        if scope.request_sha256 != capture.trusted_receipt["request_sha256"]:
            raise ValueError("scope assessment belongs to a different follow-up request")
        assessments[scope.request_sha256] = scope
    source._check_review(capture, source.PublicCase.model_validate(request["public"]), assessments)
    reply: source.SourceReviewReply = source.SourceReviewReply.model_validate(
        qa._strict(capture.raw_reply)
    )
    return reply


def route_gap(capture: source.SourceReviewCapture) -> GapRoute:
    """Keep source and case-fact gaps separate before collecting more evidence."""
    request = qa._strict(capture.request_bytes)
    reply = _blind_review(capture, request)
    catalog = qa.legacy._citation_map(request)
    domains = {catalog[evidence]["source"] for evidence in reply.evidence_ids}
    action: Action = "pass_through"
    if domains.intersection({"question", "scenario"}):
        if reply.basis == "missing_rule":
            action = "lookup_rule"
        elif reply.basis == "missing_fact" and "policy_text" in domains:
            action = "clarify_fact"
    return GapRoute(reply.answer, action, reply.basis, reply.reason)


def prepare_recovery(
    first: source.SourceReviewCapture,
    *,
    operative_on: date,
    rule: RuleEvidence,
) -> RuleRecovery | None:
    """Prepare the same blind question with caller-qualified operative excerpts."""
    if route_gap(first).action != "lookup_rule":
        return None
    return _prepare(qa._strict(first.request_bytes)["public"], operative_on, rule)


def _prepare(public: dict[str, Any], operative_on: date, rule: RuleEvidence) -> RuleRecovery | None:
    view = _new_rule_view(public, operative_on, rule)
    if view is None:
        return None
    augmented, snapshot, (first, *rest) = view
    if rest:
        # Bind the whole evidence set to the multi-passage request. Identical
        # rendered excerpts can come from different pinned files or windows.
        augmented["policy_text"] += f"\n\nSource snapshot SHA-256 {snapshot}"
    return RuleRecovery(source.prepare_source_review(augmented), snapshot, first, tuple(rest))


def _new_rule_view(
    public: dict[str, Any], operative_on: date, rule: RuleEvidence
) -> tuple[dict[str, Any], str, tuple[tuple[int, int], ...]] | None:
    rules = (rule,) if isinstance(rule, records.DatedPolicyText) else rule
    if any(len(value.source.spans) != 1 for value in rules):
        raise ValueError("rule recovery requires exactly one pinned excerpt per rule")
    augmented, snapshot, spans = records._dated_policy_view(
        public, operative_on=operative_on, rules=rules
    )
    prior_text = qa._normalize(public["policy_text"])
    if all(
        qa._normalize(augmented["policy_text"][start:end]) in prior_text for start, end in spans
    ):
        return None
    return augmented, snapshot, spans


def _scope_request(
    first: source.SourceReviewCapture, followup: source.SourceReviewCapture
) -> dict[str, Any]:
    # Bind the blind packet to this pair of first replies without showing either answer.
    identity = io._digest(
        io._canonical([_SCOPE_BINDING, first.trusted_receipt, followup.trusted_receipt])
    )[:24]
    public = qa._strict(followup.request_bytes)["public"]
    return source.prepare_source_review({**public, "id": f"c-{identity}"})


def prepare_scope_review(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: RuleEvidence,
    require_scope: bool = False,
) -> dict[str, Any] | None:
    """Request an independent first response only for an eligible procedure binary."""
    outcome = resolve_recovery(
        first, followup, operative_on=operative_on, rule=rule, require_scope=require_scope
    )
    if outcome["reason"] != "procedure_scope_required" or followup is None:
        return None
    return _scope_request(first, followup)


def _denial_request(
    followup: source.SourceReviewCapture,
    outcome: dict[str, Any],
    *,
    combined: CombinedDenial = False,
) -> dict[str, Any]:
    if combined in _QUOTED_DENIAL_PROTOCOLS:
        protocol = _QUOTED_DENIAL_PROTOCOLS[combined]
        proposition = outcome["candidate_proposition"]
    else:
        protocol = denial_support.COMBINED_PROTOCOL if combined else denial_support.PROTOCOL
        proposition = None
    identity = io._digest(
        io._canonical(
            [
                protocol,
                outcome["first_receipt"],
                outcome["followup_receipt"],
                outcome.get("scope_review_receipt"),
                outcome.get("scope_assessment"),
                outcome["denial_rule_ids"],
            ]
        )
    )[:24]
    public = qa._strict(followup.request_bytes)["public"]
    return denial_support.prepare_request(
        {**public, "id": f"c-{identity}"},
        outcome["denial_rule_ids"],
        protocol=protocol,
        proposition=proposition,
    )


def prepare_denial_review(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: RuleEvidence,
    scope: source.ScopeAssessment | None = None,
    scope_review: source.SourceReviewCapture | None = None,
    combined: CombinedDenial = False,
    require_scope: bool = False,
) -> dict[str, Any] | None:
    """Request a sourced blocker only after a recovered NO clears the earlier checks."""
    outcome = resolve_recovery(
        first,
        followup,
        operative_on=operative_on,
        rule=rule,
        scope=scope,
        scope_review=scope_review,
        combined_denial=combined,
        require_scope=require_scope,
    )
    if (
        outcome["reason"] not in {"denial_review_required", "combined_denial_review_required"}
        or followup is None
    ):
        return None
    return _denial_request(followup, outcome, combined=combined)


def _affirmative_request(
    followup: source.SourceReviewCapture, outcome: dict[str, Any], *, mode: AffirmativeMode
) -> dict[str, Any]:
    protocol = (
        affirmative.MODALITY_PROTOCOL
        if mode == "literal_modality"
        else affirmative.READING_PROTOCOL
    )
    identity = io._digest(
        io._canonical([protocol, outcome["first_receipt"], followup.trusted_receipt])
    )[:24]
    public = qa._strict(followup.request_bytes)["public"]
    return affirmative.prepare_request(
        {**public, "id": f"c-{identity}"},
        outcome["candidate_proposition"],
        outcome["affirmative_rule_ids"],
        protocol=protocol,
    )


def prepare_affirmative_review(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: RuleEvidence,
    mode: AffirmativeMode = True,
) -> dict[str, Any] | None:
    """Freeze the combined whole-question and permission check for a recovered YES."""
    outcome = resolve_recovery(
        first, followup, operative_on=operative_on, rule=rule, affirmative_proof=mode
    )
    if outcome["reason"] != "affirmative_review_required" or followup is None:
        return None
    return _affirmative_request(followup, outcome, mode=mode)


def _bound_review(request: dict[str, Any], capture: source.SourceReviewCapture, phase: str) -> None:
    if capture.request_bytes != io._canonical(request):
        raise ValueError(f"{phase} review does not match its reconstructed request")
    io.verify_capture_receipt(
        capture.trusted_receipt, request_bytes=capture.request_bytes, reply_bytes=capture.raw_reply
    )


def _operative_quote(
    item: dict[str, Any],
    plan: RuleRecovery,
    *,
    allow_context: bool,
) -> str:
    """Find the operative portion of a citation that touches exactly one excerpt."""
    left, right = item["start"], item["end"]
    overlaps = [(a, b) for a, b in plan.excerpt_spans if left < b and a < right]
    if len(overlaps) != 1:
        return ""
    ((begin, end),) = overlaps
    if begin <= left < right <= end:
        return cast(str, item["quote"])
    if not allow_context:
        return ""
    # Repeated lines get unique contextual handles in the legacy catalog. Let
    # a separate proof cite those handles, using only complete operative lines.
    text: str = plan.request["public"]["policy_text"]
    start, stop = max(begin, left), min(end, right)
    if start > begin and text[start - 1] != "\n":
        newline = text.find("\n", start, stop)
        if newline == -1:
            return ""
        start = newline + 1
    if stop < end and text[stop] != "\n":
        stop = text.rfind("\n", start, stop)
        if stop == -1:
            return ""
    return text[start:stop]


def resolve_recovery(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: RuleEvidence,
    scope: source.ScopeAssessment | None = None,
    scope_review: source.SourceReviewCapture | None = None,
    denial_review: source.SourceReviewCapture | None = None,
    combined_denial: CombinedDenial = False,
    affirmative_proof: Literal[False] | AffirmativeMode = False,
    affirmative_review: source.SourceReviewCapture | None = None,
    require_scope: bool = False,
) -> dict[str, Any]:
    """Require new, applicable citations before releasing a recovered binary.

    For contact, payment and arrangement procedures, the evaluator must confirm
    that the cited rule supports the answer to the full question, including the
    requested action, channel and prerequisites. An independent blind first
    response qualifies by reaching the same answer and citing the same new rule.
    A recovered NO requires a citation-bound blocker. The opt-in combined
    review covers scope and the blocker in one independently captured reply.
    The refutation variant checks a frozen positive proposition and can cite
    an exemption to an asserted duty or a rule directly establishing its contrary.
    The affirmative proof option independently checks the full proposition
    and its material prerequisites in one review for a recovered YES. The
    literal-modality version focuses on the degree of commitment asked.
    """
    if scope is not None and scope_review is not None:
        raise ValueError("provide one procedure scope assessment")
    if affirmative_review is not None and not affirmative_proof:
        raise ValueError("affirmative review requires the affirmative proof option")
    route = route_gap(first)
    outcome = {
        "protocol": PROTOCOL,
        "first_receipt": first.trusted_receipt,
        "first_answer": route.answer,
        "answer": route.answer,
        "action": route.action,
        "dependency": route.dependency,
    }
    prior = qa._strict(first.request_bytes)["public"]
    plan = _prepare(prior, operative_on, rule) if route.action == "lookup_rule" else None
    if plan is None:
        if followup is not None:
            raise ValueError("follow-up supplied without an eligible rule recovery request")
        reason = "no_new_rule" if route.action == "lookup_rule" else route.action
        return {**outcome, "reason": reason}
    outcome["source_snapshot_sha256"] = plan.source_snapshot_sha256
    if followup is None:
        return {**outcome, "reason": "followup_unavailable"}
    reply = _blind_review(followup, plan.request, scope)
    outcome["followup_receipt"] = followup.trusted_receipt
    if reply.answer == "abstain":
        return {**outcome, "reason": "followup_abstained"}
    catalog = qa.legacy._citation_map(plan.request)
    cited = [catalog[key] for key in reply.evidence_ids]
    if not any(item["source"] in {"question", "scenario"} for item in cited):
        return {**outcome, "reason": "original_context_uncited"}
    prior_text = qa._normalize(prior["policy_text"])
    allow_context = len(plan.excerpt_spans) > 1 and (
        bool(affirmative_proof)
        if reply.answer == "yes"
        else combined_denial in _QUOTED_DENIAL_PROTOCOLS
    )
    new_ids: set[str] = set()
    contextual_quotes: dict[str, str] = {}
    for item in cited:
        if item["source"] != "policy_text":
            continue
        quote = _operative_quote(item, plan, allow_context=allow_context)
        if not quote.strip() or qa._normalize(quote) in prior_text:
            continue
        key = item["citation_id"]
        new_ids.add(key)
        if quote != item["quote"]:
            contextual_quotes[key] = quote
    if not new_ids:
        return {**outcome, "reason": "new_rule_citation_missing"}

    def proof_cites_rule(rule_id: str, rule_quote: str) -> bool:
        body = contextual_quotes.get(rule_id)
        return body is None or (rule_quote in body and qa._normalize(rule_quote) not in prior_text)

    if affirmative_proof and reply.answer == "yes":
        if scope is not None or scope_review is not None:
            raise ValueError("affirmative proof cannot use a serial scope assessment")
        outcome["candidate_proposition"] = reply.yes_means
        outcome["affirmative_rule_ids"] = sorted(new_ids)
        if affirmative_review is None:
            return {**outcome, "reason": "affirmative_review_required"}
        request = _affirmative_request(followup, outcome, mode=affirmative_proof)
        _bound_review(request, affirmative_review, "affirmative")
        proof = affirmative.validate_reply(request, affirmative_review.raw_reply)
        outcome["affirmative_review_receipt"] = affirmative_review.trusted_receipt
        outcome["affirmative_review"] = proof.model_dump(mode="json")
        support = proof.support
        if (
            support is None
            or not affirmative.supports_affirmative(proof)
            or not proof_cites_rule(support.rule_id, support.rule_quote)
        ):
            return {**outcome, "reason": "affirmative_support_unconfirmed"}
        return {**outcome, "answer": "yes", "reason": "recovered_with_new_rule"}
    combined: CombinedDenial = combined_denial if reply.answer == "no" else False
    if combined and (scope is not None or scope_review is not None):
        raise ValueError("combined denial review cannot use a serial scope assessment")
    if scope is not None:
        outcome["scope_assessment"] = scope.model_dump(mode="json")
        if scope.scope != "full_question" or new_ids.isdisjoint(scope.evidence_ids):
            return {**outcome, "reason": "rule_scope_unconfirmed"}
        new_ids.intersection_update(scope.evidence_ids)
    elif not combined and (
        require_scope
        or lookup_role(prior["question"])
        in {"contact_channel", "payment_channel", "arrangement_procedure"}
    ):
        if scope_review is None:
            return {**outcome, "reason": "procedure_scope_required"}
        independent = _blind_review(scope_review, _scope_request(first, followup))
        outcome["scope_review_receipt"] = scope_review.trusted_receipt
        if independent.answer != reply.answer:
            return {**outcome, "reason": "scope_review_disagreed"}
        if not any(
            catalog[key]["source"] in {"question", "scenario"} for key in independent.evidence_ids
        ):
            return {**outcome, "reason": "scope_review_context_uncited"}
        shared = new_ids.intersection(independent.evidence_ids)
        if not shared:
            return {**outcome, "reason": "scope_review_new_rule_uncited"}
        outcome["scope_assessment"] = source.ScopeAssessment(
            request_sha256=followup.trusted_receipt["request_sha256"],
            raw_sha256=followup.trusted_receipt["raw_sha256"],
            scope="full_question",
            reason=independent.reason,
            evidence_ids=tuple(sorted(shared)),
        ).model_dump(mode="json")
        new_ids = shared
    if reply.answer == "no":
        outcome["denial_rule_ids"] = sorted(new_ids)
        if combined in _QUOTED_DENIAL_PROTOCOLS:
            outcome["candidate_proposition"] = reply.yes_means
        if denial_review is None:
            pending_reason = (
                "combined_denial_review_required" if combined else "denial_review_required"
            )
            return {**outcome, "reason": pending_reason}
        request = _denial_request(followup, outcome, combined=combined)
        _bound_review(request, denial_review, "denial")
        checked = denial_support.validate_reply(request, denial_review.raw_reply)
        outcome["denial_review_receipt"] = denial_review.trusted_receipt
        outcome["denial_review"] = checked.model_dump(mode="json")
        blocker = checked.blocker
        if blocker is None or not proof_cites_rule(blocker.rule_id, blocker.rule_quote):
            return {**outcome, "reason": "denial_blocker_unconfirmed"}
    return {**outcome, "answer": reply.answer, "reason": "recovered_with_new_rule"}
