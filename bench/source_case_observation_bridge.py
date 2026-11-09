"""Native observation qualification for the explicit structured-case interface.

Natural-language scenarios are deliberately not parsed by this interface.
Missing keys mean unknown; derived policy values/actions/results are not inputs.
Historical observation and release protocols are unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal

from app.dsl.ast import Expr, ExprOp
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_review_correction as correction

from bench import source_observation_contract as observations


def _probe_expression(
    predicate: native.Predicate,
    term: Expr,
    proof: Mapping[str, Any],
    *,
    preferred_value: object | None = None,
    use_witness_value: bool = False,
) -> Expr:
    if predicate.sort == "Bool":
        return term
    value = preferred_value
    if value is None and use_witness_value:
        for check in proof["solver_checks"]:
            if check.get("status") != "sat":
                continue
            witness = check.get("witness", {})
            if predicate.symbol_id in witness:
                value = witness[predicate.symbol_id]
                break
    if predicate.sort == "Int":
        if type(value) is not int:
            value = 0
        return Expr(op=ExprOp.EQ, left=term, right=Expr.integer(value))
    return Expr(op=ExprOp.EQ, left=term, right=Expr.rational(0, 1))


def _qualify_structured_case(
    source: native.Discovery,
    inventory: native.Inventory,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    verify_proof: Callable[[], None],
    protocol: str,
    review_digest_field: str,
    review_digest: str | None,
    extra_lineage: Mapping[str, object] | None = None,
    preferred_probe_values: Mapping[str, object] | None = None,
    use_witness_probe_values: bool = False,
) -> dict[str, Any]:
    facts = native.v2._strict_object(scenario_json, "structured scenario")
    facts = native.validate_observations(inventory, facts)
    if native.canonical_bytes(facts) != native.canonical_bytes(proof["observations"]):
        raise native.Error("observation_binding", "structured scenario differs from proved case")
    verify_proof()
    public = dict(
        id=case_id,
        policy_text=source.policy_text,
        question=source.target.output_description,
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
            "observation_binding", "native observation catalog lacks owned source context"
        )
    predicates = [p for p in inventory.predicates if p.semantic_kind == "observation"]
    preferred_probe_values = preferred_probe_values or {}
    checks = []
    uncertainties = []
    required = []
    ledger = []
    for predicate in predicates:
        pid = predicate.predicate_id
        term = Expr.ref(predicate.symbol_id)
        if pid in facts:
            value = facts[pid]
            assertion = Expr(
                op=ExprOp.EQ,
                left=term,
                right=Expr.boolean(value) if type(value) is bool else Expr.integer(value),
            )
            checks.append(
                dict(
                    check_id="given_" + pid,
                    expression=assertion.model_dump(mode="json"),
                    expectation="entailed",
                    predicate_ids=[pid],
                    source_quote_ids=scenario_ids,
                    interpretation="Exact structured input value.",
                )
            )
            ledger.append(
                dict(
                    origin="external_fact",
                    assertion=assertion.model_dump(mode="json"),
                    evidence=[dict(source="scenario", quote=public["scenario"])],
                    interpretation="Explicit structured case input.",
                )
            )
        else:
            probe = _probe_expression(
                predicate,
                term,
                proof,
                preferred_value=preferred_probe_values.get(pid),
                use_witness_value=use_witness_probe_values,
            )
            checks.append(
                dict(
                    check_id="unknown_" + pid,
                    expression=probe.model_dump(mode="json"),
                    expectation="undetermined",
                    predicate_ids=[pid],
                    source_quote_ids=scenario_ids,
                    interpretation="Omitted structured input remains unobserved.",
                )
            )
            required.append(
                dict(
                    check_id="missing_" + pid,
                    predicate_ids=[pid],
                    missingness="not_supplied",
                    source_quote_ids=scenario_ids,
                    interpretation="Omission is not a false value.",
                )
            )
            uncertainties.append(
                dict(
                    kind="primitive_fact",
                    uncertainty_id="missing_" + pid,
                    issue="Structured scenario omits this primitive observation.",
                    affected_symbol_ids=[predicate.symbol_id],
                    missingness="not_supplied",
                    context=[dict(source="scenario", quote=public["scenario"])],
                    policy_context=[dict(source="policy_text", quote=public["policy_text"])],
                )
            )
    draft = dict(
        predicates=[
            dict(
                predicate_id=p.predicate_id,
                symbol_id=p.symbol_id,
                role=p.role,
                sort=p.sort,
                interpretation=p.description,
                source_quote_ids=policy_ids,
            )
            for p in predicates
        ],
        observation_checks=checks,
        required_uncertainties=required,
        source_interpretation="Exact structured JSON observations; omitted primitives remain unknown. No natural-language extraction or policy-variable observations.",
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
    categorical = proof["mathematical_answer"] in {"yes", "no"}
    authorized = (
        proof["source_hypothesis_qualified"]
        and qualification["status"] == "qualified"
        and categorical
    )
    body = dict(
        protocol=protocol,
        input_contract="explicit_structured_observations_only",
        natural_language_grounding_authorized=False,
        source_target_sha256=source.target.target_sha256,
        source_target_binding_sha256=native.digest(source.target),
        observation_target=target,
        public=public,
        source_case_proof=proof,
        source_case_proof_sha256=proof["sha256"],
        **dict(extra_lineage or {}),
        **{review_digest_field: review_digest},
        observation_contract=contract,
        observation_qualification=qualification,
        observations=ledger,
        uncertainties=uncertainties,
        unresolved_gap_ids=proof["unresolved_gap_ids"],
        answer=proof["mathematical_answer"] if authorized else "abstain",
        release_authority=authorized,
        candidate_dispatch_authorized=False,
        semantic_truth_verified=False,
        qualification="Conditional decision for the reviewed frozen source hypothesis and exact structured inputs only; not certification of English meaning or physical-world truth.",
    )
    return {**body, "sha256": native.digest(body)}


def qualify_structured_case(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: cases.EffectEnvelope,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    raw_source_review: bytes | None = None,
) -> dict[str, Any]:
    """Release only a replayed categorical case under exact structured inputs."""
    preferred = {
        repair.month_support.month_predicate_id: 1
        for repair in child.repairs
        if repair.month_support is not None
    }
    return _qualify_structured_case(
        evidence.source,
        child.child_inventory,
        proof,
        scenario_json,
        case_id=case_id,
        quantifier=quantifier,
        verify_proof=lambda: cases.verify_case(
            evidence, child, envelope, proof, raw_review=raw_source_review
        ),
        protocol="structured-source-case-decision-v1",
        review_digest_field="raw_source_review_sha256",
        review_digest=None
        if raw_source_review is None
        else native.v2.bytes_digest(raw_source_review),
        preferred_probe_values=preferred,
        use_witness_probe_values=False,
    )


def qualify_reviewed_structured_case(
    context: cases.DirectReviewedSourceContext,
    envelope: cases.ReviewedEffectEnvelope,
    proof: dict[str, Any],
    scenario_json: bytes,
    *,
    case_id: str,
    quantifier: Literal["individual", "all", "any", "comparison"],
    raw_effect_review: bytes | None = None,
) -> dict[str, Any]:
    """Apply the same observation gate directly to a normally reviewed inventory."""
    inventory = cases.reviewed_inventory(context)
    return _qualify_structured_case(
        context.source,
        inventory,
        proof,
        scenario_json,
        case_id=case_id,
        quantifier=quantifier,
        verify_proof=lambda: cases.verify_reviewed_case(
            context, envelope, proof, raw_effect_review=raw_effect_review
        ),
        protocol=(
            "structured-source-case-decision-v4"
            if isinstance(context, cases.GuardedLoweredReviewedSourceContext)
            else (
                "structured-source-case-decision-v3"
                if isinstance(context, cases.LoweredReviewedSourceContext)
                else "structured-source-case-decision-v2"
            )
        ),
        review_digest_field="raw_effect_review_sha256",
        review_digest=None
        if raw_effect_review is None
        else native.v2.bytes_digest(raw_effect_review),
        extra_lineage={
            "source_context_sha256": cases.reviewed_context_sha256(context),
            "raw_source_review_sha256": native.v2.bytes_digest(context.raw_review_response),
        },
        use_witness_probe_values=True,
    )


def verify_decision(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: cases.EffectEnvelope,
    decision: dict[str, Any],
    *,
    raw_source_review: bytes | None = None,
) -> None:
    """Replay both native source-case and native observation qualifications."""
    if decision.get("sha256") != native.digest(
        {k: v for k, v in decision.items() if k != "sha256"}
    ):
        raise native.Error("decision_replay", "structured decision seal changed")
    public = decision["public"]
    # Recover the capsule's validated shape rather than guessing the quantifier.
    spec = observations.conditions.evaluation.verify_target(public, decision["observation_target"])
    quantifier = spec.identity.parts[0].quantifier
    replay = qualify_structured_case(
        evidence,
        child,
        envelope,
        decision["source_case_proof"],
        public["scenario"].encode("utf-8"),
        case_id=public["id"],
        quantifier=quantifier,
        raw_source_review=raw_source_review,
    )
    if replay != decision:
        raise native.Error(
            "decision_replay", "structured decision differs from native qualification replay"
        )


def verify_reviewed_decision(
    context: cases.DirectReviewedSourceContext,
    envelope: cases.ReviewedEffectEnvelope,
    decision: dict[str, Any],
    *,
    raw_effect_review: bytes | None = None,
) -> None:
    """Replay the direct reviewed-source proof and the same observation qualification."""
    if decision.get("sha256") != native.digest(
        {k: v for k, v in decision.items() if k != "sha256"}
    ):
        raise native.Error("decision_replay", "structured decision seal changed")
    public = decision["public"]
    spec = observations.conditions.evaluation.verify_target(public, decision["observation_target"])
    quantifier = spec.identity.parts[0].quantifier
    replay = qualify_reviewed_structured_case(
        context,
        envelope,
        decision["source_case_proof"],
        public["scenario"].encode("utf-8"),
        case_id=public["id"],
        quantifier=quantifier,
        raw_effect_review=raw_effect_review,
    )
    if replay != decision:
        raise native.Error(
            "decision_replay", "structured decision differs from reviewed qualification replay"
        )
