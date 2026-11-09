"""Structured-observation release gate for V2 per-claim primitive preservation."""

from __future__ import annotations

from types import ModuleType
from typing import Any, Literal

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_quantity_target as quantity


def _observation_contract() -> ModuleType:
    # Keep source authoring/review importable without loading the solver stack.
    from bench import source_observation_contract

    return source_observation_contract


def _probe_value(measurement: primitive.PrimitiveMeasurement) -> int:
    if measurement.minimum is not None:
        return measurement.minimum
    if measurement.maximum is not None and measurement.maximum < 0:
        return measurement.maximum
    return 0


def qualify_structured_case(
    context: primitive.Context,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    raw_review: bytes | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    facts = native.v2._strict_object(scenario_json, "primitive necessity structured scenario")
    facts = primitive.validate_observations(context, facts)
    if native.canonical_bytes(facts) != native.canonical_bytes(proof["observations"]):
        raise native.Error(
            "primitive_observation_binding", "structured scenario differs from proved case"
        )
    preservation.verify_case(context, proof, raw_review=raw_review, quantity_target=quantity_target)

    observations = _observation_contract()
    public = dict(
        id=case_id,
        policy_text=context.source.policy_text,
        question=context.source.target.output_description,
        scenario=scenario_json.decode("utf-8"),
    )
    anchor = dict(source="question", quote=public["question"])
    target = observations.conditions.evaluation.seal_target(
        public,
        dict(
            identity=dict(
                actor="questioner",
                actor_anchors=[],
                composition="single",
                parts=[
                    dict(
                        part_id="answer",
                        action=anchor,
                        polarity="positive",
                        mode="available_route",
                        quantifier=quantifier,
                        scope=[anchor],
                        time=[],
                    )
                ],
            ),
            meaning=public["question"],
            actor_description="the questioner",
            scope_description=public["question"],
        ),
    )
    observation_source = observations.review.source_request(public, target)
    catalog = observation_source["citation_catalog"]
    scenario_ids = [q["citation_id"] for q in catalog if q["source"] == "scenario"]
    policy_ids = [q["citation_id"] for q in catalog if q["source"] == "policy_text"]
    if not scenario_ids or not policy_ids:
        raise native.Error(
            "primitive_observation_binding", "observation catalog lacks source context"
        )

    checks: list[dict[str, Any]] = []
    uncertainties: list[dict[str, Any]] = []
    required: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []
    predicates: list[dict[str, Any]] = []
    for binding in context.freeze.measurements:
        measurement = binding.measurement
        mid = measurement.measurement_id
        predicates.append(
            dict(
                predicate_id=mid,
                symbol_id=binding.symbol_id,
                role="fact",
                sort="Int",
                interpretation=f"{measurement.description} [{measurement.unit}]",
                source_quote_ids=policy_ids,
            )
        )
        term = Expr.ref(binding.symbol_id)
        if mid in facts:
            assertion = Expr(op=ExprOp.EQ, left=term, right=Expr.integer(facts[mid]))
            checks.append(
                dict(
                    check_id="given_" + mid,
                    expression=assertion.model_dump(mode="json"),
                    expectation="entailed",
                    predicate_ids=[mid],
                    source_quote_ids=scenario_ids,
                    interpretation="Exact structured primitive measurement.",
                )
            )
            ledger.append(
                dict(
                    origin="external_fact",
                    assertion=assertion.model_dump(mode="json"),
                    evidence=[dict(source="scenario", quote=public["scenario"])],
                    interpretation="Explicit structured primitive measurement.",
                )
            )
        else:
            probe = Expr(op=ExprOp.EQ, left=term, right=Expr.integer(_probe_value(measurement)))
            checks.append(
                dict(
                    check_id="unknown_" + mid,
                    expression=probe.model_dump(mode="json"),
                    expectation="undetermined",
                    predicate_ids=[mid],
                    source_quote_ids=scenario_ids,
                    interpretation="Omitted primitive measurement remains unassigned.",
                )
            )
            required.append(
                dict(
                    check_id="missing_" + mid,
                    predicate_ids=[mid],
                    missingness="not_supplied",
                    source_quote_ids=scenario_ids,
                    interpretation="Omission is unknown, not false or zero.",
                )
            )
            uncertainties.append(
                dict(
                    kind="primitive_fact",
                    uncertainty_id="missing_" + mid,
                    issue="Structured scenario omits this primitive measurement.",
                    affected_symbol_ids=[binding.symbol_id],
                    missingness="not_supplied",
                    context=[dict(source="scenario", quote=public["scenario"])],
                    policy_context=[dict(source="policy_text", quote=public["policy_text"])],
                )
            )

    draft = dict(
        predicates=predicates,
        observation_checks=checks,
        required_uncertainties=required,
        source_interpretation=(
            "Exact structured primitive measurements for the reviewed source-only necessity theory. "
            "Omitted measurements remain unknown; no natural-language extraction occurs."
        ),
    )
    formula = proof["formula"]
    contract = observations.seal_contract(public, target, formula, observation_source, draft)
    qualification = observations.qualify(
        public,
        target,
        formula,
        observation_source,
        contract,
        formula,
        ledger,
        uncertainties,
        timeout_ms=proof["timeout_ms"],
    )
    authorized = (
        proof["source_hypothesis_qualified"]
        and qualification["status"] == "qualified"
        and proof["mathematical_answer"] == "no"
    )
    body = dict(
        protocol="structured-source-primitive-preservation-decision-v2",
        input_contract="explicit_structured_primitive_measurements_only",
        natural_language_grounding_authorized=False,
        source_target_sha256=context.source.target.target_sha256,
        source_target_binding_sha256=native.digest(context.source.target),
        source_context_sha256=primitive.context_sha256(context),
        authoring_freeze_sha256=context.freeze.freeze_sha256,
        preservation_review_request_sha256=preservation.make_review_request(
            context, quantity_target=quantity_target
        ).request_sha256,
        quantity_target=None
        if quantity_target is None
        else quantity_target.model_dump(mode="json"),
        quantity_target_sha256=None if quantity_target is None else quantity_target.binding_sha256,
        raw_preservation_review_sha256=None
        if raw_review is None
        else native.v2.bytes_digest(raw_review),
        public=public,
        observation_target=target,
        primitive_preservation_proof=proof,
        primitive_preservation_proof_sha256=proof["sha256"],
        observation_contract=contract,
        observation_qualification=qualification,
        observations=ledger,
        uncertainties=uncertainties,
        theory="source_first_primitive_necessity_only",
        negative_only=True,
        answer="no" if authorized else "abstain",
        release_authority=authorized,
        candidate_dispatch_authorized=False,
        semantic_truth_verified=False,
        qualification=(
            "Conditional NO only, from independently reviewed V2 claim preservation "
            "and exact structured measurements. The full acquisition graph is not executed and "
            "positive release is forbidden."
        ),
    )
    return {**body, "sha256": native.digest(body)}


def verify_decision(
    context: primitive.Context,
    decision: dict[str, Any],
    *,
    raw_review: bytes | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if decision.get("sha256") != native.digest(
        {k: v for k, v in decision.items() if k != "sha256"}
    ):
        raise native.Error(
            "preservation_decision_replay", "V2 primitive preservation decision hash changed"
        )
    observations = _observation_contract()
    public = decision["public"]
    spec = observations.conditions.evaluation.verify_target(public, decision["observation_target"])
    replay = qualify_structured_case(
        context,
        decision["primitive_preservation_proof"],
        public["scenario"].encode("utf-8"),
        case_id=public["id"],
        quantifier=spec.identity.parts[0].quantifier,
        raw_review=raw_review,
        quantity_target=quantity_target,
    )
    if replay != decision:
        raise native.Error(
            "preservation_decision_replay", "V2 primitive preservation decision differs from replay"
        )
