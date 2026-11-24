"""Recover a blind source hold using one pinned, applicable rule excerpt."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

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

_CHANNEL_PATTERNS: tuple[tuple[Channel, str], ...] = (
    (
        "postal",
        r"^(?:post|mail)$|\b(?:postal|(?:(?:by|via|through) (?:the )?|in the )post(?!-)|"
        r"by (?:u\.?s\.? )?mail|(?:certified|registered|regular|first[- ]class) mail|"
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


def _channel_preference(question: str) -> tuple[frozenset[Channel], bool]:
    question = qa._normalize(question)
    primary = re.split(r"\b(?:instead of|rather than)\b", question, maxsplit=1)[0]
    if not primary.strip() and "," in question:
        primary = question.split(",", 1)[1]
    explicit = channel_labels(primary)
    if explicit:
        return explicit, True
    if re.search(r"\b(?:write|writing|written|letter|correspondence)\b", primary):
        return _WRITTEN_CHANNELS, False
    return frozenset(), False


def lookup_role(question: str) -> LookupRole:
    """Classify explicit channel and arrangement questions from the literal ask."""
    question = qa._normalize(question)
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
        r"pay\b[^?]*\b(?:by|with|using|via)\b|(?:post|mail|send) (?:a |the |my )?payment|payment methods?)\b",
        question,
    ):
        return "payment_channel"
    if channel_labels(question) or re.search(
        r"\b(?:write|writing|written|letter|mail|contact|correspondence|enquir(?:y|ies)|inquir(?:y|ies))\b",
        question,
    ):
        return "contact_channel"
    return "substantive_rule"


def _lookup_words(text: str) -> set[str]:
    words = set(re.findall(r"[a-z]{4,}", text.casefold()))
    postal = {"write", "writing", "written", "letter", "letters", "postal", "post"}
    return (words - postal) | ({"written-channel"} if words & postal else set())


def rank_rule_candidates(
    first: source.SourceReviewCapture,
    *,
    operative_on: date,
    candidates: tuple[RuleCandidate, ...],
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
    query = _lookup_words(public["question"]) | _lookup_words(route.dependency)
    channels, explicit = (
        _channel_preference(public["question"])
        if role in {"contact_channel", "payment_channel"}
        else (frozenset(), False)
    )
    ranked = []
    for candidate in candidates:
        if candidate.role != role:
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
        augmented, _, (start_offset, end_offset) = view
        excerpt = qa._normalize(augmented["policy_text"][start_offset:end_offset])
        vocabulary = _lookup_words(excerpt)
        overlap = len(query & vocabulary)
        if overlap or matches_channel:
            ranked.append(
                (matches_channel, overlap / max(1, len(vocabulary)) ** 0.5, excerpt, candidate)
            )
    ranked.sort(
        key=lambda entry: (
            -entry[0],
            -entry[1],
            entry[3].rule.source.document_id,
            entry[3].rule.source.spans,
        )
    )
    unique: dict[str, RuleCandidate] = {}
    for _, _, excerpt, candidate in ranked:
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
    rule: records.DatedPolicyText,
) -> RuleRecovery | None:
    """Prepare the same blind question with one caller-qualified operative excerpt."""
    if route_gap(first).action != "lookup_rule":
        return None
    return _prepare(qa._strict(first.request_bytes)["public"], operative_on, rule)


def _prepare(
    public: dict[str, Any], operative_on: date, rule: records.DatedPolicyText
) -> RuleRecovery | None:
    view = _new_rule_view(public, operative_on, rule)
    if view is None:
        return None
    augmented, snapshot, span = view
    return RuleRecovery(source.prepare_source_review(augmented), snapshot, span)


def _new_rule_view(
    public: dict[str, Any], operative_on: date, rule: records.DatedPolicyText
) -> tuple[dict[str, Any], str, tuple[int, int]] | None:
    if len(rule.source.spans) != 1:
        raise ValueError("rule recovery requires exactly one pinned excerpt")
    augmented, snapshot, spans = records._dated_policy_view(
        public, operative_on=operative_on, rules=(rule,)
    )
    (span,) = spans
    excerpt = augmented["policy_text"][span[0] : span[1]]
    if qa._normalize(excerpt) in qa._normalize(public["policy_text"]):
        return None
    return augmented, snapshot, span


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
    rule: records.DatedPolicyText,
) -> dict[str, Any] | None:
    """Request an independent first response only for an eligible procedure binary."""
    outcome = resolve_recovery(first, followup, operative_on=operative_on, rule=rule)
    if outcome["reason"] != "procedure_scope_required" or followup is None:
        return None
    return _scope_request(first, followup)


def _denial_request(
    followup: source.SourceReviewCapture, outcome: dict[str, Any], *, combined: bool = False
) -> dict[str, Any]:
    protocol = denial_support.COMBINED_PROTOCOL if combined else denial_support.PROTOCOL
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
        {**public, "id": f"c-{identity}"}, outcome["denial_rule_ids"], protocol=protocol
    )


def prepare_denial_review(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: records.DatedPolicyText,
    scope: source.ScopeAssessment | None = None,
    scope_review: source.SourceReviewCapture | None = None,
    combined: bool = False,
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
    )
    if (
        outcome["reason"] not in {"denial_review_required", "combined_denial_review_required"}
        or followup is None
    ):
        return None
    return _denial_request(followup, outcome, combined=combined)


def resolve_recovery(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture | None,
    *,
    operative_on: date,
    rule: records.DatedPolicyText,
    scope: source.ScopeAssessment | None = None,
    scope_review: source.SourceReviewCapture | None = None,
    denial_review: source.SourceReviewCapture | None = None,
    combined_denial: bool = False,
) -> dict[str, Any]:
    """Require new, applicable citations before releasing a recovered binary.

    For contact, payment and arrangement procedures, the evaluator must confirm
    that the cited rule supports the answer to the full question, including the
    requested action, channel and prerequisites. An independent blind first
    response qualifies by reaching the same answer and citing the same new rule.
    A recovered NO requires a citation-bound blocker. The opt-in combined
    review covers scope and the blocker in one independently captured reply.
    """
    if scope is not None and scope_review is not None:
        raise ValueError("provide one procedure scope assessment")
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
    start, end = plan.excerpt_span
    new_citations = [
        item
        for item in cited
        if item["source"] == "policy_text"
        and start <= item["start"] < item["end"] <= end
        and qa._normalize(item["quote"]) not in prior_text
    ]
    if not new_citations:
        return {**outcome, "reason": "new_rule_citation_missing"}
    new_ids = {item["citation_id"] for item in new_citations}
    combined = combined_denial and reply.answer == "no"
    if combined and (scope is not None or scope_review is not None):
        raise ValueError("combined denial review cannot use a serial scope assessment")
    if scope is not None:
        outcome["scope_assessment"] = scope.model_dump(mode="json")
        if scope.scope != "full_question" or new_ids.isdisjoint(scope.evidence_ids):
            return {**outcome, "reason": "rule_scope_unconfirmed"}
        new_ids.intersection_update(scope.evidence_ids)
    elif not combined and lookup_role(prior["question"]) in {
        "contact_channel",
        "payment_channel",
        "arrangement_procedure",
    }:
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
        if denial_review is None:
            reason = "combined_denial_review_required" if combined else "denial_review_required"
            return {**outcome, "reason": reason}
        request = _denial_request(followup, outcome, combined=combined)
        if denial_review.request_bytes != io._canonical(request):
            raise ValueError("denial review does not match its reconstructed request")
        io.verify_capture_receipt(
            denial_review.trusted_receipt,
            request_bytes=denial_review.request_bytes,
            reply_bytes=denial_review.raw_reply,
        )
        checked = denial_support.validate_reply(request, denial_review.raw_reply)
        outcome["denial_review_receipt"] = denial_review.trusted_receipt
        outcome["denial_review"] = checked.model_dump(mode="json")
        if checked.blocker is None:
            return {**outcome, "reason": "denial_blocker_unconfirmed"}
    return {**outcome, "answer": reply.answer, "reason": "recovered_with_new_rule"}
