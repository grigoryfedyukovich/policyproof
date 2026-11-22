"""Prepare an opt-in evidence-only answer to an exact public question."""

from __future__ import annotations

from typing import Any, Final, Literal, cast

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

PREFIX = b"""Answer the complete question about the actual policy or event. Use only the
supplied question, reported scenario and first-party reply. Keep the original
actor, action, date, conditions and quantifier in yes_means. A public question
can report an allegation or tentative premise without establishing its truth.

For both YES and NO, identify an affirmative statement of evidence for the
exact proposition or its contrary. A reply that omits an assertion, discusses
a similar action, or says information is unavailable leaves the proposition
unresolved. Do not answer a different question about what the reply mentions.
Authorization to consider, apply for or fund an activity is not a decision
that an activity was approved or a plan existed. Membership, participation and
liaison can be different. A demonstrated instance establishes an existential
claim only if the reported instance matches every material qualifier.

Use the question's explicit date or temporal frame, deriving the original
question date from the scenario for elapsed or contemporaneous facts. A later
reply may establish an earlier fact if it reports the relevant date, confirms
an earlier event, or expressly denies that it ever occurred. A later statement
about a status or plan may leave its earlier status unknown. For an applicable
rule, cite the clause or the official explanation that applies at the relevant
time. Distinguish indefinite age of a fact from an older permanent rule, and
preserve stated conditional possibilities. If two plausible scopes or factual
completions change the answer, abstain and name what would settle it.

Return only the schema-root JSON response. Do not use tools.
"""


PROTOCOL: Final = "policy-qa-record-answer-v1"
DATE_BOUND_PROTOCOL: Final = "policy-qa-record-answer-v2-cutoff"
RecordAnswerProtocol = Literal["policy-qa-record-answer-v1", "policy-qa-record-answer-v2-cutoff"]

DATE_BOUND_GUIDANCE = b"""
Before answering a dated question, distinguish the date of the reply, the period
covered by a source table and the date of the event named in the question.
A reported occurrence after the cutoff leaves earlier occurrences possible unless
the evidence makes this the first or only qualifying occurrence, or expressly
covers the earlier period. A later report with an undated positive row proves the
event by reporting time. Use that row for an earlier cutoff only if the row or a
statement that governs its reporting period establishes the earlier timing.
Do not treat a denial about a later current status as a denial about any prior
status. An explicit denial throughout a period that covers the cutoff can settle
the historical question. Preserve affirmative answers grounded by exact dates, and
preserve conditional or eligibility answers where uncertainty cannot affect them.
"""


def prepare_record_answer(
    public: dict[str, Any], *, protocol: RecordAnswerProtocol = PROTOCOL
) -> tuple[bytes, bytes]:
    """Return the source-review request and exact evidence-only launch input."""
    request = io._canonical(source.prepare_source_review(public))
    if protocol == PROTOCOL:
        return request, PREFIX + request
    if protocol == DATE_BOUND_PROTOCOL:
        return request, PREFIX + DATE_BOUND_GUIDANCE + b"\n" + request
    raise ValueError("unsupported record-answer protocol")


def validate_record_answer(
    request_bytes: bytes,
    stdin: bytes,
    reply_bytes: bytes,
    *,
    trusted_receipt: dict[str, Any],
    protocol: RecordAnswerProtocol = PROTOCOL,
) -> source.SourceReviewReply:
    """Validate an observed first capture; factual support is a model judgment."""
    request = qa._strict(request_bytes)
    original = source.PublicCase.model_validate(request["public"])
    if (request_bytes, stdin) != prepare_record_answer(original.model_dump(), protocol=protocol):
        raise ValueError("record answer requires its exact evidence-only request and launch input")
    source._check_review(
        source.SourceReviewCapture(request_bytes, reply_bytes, trusted_receipt), original, {}
    )
    return cast(
        source.SourceReviewReply, source.SourceReviewReply.model_validate(qa._strict(reply_bytes))
    )
