"""Structured negative release gate for typed/role-reviewed preservation V3."""

from __future__ import annotations

from typing import Any, Literal

from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_preservation_v3 as preservation_v3
from app.translation import source_quantity_role_binding as roles
from app.translation import source_quantity_target as quantity

from bench import source_primitive_preservation_observation as observation_v2


def qualify_structured_case(
    context: typed.Context,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    role_binding: roles.BindingSet,
    raw_preservation_review: bytes | None = None,
    raw_role_review: bytes | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    preservation_v3.verify_case(
        context,
        proof,
        role_binding=role_binding,
        raw_preservation_review=raw_preservation_review,
        raw_role_review=raw_role_review,
        quantity_target=quantity_target,
    )
    base = typed.base_context(context)
    base_decision = observation_v2.qualify_structured_case(
        base,
        proof["base_preservation_proof"],
        scenario_json,
        case_id=case_id,
        quantifier=quantifier,
        raw_review=raw_preservation_review,
        quantity_target=quantity_target,
    )
    authorized = (
        proof["source_hypothesis_qualified"]
        and proof["mathematical_answer"] == "no"
        and base_decision["observation_qualification"]["status"] == "qualified"
    )
    body = dict(
        protocol="structured-source-primitive-preservation-decision-v3",
        input_contract="canonical_typed_structured_primitive_measurements_only",
        natural_language_grounding_authorized=False,
        typed_context_sha256=typed.context_sha256(context),
        source_target_sha256=context.source.target.target_sha256,
        typed_measurement_binding_sha256=context.authoring_request.binding_set.binding_sha256,
        typed_authoring_freeze_sha256=context.freeze.freeze_sha256,
        primitive_preservation_v3_proof=proof,
        primitive_preservation_v3_proof_sha256=proof["sha256"],
        role_binding_sha256=role_binding.binding_sha256,
        raw_role_review_sha256=None
        if raw_role_review is None
        else native.v2.bytes_digest(raw_role_review),
        raw_preservation_review_sha256=None
        if raw_preservation_review is None
        else native.v2.bytes_digest(raw_preservation_review),
        quantity_target_sha256=None if quantity_target is None else quantity_target.binding_sha256,
        base_v2_observation_decision_sha256=base_decision["sha256"],
        public=base_decision["public"],
        observation_target=base_decision["observation_target"],
        observation_contract=base_decision["observation_contract"],
        observation_qualification=base_decision["observation_qualification"],
        observations=base_decision["observations"],
        uncertainties=base_decision["uncertainties"],
        negative_only=True,
        answer="no" if authorized else "abstain",
        release_authority=authorized,
        candidate_dispatch_authorized=False,
        semantic_truth_verified=False,
        qualification=(
            "Conditional NO only after V2 preservation, canonical typed measurement replay, "
            "independent quantity-role review, code-owned role-transfer validation, and exact "
            "structured observation qualification."
        ),
    )
    return {**body, "sha256": native.digest(body)}


def verify_decision(
    context: typed.Context,
    decision: dict[str, Any],
    *,
    role_binding: roles.BindingSet,
    raw_preservation_review: bytes | None = None,
    raw_role_review: bytes | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if decision.get("sha256") != native.digest(
        {k: v for k, v in decision.items() if k != "sha256"}
    ):
        raise native.Error("preservation_v3_decision_replay", "V3 decision hash changed")
    proof = decision.get("primitive_preservation_v3_proof")
    if not isinstance(proof, dict):
        raise native.Error("preservation_v3_decision_replay", "V3 decision proof is missing")
    public = decision["public"]
    target = observation_v2._observation_contract().conditions.evaluation.verify_target(
        public, decision["observation_target"]
    )
    quantifier = target.identity.parts[0].quantifier
    replay = qualify_structured_case(
        context,
        proof,
        public["scenario"].encode("utf-8"),
        case_id=public["id"],
        quantifier=quantifier,
        role_binding=role_binding,
        raw_preservation_review=raw_preservation_review,
        raw_role_review=raw_role_review,
        quantity_target=quantity_target,
    )
    if replay != decision:
        raise native.Error(
            "preservation_v3_decision_replay", "V3 preservation decision differs from replay"
        )
