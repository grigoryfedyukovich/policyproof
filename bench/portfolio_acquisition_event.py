"""Acquire a pinned report for an inclusive deadline question."""

from __future__ import annotations

import argparse
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_experiment_io as receipts
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench import portfolio_acquisition_policy as policy
from bench import portfolio_acquisition_scope as reviewed_scope
from bench import portfolio_evidence_acquisition as acquisition
from bench.answer_specific_record_answer import DatedSourceText
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "compact-acquisition-dated-event-v2"


@dataclass(frozen=True)
class EventIdentity:
    entity_id: str
    document_type: str
    period_end: date

    def __post_init__(self) -> None:
        if type(self.period_end) is not date or any(
            not isinstance(value, str) or not value.strip() or not value.isprintable()
            for value in (self.entity_id, self.document_type)
        ):
            raise ValueError("an exact entity, document type and reporting period are required")

    def pin(self) -> dict[str, str]:
        return {
            "entity_id": self.entity_id,
            "document_type": self.document_type,
            "period_end": self.period_end.isoformat(),
        }


@dataclass(frozen=True)
class DeadlineTarget:
    scope: policy.ScopeKey
    identity: EventIdentity
    deadline_on: date
    evidence_cutoff: date

    def __post_init__(self) -> None:
        if type(self.deadline_on) is not date or type(self.evidence_cutoff) is not date:
            raise ValueError("the event deadline and evidence cutoff require exact dates")

    def pin(self, review: reviewed_scope.TargetReview) -> dict[str, Any]:
        return {
            "review": asdict(review),
            "scope": asdict(self.scope),
            "identity": self.identity.pin(),
            "predicate": "event_on_or_before",
            "deadline_on": self.deadline_on.isoformat(),
            "evidence_cutoff": self.evidence_cutoff.isoformat(),
        }


def _mentions(text: str, value: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text, re.IGNORECASE) is not None


@dataclass(frozen=True)
class EntityMapping:
    """A caller-authenticated source excerpt for an alias appearing in the original case."""

    source_id: str
    source_date: str
    excerpt_sha256: str
    excerpt: str

    def binds(self, alias: str, entity_id: str, cutoff: date) -> bool:
        return (
            bool(self.source_id.strip())
            and date.fromisoformat(self.source_date) <= cutoff
            and digest(self.excerpt.encode()) == self.excerpt_sha256
            and _mentions(self.excerpt, alias)
            and _mentions(self.excerpt, entity_id)
        )


@dataclass(frozen=True)
class EventAdmission:
    """Trusted review of the target's meaning, with exact anchors in the original case.

    The reviewer establishes applicability, coreference, and the deadline derivation.
    The checker binds those judgments and their evidence to the unchanged target.
    """

    target_sha256: str
    answer_kind: Literal[
        "event_on_or_before", "other_binary", "penalty", "criteria", "route", "explanation", "other"
    ]
    fact_role: Literal["decides_answer", "intermediate", "unresolved"]
    entity_quote: str | None = None
    document_quote: str | None = None
    period_quote: str | None = None
    deadline_rule_quote: str | None = None
    deadline_basis: str | None = None
    entity_mapping: EntityMapping | None = None

    def hold_reason(
        self,
        public: dict[str, Any],
        target: DeadlineTarget,
        review: reviewed_scope.TargetReview,
        target_sha256: str,
    ) -> str | None:
        if self.target_sha256 != target_sha256:
            return "event_admission_target_mismatch"
        # The supported answer is YES iff the event occurred on or before the deadline.
        if self.answer_kind != "event_on_or_before":
            return "event_answer_kind_unsupported"
        if self.fact_role != "decides_answer":
            return "event_fact_not_decisive"
        if review.question_quote != public["question"]:
            return "event_full_question_required"
        entity, document, period = self.entity_quote, self.document_quote, self.period_quote
        if not (
            entity
            and entity.strip()
            and document
            and document.strip()
            and period
            and period.strip()
            and self.deadline_rule_quote
            and self.deadline_rule_quote.strip()
            and self.deadline_basis
            and self.deadline_basis.strip()
        ):
            return "event_admission_anchors_missing"
        if not all(
            quote in public["question"] or quote in public["scenario"]
            for quote in (entity, document, period)
        ):
            return "event_case_anchor_unverified"
        identity = target.identity
        if self.entity_mapping is None:
            entity_bound = _mentions(entity, identity.entity_id)
        else:
            entity_bound = self.entity_mapping.binds(
                entity, identity.entity_id, target.evidence_cutoff
            )
        if not entity_bound:
            return "event_entity_unbound"
        if not _mentions(document, identity.document_type):
            return "event_document_unbound"
        end = identity.period_end
        month = end.strftime("%B")
        if not any(
            _mentions(period, value)
            for value in (
                end.isoformat(),
                f"{end.day} {month} {end.year}",
                f"{month} {end.day}, {end.year}",
            )
        ):
            return "event_period_unbound"
        if self.deadline_rule_quote not in public["policy_text"]:
            return "event_deadline_rule_unverified"
        return None


@dataclass(frozen=True)
class EventRecord:
    scope: policy.ScopeKey
    identity: EventIdentity
    event_on: date
    # An authenticated edition or extract date belongs in source.document_date.
    source: DatedSourceText
    # Coordinates in the full pinned document, within the supplied excerpt.
    event_span: tuple[int, int]

    def __post_init__(self) -> None:
        document = self.source
        if (
            type(self.event_on) is not date
            or type(document.document_date) is not date
            or self.event_on > document.document_date
        ):
            raise ValueError("a recorded event date must be no later than its source date")
        if len(document.spans) != 1 or len(self.event_span) != 2:
            raise ValueError("expected one excerpt and one exact event span")
        text, _ = document._excerpt("Archived event")
        left, right = document.spans[0]
        start, end = self.event_span
        quote = text.partition("\n")[2]
        if (
            type(start) is not int
            or type(end) is not int
            or not left <= start < end <= right
            or quote[start - left : end - left] != self.event_on.isoformat()
        ):
            raise ValueError("event date does not match the pinned ISO date span")


@dataclass(frozen=True)
class EventChoice:
    reason: str
    target_sha256: str
    matches: int = 0
    record_pin: dict[str, Any] | None = None
    addition: acquisition.ReportedFact | None = None
    expected: Literal["yes", "no"] | None = None
    date_span: tuple[int, int] | None = None

    def ledger(self) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL,
            "reason": self.reason,
            "target_sha256": self.target_sha256,
            "matches": self.matches,
            "record": self.record_pin,
            "event_predicate_answer": self.expected,
        }


def choose(
    first: source.SourceReviewCapture,
    compact: dict[str, Any],
    target: DeadlineTarget,
    review: reviewed_scope.TargetReview,
    catalogue: tuple[EventRecord, ...],
    *,
    admission: EventAdmission | None = None,
) -> EventChoice:
    """Select one exact event identity within the independently frozen evidence cutoff."""
    route = dated.route_gap(first)
    public = qa._strict(first.request_bytes)["public"]
    review.verify(public)
    target_sha = digest(canonical(target.pin(review)))
    pin = digest(canonical([target_sha, asdict(admission) if admission is not None else None]))
    if compact.get("answer") not in ("yes", "no", "abstain", "failure"):
        raise ValueError("expected a frozen compact result")
    if len(catalogue) > policy.MAX_CATALOGUE_ROWS:
        raise ValueError("catalogue exceeds the registered retrieval limit")
    if compact["answer"] != "abstain" or route.action != "clarify_fact":
        return EventChoice("no_eligible_event_gap", pin)
    if admission is None:
        return EventChoice("event_admission_required", pin)
    if reason := admission.hold_reason(public, target, review, target_sha):
        return EventChoice(reason, pin)
    records = tuple(
        row
        for row in catalogue
        if row.scope == target.scope
        and row.identity == target.identity
        and row.source.document_date <= target.evidence_cutoff
    )
    if len(records) != 1:
        return EventChoice(
            "record_unavailable" if not records else "record_identity_ambiguous",
            pin,
            len(records),
        )
    (record,) = records
    text, document = record.source._excerpt("Archived event")
    identity = {
        **document,
        "identity": record.identity.pin(),
        "event_on": record.event_on.isoformat(),
        "event_span": record.event_span,
    }
    addition = acquisition.ReportedFact(
        "event-" + digest(canonical([pin, identity]))[:24], text.partition("\n")[2]
    )
    plan = acquisition.prepare(first, addition)
    if plan is None:
        return EventChoice("record_adds_no_case_fact", pin, 1, identity)
    start = plan.span[0] - record.source.spans[0][0]
    return EventChoice(
        "selected_exact_dated_event",
        pin,
        1,
        identity,
        addition,
        "yes" if record.event_on <= target.deadline_on else "no",
        (start + record.event_span[0], start + record.event_span[1]),
    )


def _check_result(
    first: source.SourceReviewCapture,
    compact: dict[str, Any],
    choice: EventChoice,
    followup: source.SourceReviewCapture | None,
    independent: source.SourceReviewCapture | None,
) -> dict[str, Any]:
    result = acquisition.evaluate(
        first, compact, choice.addition, followup, scope_review=independent
    )
    if choice.addition is None:
        return result | {"reason": choice.reason}
    if (
        result.get("followup_answer") in {"yes", "no"}
        and result["followup_answer"] != choice.expected
    ):
        return result | {
            "added_evidence_answer": None,
            "outcome": "no_gain",
            "reason": "event_predicate_disagreed",
        }
    if result["added_evidence_answer"] is not None:
        assert choice.addition is not None and choice.date_span is not None
        plan = acquisition.prepare(first, choice.addition)
        assert plan is not None
        start, end = choice.date_span
        catalog = qa.legacy._citation_map(plan.request)
        shared = result["scope_assessment"]["evidence_ids"]
        if not any(
            catalog[key]["source"] == "scenario"
            and catalog[key]["start"] <= start
            and end <= catalog[key]["end"]
            for key in shared
        ):
            return result | {
                "added_evidence_answer": None,
                "outcome": "no_gain",
                "reason": "event_date_uncited",
            }
    return result


def _bind(
    capture: source.SourceReviewCapture | None,
    request: dict[str, Any] | None,
    path: Path,
) -> None:
    if capture is None:
        if path.exists():
            raise ValueError("the frozen first receipt is required")
        return
    if request is None or capture.request_bytes != canonical(request):
        raise ValueError("event reply does not match its frozen request")
    receipts.verify_capture_receipt(
        capture.trusted_receipt,
        request_bytes=capture.request_bytes,
        reply_bytes=capture.raw_reply,
    )
    seal(path, capture.trusted_receipt)


def run(
    mode: str,
    spec: dict[str, Any],
    first: source.SourceReviewCapture,
    choice: EventChoice,
    out: Path,
    reviews: Path | None,
) -> dict[str, Any] | None:
    plan = acquisition.prepare(first, choice.addition) if choice.addition is not None else None
    registration = {
        "protocol": PROTOCOL,
        "input_sha256": digest(canonical(spec)),
        "fixed_review": first.trusted_receipt,
        "selection": choice.ledger(),
        "followup_request_sha256": digest(canonical(plan.request)) if plan else None,
    }
    if mode == "prepare":
        seal(out / "registration.json", registration)
        if plan is not None:
            seal(out / "followup-request.json", plan.request)
        return None
    if (out / "registration.json").read_bytes() != canonical(registration):
        raise ValueError("the event lookup must match the frozen registration")
    if plan is not None and (out / "followup-request.json").read_bytes() != canonical(plan.request):
        raise ValueError("event follow-up request changed after preparation")
    incoming = read(reviews) if reviews else {}
    if not isinstance(incoming, dict) or not incoming.keys() <= {"followup", "scope_review"}:
        raise ValueError("expected captured follow-up and scope replies only")
    base = reviews.parent if reviews else out
    followup = acquisition._capture(base, incoming["followup"]) if "followup" in incoming else None
    independent = (
        acquisition._capture(base, incoming["scope_review"]) if "scope_review" in incoming else None
    )
    captures = {"followup": followup, "scope_review": independent}
    result_path = out / "result.json"
    if result_path.is_file():
        terminal = read(result_path)
        for key, captured in captures.items():
            got = captured.trusted_receipt if captured is not None else None
            if terminal.get(f"{key}_receipt") != got:
                raise ValueError("a closed event lookup requires the original receipts")
    _bind(followup, plan.request if plan else None, out / "followup-receipt.json")
    request = (
        acquisition.prepare_scope_review(first, choice.addition, followup)
        if choice.addition is not None and followup is not None
        else None
    )
    _bind(independent, request, out / "scope-review-receipt.json")
    result = _check_result(first, spec["compact"], choice, followup, independent)
    pending = result["reason"] in {"followup_unavailable", "full_question_review_required"}
    if pending and mode != "close":
        if request is not None:
            seal(out / "scope-review-request.json", request)
        return result
    # Include the scope receipt even when a prior deterministic guard declines the answer.
    if independent is not None:
        result["scope_review_receipt"] = independent.trusted_receipt
    result |= {
        "selection": choice.ledger(),
        "terminal": "incomplete_reviews" if pending else "evaluated",
    }
    seal(result_path, result)
    return result


def _identity(raw: dict[str, Any]) -> EventIdentity:
    return EventIdentity(**(raw | {"period_end": date.fromisoformat(raw["period_end"])}))


def _record(base: Path, raw: dict[str, Any]) -> EventRecord:
    if set(raw) != {
        "scope",
        "identity",
        "event_on",
        "document",
        "document_id",
        "document_date",
        "document_sha256",
        "span",
        "event_span",
    }:
        raise ValueError("expected only dated-event evidence fields")
    start, end = raw["span"]
    if not 0 < end - start <= acquisition._MAX_FACT_CHARS:
        raise ValueError("dated-event excerpt exceeds the case-report bound")
    document = DatedSourceText(
        raw["document_id"],
        date.fromisoformat(raw["document_date"]),
        (base / raw["document"]).read_bytes(),
        raw["document_sha256"],
        ((start, end),),
    )
    return EventRecord(
        policy.ScopeKey(**raw["scope"]),
        _identity(raw["identity"]),
        date.fromisoformat(raw["event_on"]),
        document,
        tuple(raw["event_span"]),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "evaluate", "close"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    spec = read(args.input)
    if set(spec) - {"admission"} != {
        "catalogue",
        "catalogue_sha256",
        "compact",
        "fixed_review",
        "target",
        "target_review",
    }:
        raise ValueError("expected only the registered dated-event inputs")
    path = args.input.parent / spec["catalogue"]
    raw = path.read_bytes()
    if digest(raw) != spec["catalogue_sha256"]:
        raise ValueError("dated-event catalogue does not match its registration")
    records = qa._strict(raw)
    if set(records) != {"events"} or not isinstance(records["events"], list):
        raise ValueError("expected an events list")
    if len(records["events"]) > policy.MAX_CATALOGUE_ROWS:
        raise ValueError("catalogue exceeds the registered retrieval limit")
    catalogue = tuple(_record(path.parent, row) for row in records["events"])
    target = spec["target"]
    bound = DeadlineTarget(
        **(
            target
            | {
                "scope": policy.ScopeKey(**target["scope"]),
                "identity": _identity(target["identity"]),
                "deadline_on": date.fromisoformat(target["deadline_on"]),
                "evidence_cutoff": date.fromisoformat(target["evidence_cutoff"]),
            }
        )
    )
    review = spec["target_review"]
    assessed = reviewed_scope.TargetReview(
        **(review | {"operation": reviewed_scope.Operation(**review["operation"])})
    )
    admission = None
    if (raw_admission := spec.get("admission")) is not None:
        mapping = raw_admission.get("entity_mapping")
        admission = EventAdmission(
            **(raw_admission | {"entity_mapping": EntityMapping(**mapping) if mapping else None})
        )
    first = acquisition._capture(args.input.parent, spec["fixed_review"])
    choice = choose(first, spec["compact"], bound, assessed, catalogue, admission=admission)
    result = run(args.mode, spec, first, choice, args.out, args.reviews)
    if result is not None:
        print(result["reason"])


if __name__ == "__main__":
    main()
