"""Source-first primitive necessities for negative-only conditional proofs.

This protocol deliberately does not construct, validate, repair, or execute a
full acquisition inventory.  It binds one frozen source/target snapshot, lets an
author nominate directly cited primitive integer necessities, requires an
independent whole-source preservation review, and then proves only negative
consequences in that weakened theory.  Existing V3.3--V3.6 source protocols are
unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend_scoped as native
from app.translation.formula_models import Citation, FormulaReply, FormulaRule, FormulaSymbol

PROTOCOL: Literal["source-primitive-necessity-v1"] = "source-primitive-necessity-v1"
AUTHOR_CONTRACT = (
    "Author only directly stated primitive integer necessities for this exact source and "
    "feasible-acquisition target. Each necessity means: if the code-owned target feasibility "
    "proposition is true, the cited primitive integer bound is true. Do not author eligibility, "
    "permission, route, action, result, grant, feasibility, or output identities. Do not infer a "
    "primitive bound by projecting a derived policy formula. State quantity meaning, units, "
    "physical domains, citations, and every exception/override/uncertainty that could affect a "
    "necessity. Age and count measurements require physical minimum 0; total party size "
    "requires physical minimum 1. Policy eligibility limits belong in necessities, not physical "
    "domains. No case facts or expected answers are provided."
)
REVIEW_CONTRACT = (
    "Independently review the complete frozen source, exact target, every proposed primitive "
    "measurement/domain, every necessity, and every author uncertainty. Approve only if each "
    "nominated necessity and physical domain survives every source-consistent unresolved "
    "completion for this exact target. Possible exceptions, overrides, omitted relevant clauses, "
    "ambiguous quantity meaning, changed units, or uncertain preservation must remain unresolved "
    "or produce a finding and block release. Approval certifies only these primitive necessities; "
    "it does not certify acquisition sufficiency, eligibility, a grant, or any positive answer. "
    "No case observations or expected answers are supplied."
)


class PrimitiveMeasurement(native.Record):
    measurement_id: str = Field(pattern=native.ID)
    quantity_role: Literal["total_party_size", "age_years", "count", "other_integer"]
    unit: str = Field(min_length=1)
    description: str = Field(min_length=1)
    minimum: StrictInt | None = None
    maximum: StrictInt | None = None
    source_quote_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def physical_domain(self) -> PrimitiveMeasurement:
        if self.minimum is None and self.maximum is None:
            raise ValueError("primitive measurement needs an explicit physical domain bound")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("primitive measurement minimum exceeds maximum")
        if self.quantity_role == "total_party_size" and self.minimum != 1:
            raise ValueError("total party size must explicitly bind the physical minimum 1")
        if self.quantity_role in {"age_years", "count"} and self.minimum != 0:
            raise ValueError("age and count domains must explicitly bind the physical minimum 0")
        return self


class PrimitiveNecessity(native.Record):
    claim_id: str = Field(pattern=native.ID)
    measurement_id: str = Field(pattern=native.ID)
    operator: Literal["le", "lt", "ge", "gt"]
    bound: StrictInt
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    unconditional: Literal[True] = True


class AuthorUncertainty(native.Record):
    uncertainty_id: str = Field(pattern=native.ID)
    claim_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class AuthorResponse(native.Record):
    protocol: Literal["source-primitive-necessity-author-v1"] = (
        "source-primitive-necessity-author-v1"
    )
    request_sha256: str = Field(pattern=native.HASH)
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    measurements: tuple[PrimitiveMeasurement, ...] = Field(min_length=1)
    necessities: tuple[PrimitiveNecessity, ...] = Field(min_length=1)
    uncertainties: tuple[AuthorUncertainty, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> AuthorResponse:
        native.unique([m.measurement_id for m in self.measurements], "primitive measurement")
        native.unique([n.claim_id for n in self.necessities], "primitive necessity")
        native.unique([u.uncertainty_id for u in self.uncertainties], "primitive uncertainty")
        measurements = {m.measurement_id for m in self.measurements}
        claims = {n.claim_id for n in self.necessities}
        if any(n.measurement_id not in measurements for n in self.necessities):
            raise ValueError("primitive necessity names an undeclared measurement")
        used = {n.measurement_id for n in self.necessities}
        if used != measurements:
            raise ValueError("every primitive measurement must be used by a necessity")
        for uncertainty in self.uncertainties:
            native.unique(list(uncertainty.claim_ids), "primitive uncertainty claim")
            if not set(uncertainty.claim_ids) <= claims:
                raise ValueError("primitive uncertainty names an unknown necessity")
        return self


class AuthoringRequest(native.Record):
    protocol: Literal["source-primitive-necessity-v1"] = PROTOCOL
    phase: Literal["primitive_necessity_authoring"] = "primitive_necessity_authoring"
    source_request_sha256: str = Field(pattern=native.HASH)
    target: native.TargetBinding
    target_sha256: str = Field(pattern=native.HASH)
    target_binding_sha256: str = Field(pattern=native.HASH)
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[native.v2.SourceCitation, ...] = Field(min_length=1)
    response_schema: dict[str, Any]
    author_contract: str = AUTHOR_CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> AuthoringRequest:
        source = native.make_source_request(
            self.target,
            policy_text=self.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in self.citation_catalog],
        )
        if self.source_request_sha256 != source.request_sha256:
            raise ValueError("primitive authoring source request changed")
        if self.target_sha256 != self.target.target_sha256:
            raise ValueError("primitive authoring target changed")
        if self.target_binding_sha256 != native.digest(self.target):
            raise ValueError("primitive authoring target binding changed")
        if self.source_sha256 != source.source_sha256:
            raise ValueError("primitive authoring source bytes changed")
        if self.citation_catalog_sha256 != source.citation_catalog_sha256:
            raise ValueError("primitive authoring citation catalog changed")
        if self.response_schema != AuthorResponse.model_json_schema():
            raise ValueError("primitive author response schema changed")
        if self.author_contract != AUTHOR_CONTRACT:
            raise ValueError("primitive author contract changed")
        native.check_hash(self, "request_sha256")
        return self


class MeasurementBinding(native.Record):
    measurement: PrimitiveMeasurement
    symbol_id: str = Field(pattern=native.ID)


class NecessityBinding(native.Record):
    necessity: PrimitiveNecessity
    measurement_symbol_id: str = Field(pattern=native.ID)
    assertion: Expr


class AuthoringFreeze(native.Record):
    protocol: Literal["source-primitive-necessity-v1"] = PROTOCOL
    phase: Literal["primitive_necessity_freeze"] = "primitive_necessity_freeze"
    source_request_sha256: str = Field(pattern=native.HASH)
    authoring_request_sha256: str = Field(pattern=native.HASH)
    raw_response_sha256: str = Field(pattern=native.HASH)
    author_response_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    target_binding_sha256: str = Field(pattern=native.HASH)
    feasibility_symbol_id: str = Field(pattern=native.ID)
    measurements: tuple[MeasurementBinding, ...] = Field(min_length=1)
    necessities: tuple[NecessityBinding, ...] = Field(min_length=1)
    uncertainties: tuple[AuthorUncertainty, ...] = ()
    freeze_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> AuthoringFreeze:
        native.unique([m.measurement.measurement_id for m in self.measurements], "measurement")
        native.unique([m.symbol_id for m in self.measurements], "measurement symbol")
        native.unique([n.necessity.claim_id for n in self.necessities], "necessity")
        native.check_hash(self, "freeze_sha256")
        return self


class ReviewFinding(native.Record):
    finding_id: str = Field(pattern=native.ID)
    kind: Literal[
        "exception_or_override",
        "quantity_meaning",
        "citation_error",
        "source_omission",
        "target_scope",
        "unconditionality",
        "other",
    ]
    claim_ids: tuple[str, ...] = ()
    measurement_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class Review(native.Record):
    protocol: Literal["source-primitive-necessity-review-v1"] = (
        "source-primitive-necessity-review-v1"
    )
    request_sha256: str = Field(pattern=native.HASH)
    freeze_sha256: str = Field(pattern=native.HASH)
    reviewed_claim_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_measurement_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_uncertainty_ids: tuple[str, ...] = ()
    unresolved_uncertainty_ids: tuple[str, ...] = ()
    approved: StrictBool
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    findings: tuple[ReviewFinding, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def consistency(self) -> Review:
        native.unique(list(self.reviewed_claim_ids), "reviewed primitive claim")
        native.unique(list(self.reviewed_measurement_ids), "reviewed primitive measurement")
        native.unique(list(self.reviewed_uncertainty_ids), "reviewed primitive uncertainty")
        native.unique(list(self.unresolved_uncertainty_ids), "unresolved primitive uncertainty")
        native.unique(list(self.source_quote_ids), "primitive review source quote")
        native.unique([f.finding_id for f in self.findings], "primitive review finding")
        if not set(self.unresolved_uncertainty_ids) <= set(self.reviewed_uncertainty_ids):
            raise ValueError("unresolved primitive uncertainty was not reviewed")
        if self.approved and (self.findings or self.unresolved_uncertainty_ids):
            raise ValueError("approved primitive review cannot retain findings or uncertainty")
        return self


class ReviewRequest(native.Record):
    protocol: Literal["source-primitive-necessity-v1"] = PROTOCOL
    phase: Literal["primitive_necessity_review"] = "primitive_necessity_review"
    source_request_sha256: str = Field(pattern=native.HASH)
    target: native.TargetBinding
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[native.v2.SourceCitation, ...] = Field(min_length=1)
    source_context_sha256: str = Field(pattern=native.HASH)
    authoring_freeze: AuthoringFreeze
    raw_author_response_sha256: str = Field(pattern=native.HASH)
    review_schema: dict[str, Any]
    review_contract: str = REVIEW_CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        source = native.make_source_request(
            self.target,
            policy_text=self.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in self.citation_catalog],
        )
        if source.request_sha256 != self.source_request_sha256:
            raise ValueError("primitive review source request changed")
        if self.source_request_sha256 != self.authoring_freeze.source_request_sha256:
            raise ValueError("primitive review source and freeze differ")
        if self.source_sha256 != source.source_sha256:
            raise ValueError("primitive review source bytes changed")
        if self.citation_catalog_sha256 != source.citation_catalog_sha256:
            raise ValueError("primitive review citation catalog changed")
        if self.raw_author_response_sha256 != self.authoring_freeze.raw_response_sha256:
            raise ValueError("primitive review raw response binding changed")
        if self.review_schema != Review.model_json_schema():
            raise ValueError("primitive review schema changed")
        if self.review_contract != REVIEW_CONTRACT:
            raise ValueError("primitive review contract changed")
        native.check_hash(self, "request_sha256")
        return self


@dataclass(frozen=True)
class Context:
    source: native.Discovery
    authoring_request: AuthoringRequest
    raw_author_response: bytes
    freeze: AuthoringFreeze


def _measurement_symbol(measurement_id: str) -> str:
    return "spn_obs_" + measurement_id


def _feasibility_symbol(source: native.Discovery) -> str:
    return "spn_feasible_" + source.target.target_sha256[:12]


def _comparison(operator: str, symbol_id: str, bound: int) -> Expr:
    operations = {
        "le": ExprOp.LE,
        "lt": ExprOp.LT,
        "ge": ExprOp.GE,
        "gt": ExprOp.GT,
    }
    return Expr(op=operations[operator], left=Expr.ref(symbol_id), right=Expr.integer(bound))


def make_authoring_request(source: native.Discovery) -> AuthoringRequest:
    source = native.Discovery.model_validate(source.model_dump(mode="json"))
    if source.target.question_kind != "feasible_acquisition":
        raise native.Error(
            "primitive_target", "primitive necessity supports feasible-acquisition targets only"
        )
    if source.target.output_symbol_id == _feasibility_symbol(source):
        raise native.Error(
            "primitive_identity", "target output collides with code-owned feasibility"
        )
    return native.sealed(
        AuthoringRequest,
        dict(
            protocol=PROTOCOL,
            phase="primitive_necessity_authoring",
            source_request_sha256=source.request_sha256,
            target=source.target.model_dump(mode="json"),
            target_sha256=source.target.target_sha256,
            target_binding_sha256=native.digest(source.target),
            source_sha256=source.source_sha256,
            citation_catalog_sha256=source.citation_catalog_sha256,
            policy_text=source.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
            response_schema=AuthorResponse.model_json_schema(),
            author_contract=AUTHOR_CONTRACT,
        ),
        "request_sha256",
    )


def _validate_response(
    source: native.Discovery, request: AuthoringRequest, response: AuthorResponse
) -> None:
    if request != make_authoring_request(source):
        raise native.Error("primitive_binding", "primitive authoring request is not exact replay")
    if (
        response.request_sha256 != request.request_sha256
        or response.source_request_sha256 != source.request_sha256
        or response.target_sha256 != source.target.target_sha256
        or response.citation_catalog_sha256 != source.citation_catalog_sha256
    ):
        raise native.Error(
            "primitive_binding", "primitive author response belongs to another source"
        )
    known_quotes = {q.citation_id for q in source.citation_catalog}
    reserved = {source.target.output_symbol_id, _feasibility_symbol(source)}
    claim_ids = {c.claim_id for c in response.necessities}
    for measurement in response.measurements:
        if (
            measurement.measurement_id in reserved
            or _measurement_symbol(measurement.measurement_id) in reserved
        ):
            raise native.Error(
                "primitive_identity", "primitive measurement collides with a code-owned identity"
            )
        native.v2._check_quote_ids(
            measurement.source_quote_ids,
            known_quotes,
            "primitive measurement " + measurement.measurement_id,
        )
    for claim in response.necessities:
        native.v2._check_quote_ids(
            claim.source_quote_ids, known_quotes, "primitive necessity " + claim.claim_id
        )
    for uncertainty in response.uncertainties:
        if not set(uncertainty.claim_ids) <= claim_ids:
            raise native.Error(
                "primitive_uncertainty", "primitive uncertainty names an unknown claim"
            )
        native.v2._check_quote_ids(
            uncertainty.source_quote_ids,
            known_quotes,
            "primitive uncertainty " + uncertainty.uncertainty_id,
        )


def materialize_authoring_reply(
    source: native.Discovery, request: AuthoringRequest, raw_response: bytes
) -> AuthoringFreeze:
    raw = native.v2._strict_object(raw_response, "primitive necessity author first response")
    response = AuthorResponse.model_validate(raw)
    _validate_response(source, request, response)
    feasibility = _feasibility_symbol(source)
    measurements = tuple(
        MeasurementBinding(measurement=m, symbol_id=_measurement_symbol(m.measurement_id))
        for m in response.measurements
    )
    symbol_by_measurement = {m.measurement.measurement_id: m.symbol_id for m in measurements}
    necessities = tuple(
        NecessityBinding(
            necessity=n,
            measurement_symbol_id=symbol_by_measurement[n.measurement_id],
            assertion=Expr(
                op=ExprOp.IMPLIES,
                antecedent=Expr.ref(feasibility),
                consequent=_comparison(
                    n.operator, symbol_by_measurement[n.measurement_id], n.bound
                ),
            ),
        )
        for n in response.necessities
    )
    body = dict(
        protocol=PROTOCOL,
        phase="primitive_necessity_freeze",
        source_request_sha256=source.request_sha256,
        authoring_request_sha256=request.request_sha256,
        raw_response_sha256=native.v2.bytes_digest(raw_response),
        author_response_sha256=native.digest(response),
        target_sha256=source.target.target_sha256,
        target_binding_sha256=native.digest(source.target),
        feasibility_symbol_id=feasibility,
        measurements=[m.model_dump(mode="json") for m in measurements],
        necessities=[n.model_dump(mode="json") for n in necessities],
        uncertainties=[u.model_dump(mode="json") for u in response.uncertainties],
    )
    return native.sealed(AuthoringFreeze, body, "freeze_sha256")


def verify_materialization(context: Context) -> None:
    source = native.Discovery.model_validate(context.source.model_dump(mode="json"))
    request = AuthoringRequest.model_validate(context.authoring_request.model_dump(mode="json"))
    freeze = AuthoringFreeze.model_validate(context.freeze.model_dump(mode="json"))
    replay = materialize_authoring_reply(source, request, context.raw_author_response)
    if replay != freeze:
        raise native.Error(
            "primitive_replay", "primitive authoring freeze differs from exact raw replay"
        )


def context_sha256(context: Context) -> str:
    verify_materialization(context)
    return native.digest(
        dict(
            source_request_sha256=context.source.request_sha256,
            authoring_request_sha256=context.authoring_request.request_sha256,
            raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
            freeze_sha256=context.freeze.freeze_sha256,
        )
    )


def make_review_request(context: Context) -> ReviewRequest:
    verify_materialization(context)
    return native.sealed(
        ReviewRequest,
        dict(
            protocol=PROTOCOL,
            phase="primitive_necessity_review",
            source_request_sha256=context.source.request_sha256,
            target=context.source.target.model_dump(mode="json"),
            source_sha256=context.source.source_sha256,
            citation_catalog_sha256=context.source.citation_catalog_sha256,
            policy_text=context.source.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in context.source.citation_catalog],
            source_context_sha256=context_sha256(context),
            authoring_freeze=context.freeze.model_dump(mode="json"),
            raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
            review_schema=Review.model_json_schema(),
            review_contract=REVIEW_CONTRACT,
        ),
        "request_sha256",
    )


def review_blockers(context: Context, raw_review: bytes) -> list[str]:
    request = make_review_request(context)
    review = Review.model_validate(
        native.v2._strict_object(raw_review, "primitive necessity review first response")
    )
    if (
        review.request_sha256 != request.request_sha256
        or review.freeze_sha256 != context.freeze.freeze_sha256
    ):
        raise native.Error(
            "primitive_review_binding", "primitive review belongs to another context"
        )
    claims = {n.necessity.claim_id for n in context.freeze.necessities}
    measurements = {m.measurement.measurement_id for m in context.freeze.measurements}
    uncertainties = {u.uncertainty_id for u in context.freeze.uncertainties}
    if (
        set(review.reviewed_claim_ids) != claims
        or set(review.reviewed_measurement_ids) != measurements
    ):
        raise native.Error(
            "primitive_review_coverage", "primitive review must cover every claim and measurement"
        )
    if set(review.reviewed_uncertainty_ids) != uncertainties:
        raise native.Error(
            "primitive_review_coverage", "primitive review must cover every author uncertainty"
        )
    known_quotes = {q.citation_id for q in context.source.citation_catalog}
    native.v2._check_quote_ids(review.source_quote_ids, known_quotes, "primitive review approval")
    for finding in review.findings:
        native.unique(list(finding.claim_ids), "primitive review finding claim")
        native.unique(list(finding.measurement_ids), "primitive review finding measurement")
        if not set(finding.claim_ids) <= claims or not set(finding.measurement_ids) <= measurements:
            raise native.Error(
                "primitive_review_binding", "primitive review finding names an unknown identity"
            )
        native.v2._check_quote_ids(
            finding.source_quote_ids, known_quotes, "primitive review finding"
        )
    blockers: list[str] = []
    if not review.approved:
        blockers.append("primitive_necessity_review_declined")
    if review.findings:
        blockers.append("primitive_necessity_review_findings")
    if review.unresolved_uncertainty_ids:
        blockers.append("primitive_necessity_review_unresolved")
    return blockers


def validate_observations(context: Context, observations: Mapping[str, object]) -> dict[str, int]:
    verify_materialization(context)
    measurements = {
        m.measurement.measurement_id: m.measurement for m in context.freeze.measurements
    }
    checked: dict[str, int] = {}
    for measurement_id, value in observations.items():
        measurement = measurements.get(measurement_id)
        if measurement is None:
            raise native.Error(
                "primitive_observation_role", "only declared primitive measurements may be supplied"
            )
        if type(value) is not int:
            raise native.Error(
                "primitive_observation_type", "primitive measurements require strict integer values"
            )
        assert isinstance(value, int)
        if measurement.minimum is not None and value < measurement.minimum:
            raise native.Error(
                "primitive_observation_domain",
                f"{measurement_id} is below reviewed physical minimum {measurement.minimum}",
            )
        if measurement.maximum is not None and value > measurement.maximum:
            raise native.Error(
                "primitive_observation_domain",
                f"{measurement_id} exceeds reviewed physical maximum {measurement.maximum}",
            )
        checked[measurement_id] = value
    return checked


def _evidence(context: Context, ids: tuple[str, ...]) -> tuple[Citation, ...]:
    catalog = {q.citation_id: q for q in context.source.citation_catalog}
    return tuple(
        Citation(start=catalog[q].start, end=catalog[q].end, quote=catalog[q].quote) for q in ids
    )


def compile_formula(context: Context, observations: Mapping[str, object]) -> FormulaReply:
    verify_materialization(context)
    facts = validate_observations(context, observations)
    measurement_by_id = {m.measurement.measurement_id: m for m in context.freeze.measurements}
    declarations = [
        FormulaSymbol(
            symbol_id=m.symbol_id,
            sort="Int",
            role="fact",
            description=f"{m.measurement.description} [{m.measurement.unit}]",
        )
        for m in context.freeze.measurements
    ]
    declarations.extend(
        [
            FormulaSymbol(
                symbol_id=context.freeze.feasibility_symbol_id,
                sort="Bool",
                role="derived",
                description="Code-owned feasibility proposition for the exact frozen target.",
            ),
            FormulaSymbol(
                symbol_id=context.source.target.output_symbol_id,
                sort="Bool",
                role="decision",
                description=context.source.target.output_description,
            ),
        ]
    )
    rules: list[FormulaRule] = []
    for binding in context.freeze.measurements:
        measurement = binding.measurement
        evidence = _evidence(context, measurement.source_quote_ids)
        if measurement.minimum is not None:
            rules.append(
                FormulaRule(
                    rule_id="spn_domain_min_" + measurement.measurement_id,
                    assertion=Expr(
                        op=ExprOp.GE,
                        left=Expr.ref(binding.symbol_id),
                        right=Expr.integer(measurement.minimum),
                    ),
                    evidence=evidence,
                )
            )
        if measurement.maximum is not None:
            rules.append(
                FormulaRule(
                    rule_id="spn_domain_max_" + measurement.measurement_id,
                    assertion=Expr(
                        op=ExprOp.LE,
                        left=Expr.ref(binding.symbol_id),
                        right=Expr.integer(measurement.maximum),
                    ),
                    evidence=evidence,
                )
            )
    for necessity_binding in context.freeze.necessities:
        rules.append(
            FormulaRule(
                rule_id="spn_necessity_" + necessity_binding.necessity.claim_id,
                assertion=necessity_binding.assertion,
                evidence=_evidence(context, necessity_binding.necessity.source_quote_ids),
            )
        )
    rules.append(
        FormulaRule(
            rule_id="spn_target_binding",
            assertion=Expr(
                op=ExprOp.EQ,
                left=context.source.target.query,
                right=Expr.ref(context.freeze.feasibility_symbol_id),
            ),
        )
    )
    premise = Expr(
        op=ExprOp.AND,
        args=tuple(
            Expr(
                op=ExprOp.EQ,
                left=Expr.ref(measurement_by_id[mid].symbol_id),
                right=Expr.integer(value),
            )
            for mid, value in sorted(facts.items())
        ),
    )
    return native.v2.validate_neutral_formula_skeleton(
        dict(
            declarations=[d.model_dump(mode="json") for d in declarations],
            rules=[r.model_dump(mode="json") for r in rules],
            premise=premise.model_dump(mode="json"),
            query=context.source.target.query.model_dump(mode="json"),
            outputs=[context.source.target.output_symbol_id],
            interpretation=(
                "Source-first primitive-necessity theory only. The full acquisition graph, "
                "eligibility, routes, grants, actions, results, and all nonreviewed source rules "
                "are intentionally absent. SAT models are weakened-theory witnesses only."
            ),
            uncertainties=[u.reason for u in context.freeze.uncertainties],
        )
    )


def _solve_formula(formula: FormulaReply, timeout_ms: int) -> tuple[str, list[dict[str, Any]]]:
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    formula = native.v2.validate_neutral_formula_skeleton(formula.model_dump(mode="json"))
    import z3

    from app.compiler.evaluator import evaluate, validate_assignment
    from app.compiler.z3_compiler import compile_expr, compile_policy, decode_model
    from app.dsl.ast import PolicyModule, Rule, Sort, SortKind, SymbolDecl

    module = PolicyModule(
        module_id="source_primitive_necessity",
        declarations=tuple(
            SymbolDecl(
                symbol_id=d.symbol_id,
                name=d.symbol_id,
                sort=Sort(kind=SortKind(d.sort)),
                description=d.description,
            )
            for d in formula.declarations
        ),
        rules=tuple(
            Rule(rule_id=r.rule_id, name=r.rule_id, assertion=r.assertion) for r in formula.rules
        ),
    )
    compiled = compile_policy(module)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(
        *compiled.all_constraints,
        *compiled.activations.values(),
        compile_expr(formula.premise, compiled.context),
    )
    query = compile_expr(formula.query, compiled.context)

    def probe(label: str, term: Any) -> dict[str, Any]:
        solver.push()
        solver.add(term)
        status = solver.check()
        record: dict[str, Any] = dict(check=label, status=str(status))
        if status == z3.sat:
            assignment = decode_model(compiled, solver.model())
            if validate_assignment(module, assignment) or not evaluate(formula.premise, assignment):
                raise native.Error(
                    "primitive_witness", "native evaluator rejected source-only witness"
                )
            if label in {"positive", "negative"} and bool(evaluate(formula.query, assignment)) != (
                label == "positive"
            ):
                raise native.Error(
                    "primitive_witness", "source-only witness has wrong query polarity"
                )
            record["witness"] = {
                k: str(v) if not isinstance(v, (bool, int)) else v for k, v in assignment.items()
            }
            record["witness_validated"] = True
        solver.pop()
        return record

    checks = [
        probe("nonempty", z3.BoolVal(True)),
        probe("positive", query),
        probe("negative", z3.Not(query)),
    ]
    statuses = {c["check"]: c["status"] for c in checks}
    answer = "unknown"
    if statuses["nonempty"] == "unsat":
        answer = "inconsistent"
    elif "unknown" in statuses.values():
        answer = "timeout"
    elif statuses["positive"] == "unsat":
        answer = "no"
    elif statuses["negative"] == "unsat":
        answer = "yes"
    return answer, checks


def prove_case(
    context: Context,
    observations: Mapping[str, object],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int = 2000,
) -> dict[str, Any]:
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    request = make_review_request(context)
    blockers = (
        ["fresh_primitive_necessity_review_required"]
        if raw_review is None
        else review_blockers(context, raw_review)
    )
    facts = validate_observations(context, observations)
    formula = compile_formula(context, facts)
    mathematical_answer, checks = _solve_formula(formula, timeout_ms)
    if mathematical_answer == "yes":
        raise native.Error(
            "primitive_soundness",
            "a primitive necessity theory must never establish positive feasibility",
        )
    if mathematical_answer == "inconsistent":
        blockers.append("inconsistent_primitive_observations")
    elif mathematical_answer == "timeout":
        blockers.append("solver_unknown")
    body = dict(
        protocol="source-primitive-necessity-proof-v1",
        timeout_ms=timeout_ms,
        source_context_sha256=context_sha256(context),
        source_request_sha256=context.source.request_sha256,
        target_sha256=context.source.target.target_sha256,
        target_binding_sha256=native.digest(context.source.target),
        authoring_request_sha256=context.authoring_request.request_sha256,
        raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
        authoring_freeze_sha256=context.freeze.freeze_sha256,
        review_request_sha256=request.request_sha256,
        raw_review_sha256=None if raw_review is None else native.v2.bytes_digest(raw_review),
        measurement_ids=sorted(m.measurement.measurement_id for m in context.freeze.measurements),
        reviewed_claim_ids=sorted(n.necessity.claim_id for n in context.freeze.necessities),
        author_uncertainty_ids=sorted(u.uncertainty_id for u in context.freeze.uncertainties),
        theory="source_first_primitive_necessity_only",
        native_inventory_used=False,
        acquisition_graph_executed=False,
        positive_authority=False,
        formula_sha256=native.digest(formula),
        observations=facts,
        formula=formula.model_dump(mode="json"),
        mathematical_answer=mathematical_answer,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        solver_checks=checks,
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification=(
            "Negative-only source-first proof over independently reviewed primitive necessities. "
            "The full acquisition graph is absent; SAT models are weakened-theory witnesses and "
            "cannot authorize a positive answer."
        ),
    )
    return {**body, "sha256": native.digest(body)}


def _verify_witnesses(proof: Mapping[str, Any], formula: FormulaReply) -> None:
    from app.compiler.evaluator import evaluate

    sorts = {d.symbol_id: d.sort for d in formula.declarations}
    for record in proof["solver_checks"]:
        if record["status"] != "sat":
            if "witness" in record or "witness_validated" in record:
                raise native.Error(
                    "primitive_witness", "non-SAT primitive check cannot carry witness"
                )
            continue
        if record.get("witness_validated") is not True:
            raise native.Error("primitive_witness", "SAT primitive check lacks validated witness")
        values = dict(record.get("witness", {}))
        if set(values) != set(sorts):
            raise native.Error("primitive_witness", "primitive witness declaration set changed")
        for symbol_id, sort in sorts.items():
            value = values[symbol_id]
            if sort == "Bool" and type(value) is not bool:
                raise native.Error("primitive_witness", "primitive witness Bool type changed")
            if sort == "Int" and type(value) is not int:
                raise native.Error("primitive_witness", "primitive witness Int type changed")
            if sort == "Real":
                if not isinstance(value, str):
                    raise native.Error(
                        "primitive_witness", "primitive witness Real must be rational string"
                    )
                values[symbol_id] = Fraction(value)
        if not evaluate(formula.premise, values) or not all(
            evaluate(rule.assertion, values) for rule in formula.rules
        ):
            raise native.Error("primitive_witness", "primitive witness violates formula")
        label = record["check"]
        if label in {"positive", "negative"} and bool(evaluate(formula.query, values)) != (
            label == "positive"
        ):
            raise native.Error("primitive_witness", "primitive witness has wrong query polarity")


def verify_case(
    context: Context,
    proof: Mapping[str, Any],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("primitive_proof_replay", "primitive necessity proof hash changed")
    budget = proof.get("timeout_ms")
    if (
        type(budget) is not int
        or not 1 <= budget <= 60_000
        or (timeout_ms is not None and timeout_ms != budget)
    ):
        raise native.Error("primitive_proof_replay", "primitive necessity solver budget changed")
    replay = prove_case(context, proof["observations"], raw_review=raw_review, timeout_ms=budget)
    if set(proof) != set(replay):
        raise native.Error("primitive_proof_replay", "primitive necessity proof fields changed")
    ignored = {"sha256", "solver_checks"}
    if any(proof[k] != replay[k] for k in replay if k not in ignored):
        raise native.Error(
            "primitive_proof_replay", "primitive necessity proof differs from exact replay"
        )
    if [(r["check"], r["status"]) for r in proof["solver_checks"]] != [
        (r["check"], r["status"]) for r in replay["solver_checks"]
    ]:
        raise native.Error("primitive_proof_replay", "primitive solver checks differ from replay")
    formula = FormulaReply.model_validate(replay["formula"])
    _verify_witnesses(proof, formula)
