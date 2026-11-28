"""Freeze and evaluate one reviewed evidence addition to a compact answer."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_experiment_io as review_io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench.answer_specific_record_answer import DatedPolicyText, DatedSourceText
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "compact-evidence-acquisition-v1"
_FACT_HEADING = "\n\nAdditional reported case fact\n"
_MAX_FACT_CHARS = 1200


@dataclass(frozen=True)
class AddedRule:
    operative_on: date
    rule: DatedPolicyText


@dataclass(frozen=True)
class ReportedFact:
    """One caller-supplied report with its record identity."""

    record_id: str
    text: str


@dataclass(frozen=True)
class Acquisition:
    kind: Literal["source", "fact"]
    request: dict[str, Any]
    identity: dict[str, Any]
    span: tuple[int, int]


def prepare(
    first: source.SourceReviewCapture, addition: AddedRule | ReportedFact
) -> Acquisition | None:
    """Use the reviewed gap to select one kind of new evidence for the same question."""
    route = dated.route_gap(first)
    if isinstance(addition, AddedRule):
        if route.action != "lookup_rule":
            return None
        rule_plan = dated.prepare_recovery(
            first, operative_on=addition.operative_on, rule=addition.rule
        )
        if rule_plan is None:
            return None
        return Acquisition(
            "source",
            rule_plan.request,
            {"source_snapshot_sha256": rule_plan.source_snapshot_sha256},
            rule_plan.excerpt_span,
        )

    if route.action != "clarify_fact":
        return None
    if (
        not addition.record_id.strip()
        or not addition.record_id.isprintable()
        or not addition.text.strip()
        or len(addition.text) > _MAX_FACT_CHARS
    ):
        raise ValueError("one identified, nonempty case report is required")
    public = qa._strict(first.request_bytes)["public"]
    original = public["scenario"]
    if qa._normalize(addition.text) in qa._normalize(original):
        return None
    identity = {"record_id": addition.record_id, "report_sha256": digest(addition.text.encode())}
    start = len(original) + len(_FACT_HEADING)
    # Bind the report identity even when an identical observation has two issuers.
    alias = "c-" + digest(canonical([PROTOCOL, first.trusted_receipt, identity]))[:24]
    request = source.prepare_source_review(
        {**public, "id": alias, "scenario": original + _FACT_HEADING + addition.text}
    )
    return Acquisition("fact", request, identity, (start, start + len(addition.text)))


def _fact_decision(plan: Acquisition, scope: source.ScopeAssessment) -> str:
    catalog = qa.legacy._citation_map(plan.request)
    start, end = plan.span
    grounds = [catalog[key] for key in scope.evidence_ids]
    if not any(
        item["source"] == "scenario" and start <= item["start"] < item["end"] <= end
        for item in grounds
    ):
        return "new_fact_citation_missing"
    if not any(item["source"] == "policy_text" for item in grounds):
        return "operative_policy_citation_missing"
    return "recovered_with_reported_fact"


def prepare_scope_review(
    first: source.SourceReviewCapture,
    addition: AddedRule | ReportedFact,
    followup: source.SourceReviewCapture,
) -> dict[str, Any] | None:
    """Prepare a blind full-question check with the same evidence as the follow-up."""
    if isinstance(addition, AddedRule):
        return dated.prepare_scope_review(
            first,
            followup,
            operative_on=addition.operative_on,
            rule=addition.rule,
            require_scope=True,
        )
    plan = prepare(first, addition)
    if plan is None or dated._blind_review(followup, plan.request).answer == "abstain":
        return None
    return dated._scope_request(first, followup)


def _fact_scope(
    first: source.SourceReviewCapture,
    followup: source.SourceReviewCapture,
    reply: source.SourceReviewReply,
    independent: source.SourceReviewCapture,
) -> source.ScopeAssessment | None:
    checked = dated._blind_review(independent, dated._scope_request(first, followup))
    shared = set(checked.evidence_ids).intersection(reply.evidence_ids)
    if checked.answer != reply.answer or not shared:
        return None
    return source.ScopeAssessment(
        request_sha256=followup.trusted_receipt["request_sha256"],
        raw_sha256=followup.trusted_receipt["raw_sha256"],
        scope="full_question",
        reason=checked.reason,
        evidence_ids=tuple(sorted(shared)),
    )


def evaluate(
    first: source.SourceReviewCapture,
    compact: Mapping[str, Any],
    addition: AddedRule | ReportedFact | None,
    followup: source.SourceReviewCapture | None = None,
    scope: source.ScopeAssessment | None = None,
    *,
    scope_review: source.SourceReviewCapture | None = None,
    denial_review: source.SourceReviewCapture | None = None,
) -> dict[str, Any]:
    """Measure an evidence delta while retaining the complete original compact response.

    Scope is a separate attestation of the follow-up's full question. It covers
    applicability, consistency of a report with prior facts, and actual entailment.
    The collector checks its byte and citation bindings.
    """
    if compact.get("answer") not in ("yes", "no", "abstain", "failure"):
        raise ValueError("expected a frozen compact result")
    if scope is not None and scope_review is not None:
        raise ValueError("provide one scope assessment or its independent capture")
    plan = prepare(first, addition) if addition is not None else None
    route = dated.route_gap(first)
    result = {
        "protocol": PROTOCOL,
        "compact": dict(compact),
        "fixed_review_receipt": first.trusted_receipt,
        "fixed_evidence_answer": route.answer,
        "fixed_evidence_basis": route.basis,
        "fixed_evidence_rationale": route.dependency,
        "fixed_evidence_disagreement": compact["answer"] not in (route.answer, "failure"),
        "acquisition": plan.kind if plan else None,
        "added_evidence_answer": None,
        "outcome": "no_gain",
        "reason": "no_eligible_addition",
    }
    if plan is None:
        if any(value is not None for value in (followup, scope, scope_review, denial_review)):
            raise ValueError("reviews supplied without an eligible acquisition")
        if result["fixed_evidence_disagreement"]:
            result["outcome"] = "fixed_evidence_disagreement"
        return result
    result["evidence_identity"] = plan.identity
    if followup is None:
        if any(value is not None for value in (scope, scope_review, denial_review)):
            raise ValueError("scope and denial reviews require a first follow-up")
        return {**result, "reason": "followup_unavailable"}
    if denial_review is not None and not isinstance(addition, AddedRule):
        raise ValueError("a rule denial review requires a source addition")
    reply = dated._blind_review(followup, plan.request, scope)
    result.update(
        followup_answer=reply.answer,
        followup_rationale=reply.reason,
        followup_receipt=followup.trusted_receipt,
    )
    if reply.answer == "abstain":
        return {**result, "reason": "followup_abstained"}
    if scope is None and scope_review is None:
        return {**result, "reason": "full_question_review_required"}
    if scope is not None:
        result["scope_assessment"] = scope.model_dump(mode="json")
        if scope.scope != "full_question":
            return {**result, "reason": "full_question_scope_unconfirmed"}
    if isinstance(addition, AddedRule):
        checked = dated.resolve_recovery(
            first,
            followup,
            operative_on=addition.operative_on,
            rule=addition.rule,
            scope=scope,
            scope_review=scope_review,
            denial_review=denial_review,
            require_scope=True,
        )
        proposed, reason = checked["answer"], checked["reason"]
        for key in ("scope_review_receipt", "scope_assessment", "denial_review_receipt"):
            if key in checked:
                result[key] = checked[key]
    else:
        if scope_review is not None:
            scope = _fact_scope(first, followup, reply, scope_review)
            result["scope_review_receipt"] = scope_review.trusted_receipt
            if scope is None:
                return {**result, "reason": "scope_review_disagreed"}
            result["scope_assessment"] = scope.model_dump(mode="json")
        assert scope is not None
        reason = _fact_decision(plan, scope)
        proposed = reply.answer if reason == "recovered_with_reported_fact" else route.answer
    if proposed not in {"yes", "no"}:
        return {**result, "reason": reason}

    outcome = {
        "abstain": "binary_after_added_evidence",
        "failure": "binary_after_unavailable_compact",
        proposed: "existing_binary_confirmed",
    }.get(compact["answer"], "conflicting_compact_binary")
    return {**result, "reason": reason, "added_evidence_answer": proposed, "outcome": outcome}


def _capture(base: Path, spec: Mapping[str, str]) -> source.SourceReviewCapture:
    return source.SourceReviewCapture(
        (base / spec["request"]).read_bytes(),
        (base / spec["reply"]).read_bytes(),
        read(base / spec["receipt"]),
    )


def _addition(base: Path, spec: Mapping[str, Any]) -> AddedRule | ReportedFact:
    if spec["kind"] == "fact":
        return ReportedFact(spec["record_id"], spec["text"])
    if spec["kind"] != "source":
        raise ValueError("unknown acquisition kind")
    start, end = spec["span"]
    published = date.fromisoformat(spec["document_date"])
    return AddedRule(
        date.fromisoformat(spec["operative_on"]),
        DatedPolicyText(
            DatedSourceText(
                spec["document_id"],
                published,
                (base / spec["document"]).read_bytes(),
                spec["document_sha256"],
                ((start, end),),
            ),
            date.fromisoformat(spec["effective_from"]),
            date.fromisoformat(spec["effective_until"]) if spec.get("effective_until") else None,
        ),
    )


def run(
    mode: str,
    spec: Mapping[str, Any],
    first: source.SourceReviewCapture,
    addition: AddedRule | ReportedFact | None,
    out: Path,
    reviews: Path | None,
    *,
    selection: Mapping[str, Any] | None = None,
) -> None:
    """Seal staged requests and first replies for the CLI and the search candidate."""
    plan = prepare(first, addition) if addition is not None else None
    registration = {
        "protocol": PROTOCOL,
        "input_sha256": digest(canonical(spec)),
        "fixed_review": first.trusted_receipt,
        "evidence_identity": plan.identity if plan else None,
        "followup_request_sha256": digest(canonical(plan.request)) if plan else None,
    }
    if selection is not None:
        registration["selection"] = dict(selection)
    if mode == "prepare":
        seal(out / "registration.json", registration)
        if plan:
            seal(out / "followup-request.json", plan.request)
        return
    if read(out / "registration.json") != registration:
        raise ValueError("the acquisition must match the frozen registration")
    if plan and (out / "followup-request.json").read_bytes() != canonical(plan.request):
        raise ValueError("the follow-up request changed after preparation")
    review = read(reviews) if reviews else {}
    origin = reviews.parent if reviews else Path(".")
    followup = _capture(origin, review["followup"]) if "followup" in review else None
    scope_review = _capture(origin, review["scope_review"]) if "scope_review" in review else None
    scope = source.ScopeAssessment.model_validate(review["scope"]) if "scope" in review else None
    denial_review = _capture(origin, review["denial_review"]) if "denial_review" in review else None
    if selection is not None and scope is not None:
        raise ValueError("the acquisition candidate requires the captured scope response")
    result_path = out / "result.json"
    if result_path.is_file():
        closed = read(result_path)
        for capture, key in (
            (followup, "followup_receipt"),
            (scope_review, "scope_review_receipt"),
            (denial_review, "denial_review_receipt"),
        ):
            if capture is not None and closed.get(key) != capture.trusted_receipt:
                raise ValueError("a closed acquisition cannot accept new review receipts")
    receipt_path = out / "followup-receipt.json"
    if followup is not None and plan is not None:
        if followup.request_bytes != canonical(plan.request):
            raise ValueError("the first follow-up belongs to a different acquisition")
        review_io.verify_capture_receipt(
            followup.trusted_receipt,
            request_bytes=followup.request_bytes,
            reply_bytes=followup.raw_reply,
        )
        seal(receipt_path, followup.trusted_receipt)
    elif receipt_path.exists():
        raise ValueError("the frozen follow-up is required to evaluate this acquisition")
    scope_path = out / "scope-review-receipt.json"
    if scope_path.exists() and (
        scope_review is None or read(scope_path) != scope_review.trusted_receipt
    ):
        raise ValueError("the frozen independent scope review is required")
    result = evaluate(
        first,
        spec["compact"],
        addition,
        followup,
        scope,
        scope_review=scope_review,
        denial_review=denial_review,
    )
    if "scope_review_receipt" in result:
        seal(scope_path, result["scope_review_receipt"])
    if followup is not None and addition is not None:
        if result["reason"] == "full_question_review_required":
            scope_request = prepare_scope_review(first, addition, followup)
            if scope_request is not None:
                seal(out / "scope-review-request.json", scope_request)
        if result["reason"] == "denial_review_required" and isinstance(addition, AddedRule):
            denial_request = dated.prepare_denial_review(
                first,
                followup,
                operative_on=addition.operative_on,
                rule=addition.rule,
                scope=scope,
                scope_review=scope_review,
                require_scope=True,
            )
            assert denial_request is not None
            seal(out / "denial-review-request.json", denial_request)
    pending = result["reason"] in {
        "followup_unavailable",
        "full_question_review_required",
        "denial_review_required",
    }
    if pending and mode != "close":
        print(result["reason"])
        return
    if selection is not None:
        result["selection"] = dict(selection)
        result["terminal"] = "incomplete_reviews" if pending else "evaluated"
        result["arm_answers"] = {
            "compact": spec["compact"]["answer"],
            "routing_read": result["fixed_evidence_answer"],
            "direct_augmented": result.get("followup_answer"),
            "verified_augmented": result["added_evidence_answer"] or spec["compact"]["answer"],
        }
    seal(result_path, result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "evaluate"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    spec = read(args.input)
    first = _capture(args.input.parent, spec["fixed_review"])
    addition = _addition(args.input.parent, spec["addition"])
    run(args.mode, spec, first, addition, args.out, args.reviews)


if __name__ == "__main__":
    main()
