"""Replayable, bounded semantic corrections after a blocking source review.

This is a separate lineage stage, never a replacement author response or a
changed V3.4 materialization. It grants no dispatch or answer-release authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring

PROTOCOL: Literal["source-review-correction-v2"] = "source-review-correction-v2"


@dataclass(frozen=True)
class ParentEvidence:
    source: native.Discovery
    authoring_request: authoring.AuthoringRequest
    raw_author_response: bytes
    inventory_freeze: authoring.InventoryFreeze
    review_request: native.ReviewRequest
    raw_review_response: bytes


class MonthSupport(native.Record):
    """Explicit cited calendar hypothesis, reviewed with the resulting source IR."""

    month_predicate_id: str = Field(pattern=native.ID)
    in_period_predicate_id: str = Field(pattern=native.ID)
    membership_predicate_id: str = Field(pattern=native.ID)
    covered_months: tuple[StrictInt, ...] = Field(min_length=1)
    uncovered_months: tuple[StrictInt, ...] = Field(min_length=1)
    unresolved_months: tuple[StrictInt, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    basis: str = Field(min_length=1)

    @model_validator(mode="after")
    def physical_calendar_partition(self) -> MonthSupport:
        if (
            len(
                {self.month_predicate_id, self.in_period_predicate_id, self.membership_predicate_id}
            )
            != 3
        ):
            raise ValueError(
                "calendar observation, known period, and unresolved membership must be distinct"
            )
        values = (*self.covered_months, *self.uncovered_months, *self.unresolved_months)
        if (
            any(type(v) is not int for v in values)
            or len(values) != 12
            or set(values) != set(range(1, 13))
        ):
            raise ValueError("calendar month groups must partition integers 1 through 12")
        return self


class GapRepair(native.Record):
    finding_id: str = Field(pattern=native.ID)
    gap_id: str = Field(pattern=native.ID)
    gap_kind: Literal[
        "missing_rule", "ambiguous_rule", "conflicting_rules", "unsupported_interpretation"
    ]
    unresolved_predicate_ids: tuple[str, ...] = ()
    month_support: MonthSupport | None = None

    @model_validator(mode="after")
    def unique_predicates(self) -> GapRepair:
        native.unique(list(self.unresolved_predicate_ids), "unresolved predicate")
        return self


class Correction(native.Record):
    protocol: Literal["source-review-correction-v2"] = PROTOCOL
    phase: Literal["unreviewed_source_correction"] = "unreviewed_source_correction"
    source_request_sha256: str = Field(pattern=native.HASH)
    parent_authoring_request_sha256: str = Field(pattern=native.HASH)
    parent_raw_author_sha256: str = Field(pattern=native.HASH)
    parent_freeze_sha256: str = Field(pattern=native.HASH)
    parent_review_request_sha256: str = Field(pattern=native.HASH)
    parent_raw_review_sha256: str = Field(pattern=native.HASH)
    parent_review_sha256: str = Field(pattern=native.HASH)
    repairs: tuple[GapRepair, ...] = Field(min_length=1)
    parent_findings: tuple[native.Finding, ...] = Field(min_length=1)
    child_inventory: native.Inventory
    child_inventory_sha256: str = Field(pattern=native.HASH)
    unchanged_requirement_ids: tuple[str, ...]
    unchanged_acquisition_relation_ids: tuple[str, ...]
    reclassified_predicate_ids: tuple[str, ...]
    changed_fact_request_ids: tuple[str, ...]
    appended_gap_ids: tuple[str, ...]
    appended_predicate_ids: tuple[str, ...]
    appended_requirement_ids: tuple[str, ...]
    appended_fact_request_ids: tuple[str, ...]
    candidate_dispatch_authorized: Literal[False] = False
    release_authority: Literal[False] = False
    correction_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def bindings(self) -> Correction:
        if self.child_inventory.source_request_sha256 != self.source_request_sha256:
            raise ValueError("corrected inventory belongs to another source")
        if self.child_inventory_sha256 != native.digest(self.child_inventory):
            raise ValueError("corrected inventory hash changed")
        native.check_hash(self, "correction_sha256")
        return self


def verify_parent(evidence: ParentEvidence) -> native.Review:
    expected = authoring.make_review_request(
        evidence.source,
        evidence.inventory_freeze,
        authoring_request=evidence.authoring_request,
        raw_response=evidence.raw_author_response,
    )
    if expected != evidence.review_request:
        raise native.Error("correction_binding", "parent review request is not exact replay")
    review = native.Review.model_validate(
        native.v2._strict_object(evidence.raw_review_response, "parent source review")
    )
    try:
        native.prepare_vocabulary(
            evidence.source.target,
            evidence.source,
            evidence.inventory_freeze.native_inventory,
            evidence.review_request,
            review,
        )
    except native.Error as error:
        if error.code != "review_findings":
            raise
    else:
        raise native.Error("correction_finding", "parent review has no blocking finding")
    if not review.findings:
        raise native.Error("correction_finding", "a cited finding is required for correction")
    return review


def apply_corrections(evidence: ParentEvidence, repairs: tuple[GapRepair, ...]) -> Correction:
    """Only append cited gaps and move named observations to unresolved policy state."""
    review = verify_parent(evidence)
    repairs = tuple(GapRepair.model_validate(r.model_dump(mode="json")) for r in repairs)
    if not repairs:
        raise native.Error("correction_plan", "at least one bounded repair is required")
    native.unique([r.finding_id for r in repairs], "corrected finding")
    native.unique([r.gap_id for r in repairs], "new policy gap")
    findings = {f.finding_id: f for f in review.findings}
    parent = evidence.inventory_freeze.native_inventory
    raw = parent.model_dump(mode="json")
    predicates = {p.predicate_id: p for p in parent.predicates}
    requirements = {r.requirement_id: r for r in parent.requirements}
    gap_ids = {g.gap_id for g in parent.gaps}
    promoted: set[str] = set()
    planned_policy_predicates = {pid for r in repairs for pid in r.unresolved_predicate_ids}
    request_permissions: dict[str, set[str]] = {}
    gaps: list[native.PolicyGap] = []
    added_predicates: list[str] = []
    added_requirements: list[str] = []
    added_requests: list[str] = []
    for repair in repairs:
        finding = findings.get(repair.finding_id)
        if finding is None or finding.kind != "misclassified_policy_gap":
            raise native.Error(
                "correction_finding", "gap repair needs a matching policy-gap finding"
            )
        if repair.gap_id in gap_ids:
            raise native.Error("correction_plan", "existing policy gaps cannot be overwritten")
        if not finding.requirement_ids:
            raise native.Error(
                "correction_scope", "a cited affected requirement must anchor the gap"
            )
        if not set(repair.unresolved_predicate_ids) <= set(finding.predicate_ids):
            raise native.Error("correction_role", "reclassification exceeds the cited finding")
        for pid in repair.unresolved_predicate_ids:
            if predicates[pid].semantic_kind != "observation":
                raise native.Error(
                    "correction_role",
                    "only primitive observation ownership can move to policy state",
                )
            promoted.add(pid)
            request_permissions.setdefault(pid, set()).update(finding.fact_request_ids)
        related = set(finding.acquisition_relation_ids)
        related.update(
            r.relation_id
            for r in parent.acquisition_relations
            if set(r.requirement_ids) & set(finding.requirement_ids)
        )
        primary = requirements[sorted(finding.requirement_ids)[0]].scope
        gaps.append(
            native.PolicyGap(
                gap_id=repair.gap_id,
                owner="policy_semantics",
                scope=primary,
                kind=repair.gap_kind,
                unresolved_rule=finding.reason,
                reason=finding.reason,
                predicate_ids=finding.predicate_ids,
                requirement_ids=finding.requirement_ids,
                acquisition_relation_ids=tuple(sorted(related)),
                source_quote_ids=finding.source_quote_ids,
            )
        )
        support = repair.month_support
        if support is not None:
            if (
                support.membership_predicate_id not in repair.unresolved_predicate_ids
                or support.in_period_predicate_id not in finding.predicate_ids
                or support.in_period_predicate_id in planned_policy_predicates
                or predicates[support.in_period_predicate_id].semantic_kind != "observation"
                or predicates[support.in_period_predicate_id].sort != "Bool"
            ):
                raise native.Error(
                    "correction_calendar",
                    "calendar support exceeds the finding's observed/policy boundary",
                )
            if not set(support.source_quote_ids) <= set(finding.source_quote_ids):
                raise native.Error(
                    "correction_calendar", "calendar support requires owned finding citations"
                )
            pid = support.month_predicate_id
            if (
                pid in predicates
                or pid in added_predicates
                or pid in {p.symbol_id for p in parent.predicates}
            ):
                raise native.Error(
                    "correction_calendar",
                    "calendar observation must be a new independent predicate",
                )
            raw["predicates"].append(
                dict(
                    predicate_id=pid,
                    symbol_id=pid,
                    sort="Int",
                    role="fact",
                    semantic_kind="observation",
                    value_domain="nonnegative_integer",
                    description="Calendar month of the visit, integer 1 through 12.",
                    source_quote_ids=list(support.source_quote_ids),
                )
            )
            added_predicates.append(pid)
            from app.dsl.ast import Expr, ExprOp

            month = Expr.ref(pid)

            def is_month(month_expression: Expr, values: tuple[int, ...]) -> Expr:
                return Expr(
                    op=ExprOp.OR,
                    args=tuple(
                        Expr(op=ExprOp.EQ, left=month_expression, right=Expr.integer(v))
                        for v in values
                    ),
                )

            membership = Expr.ref(predicates[support.membership_predicate_id].symbol_id)
            period = Expr.ref(predicates[support.in_period_predicate_id].symbol_id)
            assertions = [
                (
                    "domain",
                    Expr(
                        op=ExprOp.IMPLIES,
                        antecedent=Expr.boolean(True),
                        consequent=Expr(
                            op=ExprOp.AND,
                            args=(
                                Expr(op=ExprOp.GE, left=month, right=Expr.integer(1)),
                                Expr(op=ExprOp.LE, left=month, right=Expr.integer(12)),
                            ),
                        ),
                    ),
                ),
                (
                    "uncovered",
                    Expr(
                        op=ExprOp.IMPLIES,
                        antecedent=is_month(month, support.uncovered_months),
                        consequent=Expr(
                            op=ExprOp.AND, args=(membership, Expr(op=ExprOp.NOT, arg=period))
                        ),
                    ),
                ),
                (
                    "covered",
                    Expr(
                        op=ExprOp.IMPLIES,
                        antecedent=is_month(month, support.covered_months),
                        consequent=Expr(
                            op=ExprOp.AND, args=(period, Expr(op=ExprOp.NOT, arg=membership))
                        ),
                    ),
                ),
            ]
            new_ids = []
            for suffix, assertion in assertions:
                rid = repair.gap_id + "_month_" + suffix
                if rid in requirements or rid in added_requirements:
                    raise native.Error(
                        "correction_calendar", "calendar requirement identity collides"
                    )
                symbols = {p.symbol_id: p.predicate_id for p in parent.predicates}
                symbols[pid] = pid
                raw["requirements"].append(
                    dict(
                        requirement_id=rid,
                        kind="definition",
                        scope=primary.model_dump(mode="json"),
                        assertion=assertion.model_dump(mode="json"),
                        predicate_ids=sorted(symbols[s] for s in native.v2.refs(assertion)),
                        source_quote_ids=list(support.source_quote_ids),
                        interpretation=support.basis,
                    )
                )
                added_requirements.append(rid)
                new_ids.append(rid)
            request_id = repair.gap_id + "_visit_month"
            if (
                request_id in {f.request_id for f in parent.fact_requests}
                or request_id in added_requests
            ):
                raise native.Error("correction_calendar", "calendar fact-request identity collides")
            raw["fact_requests"].append(
                dict(
                    request_id=request_id,
                    owner="scenario_fact",
                    scope=primary.model_dump(mode="json"),
                    predicate_ids=[pid],
                    requirement_ids=new_ids,
                    source_quote_ids=list(support.source_quote_ids),
                    reason="Ask for the physical calendar month; boundary-month policy membership remains unresolved.",
                )
            )
            added_requests.append(request_id)
    for predicate in raw["predicates"]:
        if predicate["predicate_id"] in promoted:
            predicate.update(role="derived", semantic_kind="derived")
    changed_requests = []
    for request in raw["fact_requests"]:
        removed = set(request["predicate_ids"]) & promoted
        if not removed:
            continue
        if any(request["request_id"] not in request_permissions[pid] for pid in removed):
            raise native.Error("correction_scope", "fact-request edit exceeds the cited finding")
        request["predicate_ids"] = [pid for pid in request["predicate_ids"] if pid not in promoted]
        if not request["predicate_ids"]:
            raise native.Error(
                "correction_scope", "empty fact-request removal needs a separate explicit operation"
            )
        changed_requests.append(request["request_id"])
    raw["gaps"].extend(g.model_dump(mode="json") for g in gaps)
    child = native.Inventory.model_validate(raw)
    native.validate_parent(evidence.source, child)
    # These are full-record comparisons, including every expression and citation.
    for field in ("requirements", "acquisition_relations", "alternatives", "programs"):
        old_records = getattr(parent, field)
        new_records = getattr(child, field)
        if field == "requirements":
            new_records = new_records[: len(old_records)]
        if native.canonical_bytes(old_records) != native.canonical_bytes(new_records):
            raise native.Error("correction_delta", "an unaffected source commitment changed")
    return native.sealed(
        Correction,
        dict(
            protocol=PROTOCOL,
            phase="unreviewed_source_correction",
            source_request_sha256=evidence.source.request_sha256,
            parent_authoring_request_sha256=evidence.authoring_request.request_sha256,
            parent_raw_author_sha256=native.v2.bytes_digest(evidence.raw_author_response),
            parent_freeze_sha256=evidence.inventory_freeze.freeze_sha256,
            parent_review_request_sha256=evidence.review_request.request_sha256,
            parent_raw_review_sha256=native.v2.bytes_digest(evidence.raw_review_response),
            parent_review_sha256=native.digest(review),
            repairs=[r.model_dump(mode="json") for r in repairs],
            parent_findings=[f.model_dump(mode="json") for f in review.findings],
            child_inventory=child.model_dump(mode="json"),
            child_inventory_sha256=native.digest(child),
            unchanged_requirement_ids=[r.requirement_id for r in parent.requirements],
            unchanged_acquisition_relation_ids=[
                r.relation_id for r in parent.acquisition_relations
            ],
            reclassified_predicate_ids=sorted(promoted),
            changed_fact_request_ids=sorted(changed_requests),
            appended_gap_ids=[g.gap_id for g in gaps],
            appended_predicate_ids=added_predicates,
            appended_requirement_ids=added_requirements,
            appended_fact_request_ids=added_requests,
            candidate_dispatch_authorized=False,
            release_authority=False,
        ),
        "correction_sha256",
    )


def verify_correction(evidence: ParentEvidence, correction: Correction) -> None:
    correction = Correction.model_validate(correction.model_dump(mode="json"))
    if apply_corrections(evidence, correction.repairs) != correction:
        raise native.Error(
            "correction_replay", "corrected inventory differs from the bounded replay"
        )


def make_review_request(evidence: ParentEvidence, correction: Correction) -> native.ReviewRequest:
    verify_correction(evidence, correction)
    return native.make_review_request(evidence.source, correction.child_inventory)


def prepare_vocabulary(
    evidence: ParentEvidence,
    correction: Correction,
    request: native.ReviewRequest,
    raw_review: bytes,
) -> native.VocabularyReadiness:
    if request != make_review_request(evidence, correction):
        raise native.Error("correction_binding", "child review request is not exact replay")
    review = native.Review.model_validate(
        native.v2._strict_object(raw_review, "corrected source review")
    )
    return native.prepare_vocabulary(
        evidence.source.target,
        evidence.source,
        correction.child_inventory,
        request,
        review,
    )
