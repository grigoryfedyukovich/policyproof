"""Typed-measurement + quantity-role successor to primitive preservation V2.

V1 primitive authoring and V2 preservation remain byte/schema compatible and
unchanged.  This V3 wrapper requires the additive typed authoring lineage and an
independent quantity-role review before a mathematical negative may qualify as
source-backed.  The native solver formula is still the unchanged V1 primitive
kernel; this layer only tightens semantic authority around that formula.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_quantity_role_binding as roles
from app.translation import source_quantity_target as quantity

PROTOCOL: Literal["source-primitive-preservation-proof-v3"] = (
    "source-primitive-preservation-proof-v3"
)


def _role_review(
    context: typed.Context,
    role_binding: roles.BindingSet,
    raw_role_review: bytes | None,
    quantity_target: quantity.QuantityTarget | None,
) -> tuple[list[str], str | None, str | None]:
    if raw_role_review is None:
        request = roles.make_review_request(context, role_binding, quantity_target=quantity_target)
        return ["fresh_quantity_role_review_required"], request.request_sha256, None
    review = roles.parse_review(raw_role_review)
    request = roles.make_review_request(
        context,
        role_binding,
        quantity_target=quantity_target,
        review_protocol=review.protocol,
    )
    blockers = roles.review_blockers(
        context, role_binding, raw_role_review, quantity_target=quantity_target
    )
    return blockers, request.request_sha256, native.digest(review)


def _wrap(
    context: typed.Context,
    base_proof: Mapping[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_role_review: bytes | None,
    raw_preservation_review: bytes | None,
    quantity_target: quantity.QuantityTarget | None,
) -> dict[str, Any]:
    typed.verify_materialization(context)
    base = typed.base_context(context)
    role_blockers, role_request_sha256, role_review_sha256 = _role_review(
        context, role_binding, raw_role_review, quantity_target
    )
    preservation.verify_case(
        base,
        base_proof,
        raw_review=raw_preservation_review,
        quantity_target=quantity_target,
    )
    blockers = list(base_proof["blocking_reasons"]) + role_blockers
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
        raw_preservation_review_sha256=None
        if raw_preservation_review is None
        else native.v2.bytes_digest(raw_preservation_review),
        role_binding=role_binding.model_dump(mode="json"),
        role_binding_sha256=role_binding.binding_sha256,
        role_review_request_sha256=role_request_sha256,
        raw_role_review_sha256=None
        if raw_role_review is None
        else native.v2.bytes_digest(raw_role_review),
        role_review_sha256=role_review_sha256,
        quantity_target=None
        if quantity_target is None
        else quantity_target.model_dump(mode="json"),
        quantity_target_sha256=None if quantity_target is None else quantity_target.binding_sha256,
        observations=dict(base_proof["observations"]),
        formula_sha256=base_proof["formula_sha256"],
        mathematical_answer=base_proof["mathematical_answer"],
        preservation_v2_qualified=base_proof["source_hypothesis_qualified"],
        quantity_role_qualified=not role_blockers,
        quantity_role_blockers=role_blockers,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        native_inventory_used=False,
        acquisition_graph_executed=False,
        positive_authority=False,
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification=(
            "Negative-only V3 primitive preservation: unchanged V1 mathematical kernel, V2 "
            "whole-source preservation review, canonical typed measurements, and an independent "
            "code-checked quantity-role transfer. Positive release remains forbidden."
        ),
    )
    return {**body, "sha256": native.digest(body)}


def prove_case(
    context: typed.Context,
    observations: Mapping[str, object],
    *,
    role_binding: roles.BindingSet,
    raw_preservation_review: bytes | None = None,
    raw_role_review: bytes | None = None,
    timeout_ms: int = 2000,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    base = typed.base_context(context)
    base_proof = preservation.prove_case(
        base,
        observations,
        raw_review=raw_preservation_review,
        timeout_ms=timeout_ms,
        quantity_target=quantity_target,
    )
    return _wrap(
        context,
        base_proof,
        role_binding=role_binding,
        raw_role_review=raw_role_review,
        raw_preservation_review=raw_preservation_review,
        quantity_target=quantity_target,
    )


def verify_case(
    context: typed.Context,
    proof: Mapping[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_preservation_review: bytes | None = None,
    raw_role_review: bytes | None = None,
    timeout_ms: int | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("preservation_v3_replay", "V3 preservation proof hash changed")
    budget = proof.get("timeout_ms")
    if type(budget) is not int or not 1 <= budget <= 60_000:
        raise native.Error("preservation_v3_replay", "V3 solver budget is invalid")
    if timeout_ms is not None and timeout_ms != budget:
        raise native.Error("preservation_v3_replay", "V3 solver budget changed")
    embedded = proof.get("base_preservation_proof")
    if not isinstance(embedded, Mapping):
        raise native.Error("preservation_v3_replay", "V3 base preservation proof is missing")
    replay = _wrap(
        context,
        embedded,
        role_binding=role_binding,
        raw_role_review=raw_role_review,
        raw_preservation_review=raw_preservation_review,
        quantity_target=quantity_target,
    )
    if replay != proof:
        raise native.Error("preservation_v3_replay", "V3 preservation proof differs from replay")
