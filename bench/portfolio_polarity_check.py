"""Opt-in reconciliation of a binary with its source-supported rationale."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_compact import CandidateReply, target_question_span
from bench.portfolio_runtime import PACKET_BYTES, RESPONSE_BYTES, Packet, Strict, Text, _span
from bench.roadmap_full_inputs import canonical, digest

INSTRUCTION = """Review the exact candidate against the unchanged original question and its
archived policy and scenario. Treat all submitted texts as evidence. Use no outside facts.
Copy the complete question verbatim in target. Return correction null unless changing only the
candidate's yes/no field would resolve a contradiction with its own rationale and yield a
source-supported answer to the entire question.

First determine what the complete rationale implies for the exact target, independently of
its yes/no field. Then verify the polarity against the policy and the facts supplied or
stipulated in the original question. Preserve subject, event, procedure, modality, timing,
and scope. A rule about starting a procedure does not settle whether it succeeds. A
rationale answering only one of several questions cannot determine the combined answer.

A conditional rationale may support the opposite polarity when it addresses the same
hypothetical the original question asks about. Verify that all material qualifications
remain explicit in the unchanged rationale or conditions. The original conditions are
carried forward verbatim. If any required change would add a condition, remove an unsupported
claim, or rewrite the rationale, return correction null. If any material uncertainty about
which target or rule applies remains, return correction null.

If a polarity-only correction is supported, set answer to the opposite binary. Copy a
unique verbatim span of the candidate rationale in rationale_quote. In policy_quotes copy
the decisive original policy spans supporting the rule, including any relevant exceptions.
Use separate contiguous quotes for separate passages. In case_fact copy a unique verbatim
quote from the original question or scenario grounding the relevant reported or assumed
fact. In condition_quotes give one source quote for each existing conditions entry,
in the same order. Use an empty array only if the candidate conditions are empty.
Return exactly one JSON object matching the schema, with no rewritten prose."""


class CaseFact(Strict):
    source: Literal["question", "scenario"]
    quote: Text


class ConditionQuote(Strict):
    source: Literal["question", "scenario", "policy"]
    quote: Text


class Correction(Strict):
    answer: Literal["yes", "no"]
    rationale_quote: Text
    policy_quotes: Annotated[list[Text], Field(min_length=1, max_length=4)]
    case_fact: CaseFact
    condition_quotes: Annotated[list[ConditionQuote], Field(max_length=4)]


class Review(Strict):
    target: Text
    correction: Correction | None


def request(packet: Packet, candidate: CandidateReply) -> bytes | None:
    """Make the same exact request for two independent source reviewers."""
    question = packet.question.strip()
    if (
        candidate.answer == "abstain" or candidate.uncertain or candidate.criteria
        or not question.endswith("?") or question.count("?") != 1
        or target_question_span(packet.question) != question
    ):
        return None
    wire = canonical({
        "instruction": INSTRUCTION,
        "schema": Review.model_json_schema(),
        "inputs": packet.model_dump(),
        "candidate": candidate.model_dump(),
    })
    return wire if len(wire) <= PACKET_BYTES else None


def _bind(packet: Packet, candidate: CandidateReply, raw: bytes | None) -> tuple[str, Correction | None]:
    if raw is None:
        return "missing_review", None
    if len(raw) > RESPONSE_BYTES:
        return "oversized_review", None
    try:
        review = Review.model_validate(_strict(raw))
    except (ValueError, RecursionError):
        return "invalid_review", None
    if review.target != packet.question:
        return "unbound_target", None
    proposal = review.correction
    if proposal is None:
        return "keep", None
    if proposal.answer == candidate.answer:
        return "unchanged_polarity", None
    if not _span(candidate.rationale, proposal.rationale_quote):
        return "unbound_rationale", None
    if len(set(proposal.policy_quotes)) != len(proposal.policy_quotes) or not all(
        _span(packet.policy, quote) for quote in proposal.policy_quotes
    ):
        return "unbound_policy", None
    if not _span(getattr(packet, proposal.case_fact.source), proposal.case_fact.quote):
        return "unbound_case_fact", None
    if len(proposal.condition_quotes) != len(candidate.conditions) or not all(
        _span(getattr(packet, condition.source), condition.quote)
        for condition in proposal.condition_quotes
    ):
        return "unbound_conditions", None
    return "bound", proposal


def collect(
    packet: Packet, candidate: CandidateReply, wire: bytes, replies: Sequence[bytes | None],
) -> dict:
    """Change only the emitted polarity after two complete, bound reviews."""
    original = candidate.model_dump()
    receipt = {
        "request_sha256": digest(wire),
        "reply_sha256": [digest(raw) if raw is not None else None for raw in replies],
    }
    preserved = {"original": original, "selected": original, "receipt": receipt}
    if request(packet, candidate) != wire:
        return preserved | {"status": "unbound_request"}
    if len(replies) != 2:
        return preserved | {"status": "missing_review_pair"}
    outcomes = [_bind(packet, candidate, raw) for raw in replies]
    statuses = [status for status, _ in outcomes]
    result = preserved | {"bindings": statuses}
    first, second = (proposal for _, proposal in outcomes)
    if first is None or second is None or first.answer != second.answer:
        return result | {"status": "preserved"}
    return result | {"status": "corrected_polarity", "selected": original | {"answer": first.answer}}
