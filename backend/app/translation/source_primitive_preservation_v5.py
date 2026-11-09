"""One canonical finding graph and explicit dependency-scoped preservation.

V2/V3/V4 contracts remain unchanged. Pending claims project to V2 unknowns;
only their exact, fully discharged dependency edges can clear those blockers.
No conversion of a plain unknown to a preserved assessment is performed.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from functools import cache
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_preservation as preservation
from app.translation import source_primitive_preservation_adjudication as adjudication
from app.translation import source_primitive_preservation_v4 as v4
from app.translation import source_quantity_role_binding as roles
from app.translation import source_quantity_target as quantity

PROTOCOL: Literal["source-primitive-preservation-proof-v5"] = (
    "source-primitive-preservation-proof-v5"
)
REVIEW_PROTOCOL: Literal["source-primitive-preservation-review-v5"] = (
    "source-primitive-preservation-review-v5"
)
REQUEST_PROTOCOL: Literal["source-primitive-preservation-request-v5"] = (
    "source-primitive-preservation-request-v5"
)
REVIEW_CONTRACT = (
    preservation.CONTRACT
    + " V5 adds exactly one explicitly scoped alternative to the plain claim assessments: "
    "pending_source. Use it ONLY when non-dependency preservation is preserved, with a cited "
    "reason and a separate non_dependency_reason establishing that every remaining potential "
    "weakening is confined to the exact dependency_ids. All other uncertainty remains unknown "
    "or not_preserved. Do not mark a dependency-affected claim unconditionally preserved. "
    "Use ONE findings array with kind ordinary or needs_source and one globally unique finding_id "
    "per item; never duplicate a dependency in an ordinary finding or in a second array. A "
    "needs_source finding names the external instrument, its exact source precedence trigger, "
    "affected claims and missing applicability fact. Every pending_source dependency_ids list "
    "must name exactly all needs_source findings affecting that claim. Findings may affect a "
    "plain unknown/not_preserved claim, but clearing them cannot upgrade that claim. Only a "
    "separately frozen, cited cannot_weaken_bound adjudication can discharge a dependency; "
    "missing material, unknown applicability and concrete overrides keep it blocking. Classify "
    "source-side quantity roles in this SAME response under the supplied classification-only "
    "role contract; code alone checks target transfer. The TOP-LEVEL V5 review_schema governs "
    "your sole response; nested historical schemas are context, not additional response formats."
)


class OrdinaryFinding(preservation.Finding):
    kind: Literal["ordinary"] = Field(...)


class DependencyFinding(adjudication.NeedsSourceDraft):
    kind: Literal["needs_source"] = Field(...)


Finding = Annotated[OrdinaryFinding | DependencyFinding, Field(discriminator="kind")]


class PendingClaimAssessment(native.Record):
    claim_id: str = Field(pattern=native.ID)
    preservation: Literal["pending_source"] = Field(...)
    non_dependency_preservation: Literal["preserved"] = Field(...)
    non_dependency_reason: str = Field(min_length=1)
    dependency_ids: tuple[str, ...] = Field(
        min_length=1,
        description="Exactly all needs_source finding IDs affecting this claim; no ordinary IDs.",
    )
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> PendingClaimAssessment:
        native.unique(list(self.dependency_ids), "pending-source dependency")
        return self


ClaimAssessment = Annotated[
    preservation.ClaimAssessment | PendingClaimAssessment, Field(discriminator="preservation")
]


class Review(native.Record):
    protocol: Literal["source-primitive-preservation-review-v5"] = Field(...)
    request_sha256: str = Field(pattern=native.HASH)
    source_context_sha256: str = Field(pattern=native.HASH)
    typed_context_sha256: str = Field(pattern=native.HASH)
    freeze_sha256: str = Field(pattern=native.HASH)
    typed_freeze_sha256: str = Field(pattern=native.HASH)
    role_binding_sha256: str = Field(pattern=native.HASH)
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    measurement_assessments: tuple[preservation.MeasurementAssessment, ...] = Field(min_length=1)
    claim_assessments: tuple[ClaimAssessment, ...] = Field(min_length=1)
    uncertainty_assessments: tuple[preservation.UncertaintyAssessment, ...] = Field(...)
    findings: tuple[Finding, ...] = Field(
        default=(), description="One canonical finding identity, across both kinds. No second list."
    )
    role_assessments: tuple[roles.ClaimRoleAssessment, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def dependency_graph(self) -> Review:
        native.unique(
            [a.measurement_id for a in self.measurement_assessments], "measurement assessment"
        )
        native.unique([a.claim_id for a in self.claim_assessments], "claim assessment")
        native.unique([a.claim_id for a in self.role_assessments], "role assessment")
        native.unique([f.finding_id for f in self.findings], "canonical finding")
        pairs = [(a.uncertainty_id, a.claim_id) for a in self.uncertainty_assessments]
        if len(pairs) != len(set(pairs)):
            raise ValueError("duplicate uncertainty/claim edge")
        dependencies = [f for f in self.findings if isinstance(f, DependencyFinding)]
        for assessment in self.claim_assessments:
            affected = {
                f.finding_id for f in dependencies if assessment.claim_id in f.affected_claim_ids
            }
            if isinstance(assessment, PendingClaimAssessment):
                if set(assessment.dependency_ids) != affected:
                    raise ValueError(
                        "pending claim dependency IDs must exactly cover its source dependencies"
                    )
            elif assessment.preservation == "preserved" and affected:
                raise ValueError("dependency-affected claim cannot be unconditionally preserved")
        return self


@cache
def _review_schema() -> dict[str, Any]:
    return Review.model_json_schema()


class ReviewRequest(native.Record):
    protocol: Literal["source-primitive-preservation-request-v5"] = REQUEST_PROTOCOL
    base_preservation_request: preservation.ReviewRequest
    typed_context_sha256: str = Field(pattern=native.HASH)
    typed_measurement_binding: typed.BindingSet
    typed_authoring_freeze: typed.AuthoringFreeze
    role_binding: roles.BindingSet
    role_review_contract: str = roles.REVIEW_CONTRACT_V2
    review_schema: dict[str, Any]
    review_contract: str = REVIEW_CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        # Reuse historical lineage validation, without changing its schema or hash.
        legacy = self.model_dump(mode="json", exclude={"request_sha256"})
        legacy.update(
            protocol=v4.REQUEST_PROTOCOL,
            review_schema=deepcopy(v4._review_schema()),
            review_contract=v4.REVIEW_CONTRACT,
        )
        native.sealed(v4.ReviewRequest, legacy, "request_sha256")
        if self.review_schema != _review_schema() or self.review_contract != REVIEW_CONTRACT:
            raise ValueError("V5 review schema or contract changed")
        native.check_hash(self, "request_sha256")
        return self


def make_review_request(
    context: typed.Context,
    role_binding: roles.BindingSet,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> ReviewRequest:
    legacy = v4.make_review_request(context, role_binding, quantity_target=quantity_target)
    body = legacy.model_dump(mode="json", exclude={"request_sha256"})
    body.update(
        protocol=REQUEST_PROTOCOL,
        review_schema=deepcopy(_review_schema()),
        review_contract=REVIEW_CONTRACT,
    )
    return native.sealed(ReviewRequest, body, "request_sha256")


def _projection_id(kind: str, finding_id: str) -> str:
    return kind + "_" + native.digest(finding_id)


def _review(
    context: typed.Context,
    role_binding: roles.BindingSet,
    raw_review: bytes,
    quantity_target: quantity.QuantityTarget | None,
) -> tuple[Review, bytes, bytes, tuple[adjudication.NeedsSourceFinding, ...]]:
    request = make_review_request(context, role_binding, quantity_target=quantity_target)
    review = Review.model_validate(
        native.v2._strict_object(raw_review, "V5 preservation first response")
    )
    expected = dict(
        request_sha256=request.request_sha256,
        source_context_sha256=request.base_preservation_request.source_context_sha256,
        typed_context_sha256=request.typed_context_sha256,
        freeze_sha256=request.base_preservation_request.authoring_freeze.freeze_sha256,
        typed_freeze_sha256=request.typed_authoring_freeze.freeze_sha256,
        role_binding_sha256=request.role_binding.binding_sha256,
        quantity_target_sha256=request.base_preservation_request.quantity_target_sha256,
    )
    if any(getattr(review, name) != value for name, value in expected.items()):
        raise native.Error(
            "preservation_v5_binding", "V5 review belongs to another request/context"
        )
    base = typed.base_context(context)
    source_findings = tuple(
        adjudication.freeze_needs_source(
            base, f.model_dump(mode="json", exclude={"kind"}), quantity_target=quantity_target
        )
        for f in review.findings
        if isinstance(f, DependencyFinding)
    )
    claims = []
    for assessment in review.claim_assessments:
        if isinstance(assessment, PendingClaimAssessment):
            claims.append(
                dict(
                    claim_id=assessment.claim_id,
                    preservation="unknown",
                    source_quote_ids=list(assessment.source_quote_ids),
                    reason=assessment.reason,
                )
            )
        else:
            claims.append(assessment.model_dump(mode="json"))
    findings = []
    for finding in review.findings:
        if isinstance(finding, OrdinaryFinding):
            item = finding.model_dump(mode="json", exclude={"kind"})
            item["finding_id"] = _projection_id("ordinary", finding.finding_id)
        else:
            item = dict(
                finding_id=_projection_id("dependency", finding.finding_id),
                impact="blocks_preservation",
                claim_ids=list(finding.affected_claim_ids),
                source_quote_ids=list(finding.precedence_trigger_quote_ids),
                reason=finding.reason,
            )
        findings.append(item)
    base_request = request.base_preservation_request
    base_raw = native.canonical_bytes(
        dict(
            protocol=preservation.REVIEW_PROTOCOL,
            request_sha256=base_request.request_sha256,
            source_context_sha256=base_request.source_context_sha256,
            freeze_sha256=base.freeze.freeze_sha256,
            quantity_target_sha256=base_request.quantity_target_sha256,
            measurement_assessments=[
                a.model_dump(mode="json") for a in review.measurement_assessments
            ],
            claim_assessments=claims,
            uncertainty_assessments=[
                a.model_dump(mode="json") for a in review.uncertainty_assessments
            ],
            findings=findings,
            interpretation=review.interpretation,
        )
    )
    role_request = roles.make_review_request(
        context,
        role_binding,
        quantity_target=quantity_target,
        review_protocol=roles.REVIEW_PROTOCOL_V2,
    )
    role_raw = native.canonical_bytes(
        dict(
            protocol=roles.REVIEW_PROTOCOL_V2,
            request_sha256=role_request.request_sha256,
            role_binding_sha256=role_binding.binding_sha256,
            assessments=[a.model_dump(mode="json") for a in review.role_assessments],
            interpretation=review.interpretation,
        )
    )
    preservation.review_blockers(base, base_raw, quantity_target=quantity_target)
    roles.review_blockers(context, role_binding, role_raw, quantity_target=quantity_target)
    return review, base_raw, role_raw, source_findings


def projected_base_review(
    context: typed.Context,
    role_binding: roles.BindingSet,
    raw_review: bytes,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> bytes:
    return _review(context, role_binding, raw_review, quantity_target)[1]


def _wrap(
    context: typed.Context,
    base_proof: Mapping[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_review: bytes | None,
    source_adjudications: Mapping[str, tuple[adjudication.PrimaryMaterial, bytes]] | None,
    quantity_target: quantity.QuantityTarget | None,
) -> dict[str, Any]:
    request = make_review_request(context, role_binding, quantity_target=quantity_target)
    review = None
    source_findings: tuple[adjudication.NeedsSourceFinding, ...] = ()
    base_raw = None
    role_blockers = ["fresh_combined_preservation_v5_review_required"]
    if raw_review is not None:
        review, base_raw, role_raw, source_findings = _review(
            context, role_binding, raw_review, quantity_target
        )
        role_blockers = roles.review_blockers(
            context, role_binding, role_raw, quantity_target=quantity_target
        )
    base = typed.base_context(context)
    preservation.verify_case(base, base_proof, raw_review=base_raw, quantity_target=quantity_target)
    results, dependency_blockers = v4._dependency_results(source_findings, source_adjudications)
    cleared = {r["finding_id"] for r in results if r["outcome"] == "cannot_weaken_bound"}
    pending = (
        []
        if review is None
        else [a for a in review.claim_assessments if isinstance(a, PendingClaimAssessment)]
    )
    generated = {"finding:" + _projection_id("dependency", f.finding_id) for f in source_findings}
    pending_blockers = {"claim:" + a.claim_id + ":unknown" for a in pending}
    non_dependency = [
        b for b in base_proof["blocking_reasons"] if b not in generated | pending_blockers
    ]
    pending_results: list[dict[str, Any]] = [
        dict(
            claim_id=a.claim_id,
            dependency_ids=list(a.dependency_ids),
            non_dependency_preservation=a.non_dependency_preservation,
            qualified=set(a.dependency_ids) <= cleared,
        )
        for a in pending
    ]
    blockers = (
        non_dependency
        + role_blockers
        + dependency_blockers
        + [
            "claim:" + p["claim_id"] + ":pending_source"
            for p in pending_results
            if not p["qualified"]
        ]
    )
    body = dict(
        protocol=PROTOCOL,
        timeout_ms=base_proof["timeout_ms"],
        typed_context_sha256=typed.context_sha256(context),
        combined_review_request_sha256=request.request_sha256,
        raw_combined_review_sha256=None
        if raw_review is None
        else native.v2.bytes_digest(raw_review),
        base_preservation_proof=dict(base_proof),
        base_preservation_proof_sha256=base_proof["sha256"],
        role_binding_sha256=role_binding.binding_sha256,
        quantity_target_sha256=None if quantity_target is None else quantity_target.binding_sha256,
        observations=dict(base_proof["observations"]),
        mathematical_answer=base_proof["mathematical_answer"],
        preservation_v2_qualified=base_proof["source_hypothesis_qualified"],
        preservation_non_dependency_qualified=not non_dependency,
        non_dependency_blockers=non_dependency,
        source_dependency_results=results,
        source_dependencies_qualified=not dependency_blockers,
        pending_claim_results=pending_results,
        quantity_role_blockers=role_blockers,
        quantity_role_qualified=not role_blockers,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        review_calls_required=1,
        negative_only=True,
        positive_authority=False,
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification="Conditional negative-only V5: unified dependencies and explicit pending-source edges; no plain unknown upgrade.",
    )
    return {**body, "sha256": native.digest(body)}


def prove_case(
    context: typed.Context,
    observations: Mapping[str, object],
    *,
    role_binding: roles.BindingSet,
    raw_review: bytes | None = None,
    source_adjudications: Mapping[str, tuple[adjudication.PrimaryMaterial, bytes]] | None = None,
    timeout_ms: int = 2000,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    base_raw = (
        None
        if raw_review is None
        else projected_base_review(
            context, role_binding, raw_review, quantity_target=quantity_target
        )
    )
    proof = preservation.prove_case(
        typed.base_context(context),
        observations,
        raw_review=base_raw,
        timeout_ms=timeout_ms,
        quantity_target=quantity_target,
    )
    return _wrap(
        context,
        proof,
        role_binding=role_binding,
        raw_review=raw_review,
        source_adjudications=source_adjudications,
        quantity_target=quantity_target,
    )


def verify_case(
    context: typed.Context,
    proof: Mapping[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_review: bytes | None = None,
    source_adjudications: Mapping[str, tuple[adjudication.PrimaryMaterial, bytes]] | None = None,
    timeout_ms: int | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("preservation_v5_replay", "V5 proof hash changed")
    budget = proof.get("timeout_ms")
    if (
        type(budget) is not int
        or not 1 <= budget <= 60_000
        or (timeout_ms is not None and timeout_ms != budget)
    ):
        raise native.Error("preservation_v5_replay", "V5 solver budget changed or invalid")
    embedded = proof.get("base_preservation_proof")
    if not isinstance(embedded, Mapping) or embedded.get("timeout_ms") != budget:
        raise native.Error("preservation_v5_replay", "V5 base proof or solver budget changed")
    replay = _wrap(
        context,
        embedded,
        role_binding=role_binding,
        raw_review=raw_review,
        source_adjudications=source_adjudications,
        quantity_target=quantity_target,
    )
    if replay != proof:
        raise native.Error("preservation_v5_replay", "V5 proof differs from replay")
