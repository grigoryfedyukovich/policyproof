"""V2 per-claim preservation review and negative-only primitive proofs.

Author IR and the native formula kernel remain V1 artifacts. This protocol never
synthesizes a V1 approval or adapts an earlier review response.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from functools import cache
from typing import Any, Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive
from app.translation import source_quantity_target as quantity
from app.translation.formula_models import FormulaReply

Context = primitive.Context
REVIEW_PROTOCOL = "source-primitive-preservation-review-v2"
CONTRACT = (
    "Independently review the ENTIRE frozen source and exact target, every measurement, "
    "unit and physical domain, and every nominated necessity. Check relevant omitted "
    "clauses even when author uncertainty is empty. A necessity means feasibility "
    "implies the bound. A weakening counterexample must permit feasibility TRUE while "
    "the bound is FALSE, as shown by the code-owned weakening_condition; satisfying "
    "the bound while still being ineligible is NOT a weakening counterexample. This "
    "negative-only theory never claims sufficiency. For EVERY author uncertainty/linked "
    "claim edge, independently justify cannot_weaken, may_weaken or unknown using the "
    "exact source, target, measurement and bound. Do not infer noninterference from an "
    "identifier, the word stricter, or generic monotonicity without source justification. "
    "Broader policy ambiguity may remain recorded if it cannot weaken the nominated "
    "necessity. Any possible weakening, exception, override, unsupported measurement, "
    "ambiguous quantity meaning or unexplained preservation uncertainty must produce "
    "an unknown/not_preserved assessment, may_weaken/unknown effect, or blocks_preservation "
    "finding; it cannot be hidden in a background_only finding. Measurement supported "
    "includes primitive observability, units and PHYSICAL domains, not policy limits. "
    "All claims must qualify; no subset selection or repair is allowed. Code computes "
    "qualification; do not supply an approval Boolean or global unresolved-state list. "
    "If quantity_target is None, preserve the ORIGINAL question and its ambiguity; "
    "do not silently infer an exact requested amount. A supplied quantity_target was "
    "bound to a NEW source/target before authoring and must be considered in full. "
    "No case observations or expected outcomes are supplied. This remains a fallible "
    "cited preservation hypothesis, not full policy completeness or positive authority."
)


class MeasurementAssessment(native.Record):
    measurement_id: str = Field(pattern=native.ID)
    status: Literal["supported", "unsupported", "unknown"]
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class ClaimAssessment(native.Record):
    claim_id: str = Field(pattern=native.ID)
    preservation: Literal["preserved", "not_preserved", "unknown"]
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class UncertaintyAssessment(native.Record):
    uncertainty_id: str = Field(pattern=native.ID)
    claim_id: str = Field(pattern=native.ID)
    effect: Literal["cannot_weaken", "may_weaken", "unknown"]
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    remaining_policy_ambiguity: str | None = Field(default=None, min_length=1)


class Finding(native.Record):
    finding_id: str = Field(pattern=native.ID)
    impact: Literal["blocks_preservation", "background_only"]
    claim_ids: tuple[str, ...] = ()
    measurement_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def owned(self) -> Finding:
        if not self.claim_ids and not self.measurement_ids:
            raise ValueError("preservation finding must name an affected claim or measurement")
        native.unique(list(self.claim_ids), "preservation finding claim")
        native.unique(list(self.measurement_ids), "preservation finding measurement")
        return self


class Review(native.Record):
    # Required explicitly: no old review can acquire V2 meaning via a default.
    protocol: Literal["source-primitive-preservation-review-v2"] = Field(...)
    request_sha256: str = Field(pattern=native.HASH)
    source_context_sha256: str = Field(pattern=native.HASH)
    freeze_sha256: str = Field(pattern=native.HASH)
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    measurement_assessments: tuple[MeasurementAssessment, ...] = Field(min_length=1)
    claim_assessments: tuple[ClaimAssessment, ...] = Field(min_length=1)
    uncertainty_assessments: tuple[UncertaintyAssessment, ...] = Field(...)
    findings: tuple[Finding, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> Review:
        native.unique(
            [a.measurement_id for a in self.measurement_assessments],
            "preservation measurement assessment",
        )
        native.unique([a.claim_id for a in self.claim_assessments], "preservation claim assessment")
        pairs = [(a.uncertainty_id, a.claim_id) for a in self.uncertainty_assessments]
        if len(pairs) != len(set(pairs)):
            raise ValueError("duplicate preservation uncertainty/claim edge")
        native.unique([f.finding_id for f in self.findings], "preservation finding")
        return self


class ClaimObligation(native.Record):
    claim_id: str = Field(pattern=native.ID)
    measurement_id: str = Field(pattern=native.ID)
    implication: Expr
    negated_consequent: Expr
    weakening_condition: Expr


def _obligations(freeze: primitive.AuthoringFreeze) -> tuple[ClaimObligation, ...]:
    result = []
    for binding in freeze.necessities:
        assertion = binding.assertion
        if (
            assertion.op != ExprOp.IMPLIES
            or assertion.antecedent is None
            or assertion.consequent is None
        ):
            raise native.Error("preservation_binding", "primitive necessity is not an implication")
        negated = Expr(op=ExprOp.NOT, arg=assertion.consequent)
        result.append(
            ClaimObligation(
                claim_id=binding.necessity.claim_id,
                measurement_id=binding.necessity.measurement_id,
                implication=assertion,
                negated_consequent=negated,
                weakening_condition=Expr(op=ExprOp.AND, args=(assertion.antecedent, negated)),
            )
        )
    return tuple(result)


@cache
def _review_schema() -> dict[str, Any]:
    """Return the immutable-by-contract V2 review schema without regenerating it."""
    return Review.model_json_schema()


class ReviewRequest(native.Record):
    protocol: Literal["source-primitive-preservation-request-v2"] = (
        "source-primitive-preservation-request-v2"
    )
    source_request_sha256: str = Field(pattern=native.HASH)
    source_context_sha256: str = Field(pattern=native.HASH)
    target: native.TargetBinding
    target_binding_sha256: str = Field(pattern=native.HASH)
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[native.v2.SourceCitation, ...] = Field(min_length=1)
    authoring_freeze: primitive.AuthoringFreeze
    raw_author_response_sha256: str = Field(pattern=native.HASH)
    claim_obligations: tuple[ClaimObligation, ...] = Field(min_length=1)
    quantity_target: quantity.QuantityTarget | None = None
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    review_schema: dict[str, Any]
    review_contract: str = CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        source = native.make_source_request(
            self.target,
            policy_text=self.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in self.citation_catalog],
        )
        freeze = self.authoring_freeze
        expected_context = native.digest(
            dict(
                source_request_sha256=source.request_sha256,
                authoring_request_sha256=freeze.authoring_request_sha256,
                raw_author_response_sha256=freeze.raw_response_sha256,
                freeze_sha256=freeze.freeze_sha256,
            )
        )
        if (
            source.request_sha256 != self.source_request_sha256
            or freeze.source_request_sha256 != source.request_sha256
            or self.source_context_sha256 != expected_context
            or self.source_sha256 != source.source_sha256
            or self.citation_catalog_sha256 != source.citation_catalog_sha256
            or self.target_binding_sha256 != native.digest(self.target)
            or freeze.target_sha256 != self.target.target_sha256
            or freeze.target_binding_sha256 != self.target_binding_sha256
            or self.raw_author_response_sha256 != freeze.raw_response_sha256
        ):
            raise ValueError("preservation source, target or author lineage changed")
        if self.claim_obligations != _obligations(freeze):
            raise ValueError("code-owned preservation obligations changed")
        expected_quantity = (
            None if self.quantity_target is None else self.quantity_target.binding_sha256
        )
        if self.quantity_target_sha256 != expected_quantity:
            raise ValueError("preservation quantity binding hash changed")
        if self.quantity_target is not None and (
            self.quantity_target.target != self.target
            or self.quantity_target.source_request_sha256 != source.request_sha256
            or self.quantity_target.source_sha256 != source.source_sha256
            or self.quantity_target.citation_catalog_sha256 != source.citation_catalog_sha256
        ):
            raise ValueError("preservation quantity binding belongs to another source/target")
        if self.review_schema != _review_schema() or self.review_contract != CONTRACT:
            raise ValueError("preservation review schema or contract changed")
        native.check_hash(self, "request_sha256")
        return self


def _quantity(context: Context, binding: quantity.QuantityTarget | None) -> str | None:
    primitive.verify_materialization(context)
    if binding is None:
        return None
    quantity.verify_binding(context, binding)
    return binding.binding_sha256


def make_review_request(
    context: Context, *, quantity_target: quantity.QuantityTarget | None = None
) -> ReviewRequest:
    quantity_hash = _quantity(context, quantity_target)
    return native.sealed(
        ReviewRequest,
        dict(
            protocol="source-primitive-preservation-request-v2",
            source_request_sha256=context.source.request_sha256,
            source_context_sha256=primitive.context_sha256(context),
            target=context.source.target.model_dump(mode="json"),
            target_binding_sha256=native.digest(context.source.target),
            source_sha256=context.source.source_sha256,
            citation_catalog_sha256=context.source.citation_catalog_sha256,
            policy_text=context.source.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in context.source.citation_catalog],
            authoring_freeze=context.freeze.model_dump(mode="json"),
            raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
            claim_obligations=[o.model_dump(mode="json") for o in _obligations(context.freeze)],
            quantity_target=None
            if quantity_target is None
            else quantity_target.model_dump(mode="json"),
            quantity_target_sha256=quantity_hash,
            review_schema=deepcopy(_review_schema()),
            review_contract=CONTRACT,
        ),
        "request_sha256",
    )


def _review(
    context: Context, raw_review: bytes, quantity_target: quantity.QuantityTarget | None
) -> Review:
    request = make_review_request(context, quantity_target=quantity_target)
    review = Review.model_validate(
        native.v2._strict_object(raw_review, "primitive preservation V2 first response")
    )
    if (
        review.request_sha256 != request.request_sha256
        or review.source_context_sha256 != request.source_context_sha256
        or review.freeze_sha256 != context.freeze.freeze_sha256
        or review.quantity_target_sha256 != request.quantity_target_sha256
    ):
        raise native.Error(
            "preservation_review_binding",
            "V2 preservation review belongs to another source/target/request",
        )
    measurements = {m.measurement.measurement_id for m in context.freeze.measurements}
    claims = {n.necessity.claim_id for n in context.freeze.necessities}
    edges = {(u.uncertainty_id, cid) for u in context.freeze.uncertainties for cid in u.claim_ids}
    if (
        {a.measurement_id for a in review.measurement_assessments} != measurements
        or {a.claim_id for a in review.claim_assessments} != claims
        or {(a.uncertainty_id, a.claim_id) for a in review.uncertainty_assessments} != edges
    ):
        raise native.Error(
            "preservation_review_coverage",
            "V2 review must cover every measurement, claim and exact author uncertainty/claim edge",
        )
    known = {q.citation_id for q in context.source.citation_catalog}
    assessments: tuple[MeasurementAssessment | ClaimAssessment | UncertaintyAssessment, ...] = (
        *review.measurement_assessments,
        *review.claim_assessments,
        *review.uncertainty_assessments,
    )
    for assessment in assessments:
        native.unique(list(assessment.source_quote_ids), "preservation assessment source quote")
        native.v2._check_quote_ids(assessment.source_quote_ids, known, "preservation assessment")
    for finding in review.findings:
        if not set(finding.claim_ids) <= claims or not set(finding.measurement_ids) <= measurements:
            raise native.Error(
                "preservation_review_binding",
                "preservation finding names a foreign claim/measurement",
            )
        native.unique(list(finding.source_quote_ids), "preservation finding source quote")
        native.v2._check_quote_ids(finding.source_quote_ids, known, "preservation finding")
    return review


def _blockers(review: Review) -> list[str]:
    blockers = [
        "measurement:" + a.measurement_id + ":" + a.status
        for a in review.measurement_assessments
        if a.status != "supported"
    ]
    blockers += [
        "claim:" + a.claim_id + ":" + a.preservation
        for a in review.claim_assessments
        if a.preservation != "preserved"
    ]
    blockers += [
        "uncertainty:" + a.uncertainty_id + ":" + a.claim_id + ":" + a.effect
        for a in review.uncertainty_assessments
        if a.effect != "cannot_weaken"
    ]
    blockers += [
        "finding:" + f.finding_id for f in review.findings if f.impact == "blocks_preservation"
    ]
    return blockers


def review_blockers(
    context: Context, raw_review: bytes, *, quantity_target: quantity.QuantityTarget | None = None
) -> list[str]:
    return _blockers(_review(context, raw_review, quantity_target))


def prove_case(
    context: Context,
    observations: Mapping[str, object],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int = 2000,
    quantity_target: quantity.QuantityTarget | None = None,
) -> dict[str, Any]:
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    request = make_review_request(context, quantity_target=quantity_target)
    review = None if raw_review is None else _review(context, raw_review, quantity_target)
    review_blocking = (
        ["fresh_primitive_preservation_v2_review_required"] if review is None else _blockers(review)
    )
    blockers = list(review_blocking)
    facts = primitive.validate_observations(context, observations)
    formula = primitive.compile_formula(context, facts)
    answer, checks = primitive._solve_formula(formula, timeout_ms)
    if answer == "yes":
        raise native.Error(
            "preservation_soundness", "primitive preservation cannot establish positive feasibility"
        )
    if answer == "inconsistent":
        blockers.append("inconsistent_primitive_observations")
    elif answer == "timeout":
        blockers.append("solver_unknown")
    body = dict(
        protocol="source-primitive-preservation-proof-v2",
        timeout_ms=timeout_ms,
        source_context_sha256=primitive.context_sha256(context),
        source_request_sha256=context.source.request_sha256,
        target_sha256=context.source.target.target_sha256,
        target_binding_sha256=native.digest(context.source.target),
        authoring_request_sha256=context.authoring_request.request_sha256,
        raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
        authoring_freeze_sha256=context.freeze.freeze_sha256,
        review_request_sha256=request.request_sha256,
        raw_review_sha256=None if raw_review is None else native.v2.bytes_digest(raw_review),
        review_sha256=None if review is None else native.digest(review),
        quantity_target=None
        if quantity_target is None
        else quantity_target.model_dump(mode="json"),
        quantity_target_sha256=request.quantity_target_sha256,
        measurement_ids=sorted(m.measurement.measurement_id for m in context.freeze.measurements),
        reviewed_claim_ids=sorted(n.necessity.claim_id for n in context.freeze.necessities),
        author_uncertainty_ids=sorted(u.uncertainty_id for u in context.freeze.uncertainties),
        author_uncertainty_edges=sorted(
            [u.uncertainty_id, cid] for u in context.freeze.uncertainties for cid in u.claim_ids
        ),
        all_claims_preserved=not review_blocking,
        review_qualification_blockers=review_blocking,
        theory="source_first_primitive_necessity_only",
        native_inventory_used=False,
        acquisition_graph_executed=False,
        positive_authority=False,
        formula_sha256=native.digest(formula),
        observations=facts,
        formula=formula.model_dump(mode="json"),
        mathematical_answer=answer,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        solver_checks=checks,
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification="Negative-only V2 preservation hypothesis over the weakened primitive theory. Broader policy ambiguity may remain only when all nominated necessities and domains are independently certified preserved. SAT models are not full-source witnesses.",
    )
    return {**body, "sha256": native.digest(body)}


def verify_case(
    context: Context,
    proof: Mapping[str, Any],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int | None = None,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("preservation_proof_replay", "V2 preservation proof hash changed")
    budget = proof.get("timeout_ms")
    if (
        type(budget) is not int
        or not 1 <= budget <= 60_000
        or (timeout_ms is not None and timeout_ms != budget)
    ):
        raise native.Error("preservation_proof_replay", "V2 preservation solver budget changed")
    replay = prove_case(
        context,
        proof["observations"],
        raw_review=raw_review,
        timeout_ms=budget,
        quantity_target=quantity_target,
    )
    if set(proof) != set(replay) or any(
        proof[k] != replay[k] for k in replay if k not in {"sha256", "solver_checks"}
    ):
        raise native.Error(
            "preservation_proof_replay", "V2 preservation proof differs from exact reconstruction"
        )
    if [(r["check"], r["status"]) for r in proof["solver_checks"]] != [
        (r["check"], r["status"]) for r in replay["solver_checks"]
    ]:
        raise native.Error(
            "preservation_proof_replay", "V2 preservation solver checks differ from replay"
        )
    primitive._verify_witnesses(proof, FormulaReply.model_validate(replay["formula"]))
