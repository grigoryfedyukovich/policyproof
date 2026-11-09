"""One-call typed preservation review with code-owned quantity-role transfer.

This additive V4 path keeps V2 preservation and V3 typed/role-reviewed proofs
fully replayable.  It moves source-role classification into the already
independent preservation review response, then projects that single response
into the unchanged V2 preservation checker and the unchanged V2 quantity-role
transfer checker.  No reviewer can directly approve a transfer.

Structured ``needs_source`` findings are always projected as blocking V2
findings.  A separately frozen source adjudication may clear only its own
finding, and only with a cited ``cannot_weaken_bound`` outcome.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from functools import cache
from typing import Any, Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_primitive_preservation_adjudication as source_adjudication
from app.translation import source_quantity_role_binding as roles
from app.translation import source_quantity_target as quantity

PROTOCOL: Literal["source-primitive-preservation-proof-v4"] = (
    "source-primitive-preservation-proof-v4"
)
REVIEW_PROTOCOL: Literal["source-primitive-preservation-review-v4"] = (
    "source-primitive-preservation-review-v4"
)
REQUEST_PROTOCOL: Literal["source-primitive-preservation-request-v4"] = (
    "source-primitive-preservation-request-v4"
)

REVIEW_CONTRACT = (
    preservation.CONTRACT
    + " In the SAME response, classify the source-side quantity role for every primitive claim "
    + "under the classification-only semantics of source-quantity-role-review-v2. The code-owned "
    + "target roles and transfer matrix remain authoritative; your classification cannot approve "
    + "a transfer. If preservation depends on an external instrument named by the frozen source, "
    + "record a structured needs_source item naming that instrument, the exact precedence-trigger "
    + "citation(s), affected claim(s), and the missing applicability fact. Do not downgrade such a "
    + "dependency to background_only and do not assume enforceability. A needs_source item blocks "
    + "unless a separately frozen primary-material adjudication clears exactly that dependency."
)


class Review(native.Record):
    protocol: Literal["source-primitive-preservation-review-v4"] = Field(...)
    request_sha256: str = Field(pattern=native.HASH)
    source_context_sha256: str = Field(pattern=native.HASH)
    typed_context_sha256: str = Field(pattern=native.HASH)
    freeze_sha256: str = Field(pattern=native.HASH)
    typed_freeze_sha256: str = Field(pattern=native.HASH)
    role_binding_sha256: str = Field(pattern=native.HASH)
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    measurement_assessments: tuple[preservation.MeasurementAssessment, ...] = Field(min_length=1)
    claim_assessments: tuple[preservation.ClaimAssessment, ...] = Field(min_length=1)
    uncertainty_assessments: tuple[preservation.UncertaintyAssessment, ...] = Field(...)
    findings: tuple[preservation.Finding, ...] = ()
    role_assessments: tuple[roles.ClaimRoleAssessment, ...] = Field(min_length=1)
    needs_source: tuple[source_adjudication.NeedsSourceDraft, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> Review:
        native.unique(
            [assessment.measurement_id for assessment in self.measurement_assessments],
            "combined preservation measurement assessment",
        )
        native.unique(
            [assessment.claim_id for assessment in self.claim_assessments],
            "combined preservation claim assessment",
        )
        pairs = [
            (assessment.uncertainty_id, assessment.claim_id)
            for assessment in self.uncertainty_assessments
        ]
        if len(pairs) != len(set(pairs)):
            raise ValueError("duplicate combined preservation uncertainty/claim edge")
        native.unique([finding.finding_id for finding in self.findings], "combined finding")
        native.unique(
            [assessment.claim_id for assessment in self.role_assessments],
            "combined quantity-role claim assessment",
        )
        native.unique([finding.finding_id for finding in self.needs_source], "needs-source finding")
        overlap = {finding.finding_id for finding in self.findings} & {
            finding.finding_id for finding in self.needs_source
        }
        if overlap:
            raise ValueError("needs_source identity collides with ordinary preservation finding")
        return self


@cache
def _review_schema() -> dict[str, Any]:
    return Review.model_json_schema()


class ReviewRequest(native.Record):
    protocol: Literal["source-primitive-preservation-request-v4"] = REQUEST_PROTOCOL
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
        base = self.base_preservation_request
        binding = self.typed_measurement_binding
        freeze = self.typed_authoring_freeze
        role_binding = self.role_binding
        if (
            binding.source_request_sha256 != base.source_request_sha256
            or binding.target_sha256 != base.target.target_sha256
            or binding.target_binding_sha256 != base.target_binding_sha256
            or freeze.source_request_sha256 != base.source_request_sha256
            or freeze.base_freeze != base.authoring_freeze
            or freeze.binding_sha256 != binding.binding_sha256
            or role_binding.source_request_sha256 != base.source_request_sha256
            or role_binding.target_sha256 != base.target.target_sha256
            or role_binding.typed_binding_sha256 != binding.binding_sha256
        ):
            raise ValueError("combined preservation typed/source/role lineage changed")
        roles._validate_roles(binding, role_binding.roles)
        if self.role_review_contract != roles.REVIEW_CONTRACT_V2:
            raise ValueError("combined preservation role-review contract changed")
        if self.review_schema != _review_schema() or self.review_contract != REVIEW_CONTRACT:
            raise ValueError("combined preservation review schema or contract changed")
        native.check_hash(self, "request_sha256")
        return self


def make_review_request(
    context: typed.Context,
    role_binding: roles.BindingSet,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> ReviewRequest:
    typed.verify_materialization(context)
    role_binding = roles.BindingSet.model_validate(role_binding.model_dump(mode="json"))
    expected = roles.make_binding_set(context, list(role_binding.roles))
    if role_binding != expected:
        raise native.Error(
            "combined_preservation_binding", "quantity-role binding is not exact replay"
        )
    base = typed.base_context(context)
    base_request = preservation.make_review_request(base, quantity_target=quantity_target)
    return native.sealed(
        ReviewRequest,
        dict(
            protocol=REQUEST_PROTOCOL,
            base_preservation_request=base_request.model_dump(mode="json"),
            typed_context_sha256=typed.context_sha256(context),
            typed_measurement_binding=context.authoring_request.binding_set.model_dump(mode="json"),
            typed_authoring_freeze=context.freeze.model_dump(mode="json"),
            role_binding=role_binding.model_dump(mode="json"),
            role_review_contract=roles.REVIEW_CONTRACT_V2,
            review_schema=deepcopy(_review_schema()),
            review_contract=REVIEW_CONTRACT,
        ),
        "request_sha256",
    )


def _generated_source_findings(
    base: primitive.Context,
    review: Review,
    quantity_target: quantity.QuantityTarget | None,
) -> tuple[source_adjudication.NeedsSourceFinding, ...]:
    return tuple(
        source_adjudication.freeze_needs_source(base, draft, quantity_target=quantity_target)
        for draft in review.needs_source
    )


def _project_preservation_review(
    base: primitive.Context,
    review: Review,
    source_findings: tuple[source_adjudication.NeedsSourceFinding, ...],
    *,
    quantity_target: quantity.QuantityTarget | None,
) -> bytes:
    request = preservation.make_review_request(base, quantity_target=quantity_target)
    generated = [
        preservation.Finding(
            finding_id=item.finding_id,
            impact="blocks_preservation",
            claim_ids=tuple(bound.claim_id for bound in item.affected_bounds),
            source_quote_ids=item.precedence_trigger_quote_ids,
            reason=(
                "External source dependency: "
                + item.instrument_name
                + "; missing applicability fact: "
                + item.missing_applicability_fact
            ),
        )
        for item in source_findings
    ]
    body = dict(
        protocol=preservation.REVIEW_PROTOCOL,
        request_sha256=request.request_sha256,
        source_context_sha256=request.source_context_sha256,
        freeze_sha256=base.freeze.freeze_sha256,
        quantity_target_sha256=request.quantity_target_sha256,
        measurement_assessments=[
            item.model_dump(mode="json") for item in review.measurement_assessments
        ],
        claim_assessments=[item.model_dump(mode="json") for item in review.claim_assessments],
        uncertainty_assessments=[
            item.model_dump(mode="json") for item in review.uncertainty_assessments
        ],
        findings=[item.model_dump(mode="json") for item in (*review.findings, *generated)],
        interpretation=review.interpretation,
    )
    return native.canonical_bytes(body)


def _project_role_review(
    context: typed.Context,
    role_binding: roles.BindingSet,
    review: Review,
    *,
    quantity_target: quantity.QuantityTarget | None,
) -> bytes:
    request = roles.make_review_request(
        context,
        role_binding,
        quantity_target=quantity_target,
        review_protocol=roles.REVIEW_PROTOCOL_V2,
    )
    return native.canonical_bytes(
        dict(
            protocol=roles.REVIEW_PROTOCOL_V2,
            request_sha256=request.request_sha256,
            role_binding_sha256=role_binding.binding_sha256,
            assessments=[item.model_dump(mode="json") for item in review.role_assessments],
            interpretation=review.interpretation,
        )
    )


def _review(
    context: typed.Context,
    role_binding: roles.BindingSet,
    raw_review: bytes,
    quantity_target: quantity.QuantityTarget | None,
) -> tuple[Review, bytes, bytes, tuple[source_adjudication.NeedsSourceFinding, ...]]:
    request = make_review_request(context, role_binding, quantity_target=quantity_target)
    review = Review.model_validate(
        native.v2._strict_object(raw_review, "combined primitive preservation V4 first response")
    )
    base = typed.base_context(context)
    if (
        review.request_sha256 != request.request_sha256
        or review.source_context_sha256 != primitive.context_sha256(base)
        or review.typed_context_sha256 != typed.context_sha256(context)
        or review.freeze_sha256 != base.freeze.freeze_sha256
        or review.typed_freeze_sha256 != context.freeze.freeze_sha256
        or review.role_binding_sha256 != role_binding.binding_sha256
        or review.quantity_target_sha256 != request.base_preservation_request.quantity_target_sha256
    ):
        raise native.Error(
            "combined_preservation_review_binding",
            "combined preservation review belongs to another source/target/request",
        )
    source_findings = _generated_source_findings(base, review, quantity_target)
    base_raw = _project_preservation_review(
        base, review, source_findings, quantity_target=quantity_target
    )
    role_raw = _project_role_review(context, role_binding, review, quantity_target=quantity_target)
    # Reuse the unchanged validators to enforce complete coverage, citations and
    # deterministic role-transfer inputs.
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
    """Return the exact V2 preservation projection used by V4 replay."""
    return _review(context, role_binding, raw_review, quantity_target)[1]


def _dependency_results(
    source_findings: tuple[source_adjudication.NeedsSourceFinding, ...],
    source_adjudications: Mapping[str, tuple[source_adjudication.PrimaryMaterial, bytes]] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    supplied = {} if source_adjudications is None else dict(source_adjudications)
    known = {finding.finding_id for finding in source_findings}
    extras = set(supplied) - known
    if extras:
        raise native.Error(
            "source_adjudication_binding",
            "source adjudication supplied for unknown finding: " + ", ".join(sorted(extras)),
        )
    results: list[dict[str, Any]] = []
    blockers: list[str] = []
    for finding in source_findings:
        bundle = supplied.get(finding.finding_id)
        if bundle is None:
            blocker = "source_dependency:" + finding.finding_id + ":needs_source"
            blockers.append(blocker)
            results.append(
                dict(
                    finding_id=finding.finding_id,
                    finding_sha256=finding.finding_sha256,
                    material_sha256=None,
                    raw_adjudication_sha256=None,
                    adjudication_sha256=None,
                    outcome="needs_source",
                    blocking_reasons=[blocker],
                )
            )
            continue
        primary_material, raw_adjudication = bundle
        parsed = source_adjudication.parse_adjudication(finding, primary_material, raw_adjudication)
        item_blockers = source_adjudication.adjudication_blockers(
            finding, primary_material, raw_adjudication
        )
        blockers.extend(item_blockers)
        results.append(
            dict(
                finding_id=finding.finding_id,
                finding_sha256=finding.finding_sha256,
                material_sha256=primary_material.material_sha256,
                raw_adjudication_sha256=native.v2.bytes_digest(raw_adjudication),
                adjudication_sha256=native.digest(parsed),
                outcome=parsed.outcome,
                blocking_reasons=item_blockers,
            )
        )
    return results, blockers


def _wrap(
    context: typed.Context,
    base_proof: Mapping[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_review: bytes | None,
    source_adjudications: Mapping[str, tuple[source_adjudication.PrimaryMaterial, bytes]] | None,
    quantity_target: quantity.QuantityTarget | None,
) -> dict[str, Any]:
    typed.verify_materialization(context)
    base = typed.base_context(context)
    review = None
    source_findings: tuple[source_adjudication.NeedsSourceFinding, ...] = ()
    role_blockers: list[str]
    request = make_review_request(context, role_binding, quantity_target=quantity_target)
    if raw_review is None:
        base_raw = None
        role_blockers = ["fresh_combined_preservation_v4_review_required"]
    else:
        review, base_raw, role_raw, source_findings = _review(
            context, role_binding, raw_review, quantity_target
        )
        role_blockers = roles.review_blockers(
            context, role_binding, role_raw, quantity_target=quantity_target
        )
    preservation.verify_case(
        base,
        base_proof,
        raw_review=base_raw,
        quantity_target=quantity_target,
    )
    dependency_results, dependency_blockers = _dependency_results(
        source_findings, source_adjudications
    )
    generated_blockers = {"finding:" + finding.finding_id for finding in source_findings}
    base_non_dependency_blockers = [
        blocker for blocker in base_proof["blocking_reasons"] if blocker not in generated_blockers
    ]
    blockers = base_non_dependency_blockers + role_blockers + dependency_blockers
    body = dict(
        protocol=PROTOCOL,
        timeout_ms=base_proof["timeout_ms"],
        typed_context_sha256=typed.context_sha256(context),
        source_request_sha256=context.source.request_sha256,
        target_sha256=context.source.target.target_sha256,
        target_binding_sha256=native.digest(context.source.target),
        typed_authoring_request_sha256=context.authoring_request.request_sha256,
        typed_measurement_binding_sha256=context.authoring_request.binding_set.binding_sha256,
        typed_authoring_freeze_sha256=context.freeze.freeze_sha256,
        base_context_sha256=primitive.context_sha256(base),
        base_preservation_proof_sha256=base_proof["sha256"],
        base_preservation_proof=dict(base_proof),
        combined_review_request_sha256=request.request_sha256,
        raw_combined_review_sha256=None
        if raw_review is None
        else native.v2.bytes_digest(raw_review),
        role_binding=role_binding.model_dump(mode="json"),
        role_binding_sha256=role_binding.binding_sha256,
        quantity_target=None
        if quantity_target is None
        else quantity_target.model_dump(mode="json"),
        quantity_target_sha256=None if quantity_target is None else quantity_target.binding_sha256,
        review_calls_required=1,
        observations=dict(base_proof["observations"]),
        formula_sha256=base_proof["formula_sha256"],
        mathematical_answer=base_proof["mathematical_answer"],
        preservation_v2_qualified=base_proof["source_hypothesis_qualified"],
        preservation_non_dependency_qualified=not base_non_dependency_blockers,
        quantity_role_qualified=not role_blockers,
        quantity_role_blockers=role_blockers,
        source_dependency_results=dependency_results,
        source_dependencies_qualified=not dependency_blockers,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        native_inventory_used=False,
        acquisition_graph_executed=False,
        positive_authority=False,
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification=(
            "Negative-only V4 primitive preservation: unchanged V1 mathematical kernel, one "
            "combined independent preservation/quantity-role review, code-owned typed bindings "
            "and transfer checks, plus explicit citation-bound source dependency adjudication."
        ),
    )
    return {**body, "sha256": native.digest(body)}


def prove_case(
    context: typed.Context,
    observations: Mapping[str, object],
    *,
    role_binding: roles.BindingSet,
    raw_review: bytes | None = None,
    source_adjudications: Mapping[str, tuple[source_adjudication.PrimaryMaterial, bytes]]
    | None = None,
    timeout_ms: int = 2000,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    base = typed.base_context(context)
    base_raw = None
    if raw_review is not None:
        _, base_raw, _, _ = _review(context, role_binding, raw_review, quantity_target)
    base_proof = preservation.prove_case(
        base,
        observations,
        raw_review=base_raw,
        timeout_ms=timeout_ms,
        quantity_target=quantity_target,
    )
    return _wrap(
        context,
        base_proof,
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
    source_adjudications: Mapping[str, tuple[source_adjudication.PrimaryMaterial, bytes]]
    | None = None,
    timeout_ms: int | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("preservation_v4_replay", "V4 preservation proof hash changed")
    budget = proof.get("timeout_ms")
    if type(budget) is not int or not 1 <= budget <= 60_000:
        raise native.Error("preservation_v4_replay", "V4 solver budget is invalid")
    if timeout_ms is not None and timeout_ms != budget:
        raise native.Error("preservation_v4_replay", "V4 solver budget changed")
    embedded = proof.get("base_preservation_proof")
    if not isinstance(embedded, Mapping):
        raise native.Error("preservation_v4_replay", "V4 base preservation proof is missing")
    replay = _wrap(
        context,
        embedded,
        role_binding=role_binding,
        raw_review=raw_review,
        source_adjudications=source_adjudications,
        quantity_target=quantity_target,
    )
    if replay != proof:
        raise native.Error("preservation_v4_replay", "V4 preservation proof differs from replay")
