"""Prepare an opt-in evidence-only answer to an exact public question."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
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


@dataclass(frozen=True)
class DatedSourceText:
    """Caller-qualified extracted text and selected character ranges."""

    document_id: str
    document_date: date
    text: bytes
    text_sha256: str
    spans: tuple[tuple[int, int], ...]

    def _excerpt(self, role: str) -> tuple[str, dict[str, Any]]:
        if (
            not isinstance(self.document_id, str)
            or not self.document_id.strip()
            or not self.document_id.isprintable()
        ):
            raise ValueError("a printable document identifier is required")
        if type(self.document_date) is not date:
            raise ValueError("an exact document date is required")
        if not isinstance(self.text, bytes) or io._digest(self.text) != self.text_sha256:
            raise ValueError("source text does not match its SHA-256 pin")
        text = self.text.decode("utf-8")
        if not self.spans:
            raise ValueError("at least one source span is required")
        excerpts = []
        for start, end in self.spans:
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
                raise ValueError("source span is out of bounds")
            quote = text[start:end]
            if not quote.strip():
                raise ValueError("source span must contain text")
            excerpts.append(quote)
        stamp = self.document_date.isoformat()
        identity = {
            "role": role,
            "document_id": self.document_id,
            "document_date": stamp,
            "text_sha256": self.text_sha256,
            "spans": self.spans,
        }
        return f"{role} ({stamp})\n" + "\n\n".join(excerpts), identity


@dataclass(frozen=True)
class DatedPolicyText:
    """An excerpt from a caller-qualified rule edition and its operative dates."""

    source: DatedSourceText
    effective_from: date
    effective_until: date | None = None


def prepare_dated_policy_case(
    public: dict[str, Any],
    *,
    operative_on: date,
    rules: tuple[DatedPolicyText, ...],
) -> tuple[dict[str, Any], str]:
    """Add exact rules published and operative at the original question's date.

    The caller qualifies authority, scope and the claimed effective dates. The
    end date is exclusive. Pass the returned digest as the source snapshot
    identity so the prediction binds both the text and its operative window.
    """
    case, digest, _ = _dated_policy_view(public, operative_on=operative_on, rules=rules)
    return case, digest


def _dated_policy_view(
    public: dict[str, Any],
    *,
    operative_on: date,
    rules: tuple[DatedPolicyText, ...],
) -> tuple[dict[str, Any], str, tuple[tuple[int, int], ...]]:
    if type(operative_on) is not date or not rules:
        raise ValueError("an exact operative date and at least one rule are required")
    case = source.PublicCase.model_validate(public).model_dump()
    documents: set[str] = set()
    identities = []
    parts = [case["policy_text"], f"Policy applicable on {operative_on.isoformat()}"]
    offset = sum(map(len, parts)) + 2 * len(parts)
    body_spans: list[tuple[int, int]] = []
    for rule in rules:
        excerpt, identity = rule.source._excerpt(f"Policy source {rule.source.document_id}")
        if rule.source.document_id in documents:
            raise ValueError("policy rules need distinct document identities")
        documents.add(rule.source.document_id)
        start, end = rule.effective_from, rule.effective_until
        if type(start) is not date or (end is not None and (type(end) is not date or end <= start)):
            raise ValueError("invalid effective period")
        if rule.source.document_date > operative_on:
            raise ValueError("policy source was published after the operative date")
        if operative_on < start or (end is not None and operative_on >= end):
            raise ValueError("policy source is outside its effective period")
        identities.append(
            {
                **identity,
                "effective_from": start.isoformat(),
                "effective_until": end.isoformat() if end is not None else None,
            }
        )
        parts.append(excerpt)
        body_spans.append((offset + excerpt.index("\n") + 1, offset + len(excerpt)))
        offset += len(excerpt) + 2
    case["policy_text"] = "\n\n".join(parts)
    digest = io._digest(
        io._canonical(
            {
                "operative_on": operative_on.isoformat(),
                "case": case,
                "sources": identities,
            }
        )
    )
    return case, digest, tuple(body_spans)


def prepare_paired_record_case(
    public: dict[str, Any],
    *,
    original_request: DatedSourceText,
    official_reply: DatedSourceText,
    applicant_supplements: tuple[DatedSourceText, ...] = (),
) -> tuple[dict[str, Any], str]:
    """Keep the original, supplemental, and official excerpts in their roles.

    The caller qualifies which documents and excerpts answer the case. This
    checks exact text projections and keeps the literal question and base
    context. Supplements must be in chronological order between the request and
    the reply. Their dates describe the documents. Claims about earlier events
    or a revised proposal belong in the excerpts. Pass the returned pin as the
    prediction's source snapshot identity.
    """
    if original_request.document_id == official_reply.document_id:
        raise ValueError("original request and official reply need distinct document identities")
    original, original_identity = original_request._excerpt("Original request")
    reply, reply_identity = official_reply._excerpt("Official reply")
    if official_reply.document_date < original_request.document_date:
        raise ValueError("official reply date precedes the original request")
    documents = {original_request.document_id, official_reply.document_id}
    previous_date = original_request.document_date
    excerpts: list[str] = []
    identities = [original_identity]
    for supplement in applicant_supplements:
        excerpt, identity = supplement._excerpt("Applicant supplement")
        if supplement.document_id in documents:
            raise ValueError("request, supplements, and reply need distinct document identities")
        if (
            not original_request.document_date
            <= supplement.document_date
            <= official_reply.document_date
        ):
            raise ValueError(
                "applicant supplement date must be between the original request and reply"
            )
        if supplement.document_date < previous_date:
            raise ValueError("applicant supplements must be in chronological order")
        documents.add(supplement.document_id)
        previous_date = supplement.document_date
        excerpts.append(excerpt)
        identities.append(identity)
    case = source.PublicCase.model_validate(public).model_dump()
    case["scenario"] = f"{original}\n\nSeparate case context\n{case['scenario']}"
    case["policy_text"] = "\n\n".join((case["policy_text"], *excerpts, reply))
    return case, io._digest(io._canonical([*identities, reply_identity]))


def prepare_predecision_record_case(
    public: dict[str, Any],
    *,
    original_request: DatedSourceText,
    case_records: tuple[DatedSourceText, ...] = (),
) -> tuple[dict[str, Any], str]:
    """Attach contemporaneous factual records without supplying a later decision.

    The caller qualifies the records and their applicability to the case. This
    verifies their dates and excerpts and keeps them in the factual context.
    Pass the returned pin as the prediction's source snapshot identity.
    """
    original, original_identity = original_request._excerpt("Original request")
    documents = {original_request.document_id}
    identities = [original_identity]
    parts = [original]
    case = source.PublicCase.model_validate(public).model_dump()
    if case["scenario"]:
        parts.append(f"Separate case context\n{case['scenario']}")
    for record in case_records:
        excerpt, identity = record._excerpt("First-party factual record")
        if record.document_id in documents:
            raise ValueError(
                "original request and factual records need distinct document identities"
            )
        if record.document_date > original_request.document_date:
            raise ValueError("factual record date is after the original request")
        documents.add(record.document_id)
        identities.append(identity)
        parts.append(excerpt)
    case["scenario"] = "\n\n".join(parts)
    return case, io._digest(io._canonical(identities))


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
