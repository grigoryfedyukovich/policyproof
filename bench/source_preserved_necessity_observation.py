"""Structured observations for negative-only preserved-necessity decisions."""

from __future__ import annotations

from typing import Any, Literal

from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v36 as guarded
from app.translation import source_preserved_necessity as necessity

from bench import source_case_observation_bridge as bridge


def qualify_structured_case(
    context: necessity.Context,
    envelope: necessity.Envelope,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    raw_review: bytes | None = None,
) -> dict[str, Any]:
    inventory = cases.reviewed_inventory(context)
    facts = native.v2._strict_object(scenario_json, "preserved necessity structured scenario")
    facts = native.validate_observations(inventory, facts)
    guarded.validate_quantity_observations(context.inventory_freeze, facts)
    result = bridge._qualify_structured_case(
        context.source,
        inventory,
        proof,
        scenario_json,
        case_id=case_id,
        quantifier=quantifier,
        verify_proof=lambda: necessity.verify_case(context, envelope, proof, raw_review=raw_review),
        protocol="structured-preserved-necessity-decision-v1",
        review_digest_field="raw_necessity_review_sha256",
        review_digest=None if raw_review is None else native.v2.bytes_digest(raw_review),
        extra_lineage=dict(
            source_context_sha256=envelope.source_context_sha256,
            raw_source_review_sha256=native.v2.bytes_digest(context.raw_review_response),
            necessity_envelope_sha256=envelope.envelope_sha256,
            necessity_review_request_sha256=necessity.make_review_request(
                context, envelope
            ).request_sha256,
            theory="weakened_preserved_necessity_theory_only",
            negative_only=True,
        ),
        use_witness_probe_values=True,
    )
    if result["answer"] == "yes" or (result["release_authority"] and result["answer"] != "no"):
        raise native.Error(
            "necessity_soundness", "positive preserved necessity release is forbidden"
        )
    body = {k: v for k, v in result.items() if k != "sha256"}
    body["qualification"] = (
        "Conditional NO only, from independently reviewed preserved necessities and exact structured inputs in a weakened theory. SAT models are not full-source witnesses; no English extraction or positive release is authorized."
    )
    return {**body, "sha256": native.digest(body)}


def verify_decision(
    context: necessity.Context,
    envelope: necessity.Envelope,
    decision: dict[str, Any],
    *,
    raw_review: bytes | None = None,
) -> None:
    if decision.get("sha256") != native.digest(
        {k: v for k, v in decision.items() if k != "sha256"}
    ):
        raise native.Error("necessity_decision_replay", "preserved necessity decision hash changed")
    public = decision["public"]
    spec = bridge.observations.conditions.evaluation.verify_target(
        public, decision["observation_target"]
    )
    replay = qualify_structured_case(
        context,
        envelope,
        decision["source_case_proof"],
        public["scenario"].encode("utf-8"),
        case_id=public["id"],
        quantifier=spec.identity.parts[0].quantifier,
        raw_review=raw_review,
    )
    if replay != decision:
        raise native.Error(
            "necessity_decision_replay",
            "preserved necessity decision differs from observation qualification replay",
        )
