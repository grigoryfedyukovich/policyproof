"""Case-specific native proofs under an explicitly reviewed source-effect envelope.

No candidate-authored rules are accepted. Proofs are conditional on the cited
source hypothesis and explicit primitive case inputs. They do not certify
English observation grounding and never grant answer-release authority.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, StrictBool, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring
from app.translation import source_frontend_scoped_v35 as lowered_authoring
from app.translation import source_frontend_scoped_v36 as guarded_authoring
from app.translation import source_review_correction as correction
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol


class GapEffect(native.Record):
    gap_id: str = Field(pattern=native.ID)
    effect_class: Literal["unknown", "possible_override", "value_only"]
    unresolved_predicate_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    basis: str = Field(min_length=1)


class EffectEnvelope(native.Record):
    protocol: Literal["source-case-effect-envelope-v1"] = "source-case-effect-envelope-v1"
    source_request_sha256: str = Field(pattern=native.HASH)
    correction_sha256: str = Field(pattern=native.HASH)
    inventory_sha256: str = Field(pattern=native.HASH)
    effects: tuple[GapEffect, ...]
    envelope_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> EffectEnvelope:
        native.unique([e.gap_id for e in self.effects], "gap effect")
        native.check_hash(self, "envelope_sha256")
        return self


class EffectFinding(native.Record):
    gap_id: str = Field(pattern=native.ID)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class EffectReview(native.Record):
    envelope_sha256: str = Field(pattern=native.HASH)
    reviewed_gap_ids: tuple[str, ...]
    approved: StrictBool
    findings: tuple[EffectFinding, ...] = ()
    interpretation: str = Field(min_length=1)


class CombinedReview(native.Record):
    request_sha256: str = Field(pattern=native.HASH)
    source_review: native.Review
    effect_review: EffectReview


class CaseReviewRequest(native.Record):
    protocol: Literal["source-correction-case-review-v1"] = "source-correction-case-review-v1"
    native_source_review_request: native.ReviewRequest
    effect_envelope: EffectEnvelope
    review_schema: dict[str, Any]
    review_contract: Literal[
        "Review source classification and every effect restriction independently. Value-only means all possible values of named policy variables with all other cited source clauses retained; it never follows from a stage label. Unknown effects and possible overrides remain blocking."
    ]
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> CaseReviewRequest:
        if self.review_schema != CombinedReview.model_json_schema():
            raise ValueError("combined review schema changed")
        native.check_hash(self, "request_sha256")
        return self


@dataclass(frozen=True)
class ReviewedSourceContext:
    """Normally reviewed V3.4 inventory lineage for direct case proofs."""

    source: native.Discovery
    authoring_request: authoring.AuthoringRequest
    raw_author_response: bytes
    inventory_freeze: authoring.InventoryFreeze
    review_request: native.ReviewRequest
    raw_review_response: bytes


@dataclass(frozen=True)
class LoweredReviewedSourceContext:
    """Normally reviewed V3.5 lowered inventory lineage for direct case proofs."""

    source: native.Discovery
    authoring_request: lowered_authoring.AuthoringRequest
    raw_author_response: bytes
    inventory_freeze: lowered_authoring.LoweringFreeze
    review_request: lowered_authoring.ReviewRequest
    raw_review_response: bytes


@dataclass(frozen=True)
class GuardedLoweredReviewedSourceContext:
    """Reviewed V3.6 guarded-route lowering lineage for direct case proofs."""

    source: native.Discovery
    authoring_request: guarded_authoring.AuthoringRequest
    raw_author_response: bytes
    inventory_freeze: guarded_authoring.LoweringFreeze
    review_request: guarded_authoring.ReviewRequest
    raw_review_response: bytes


type DirectReviewedSourceContext = (
    ReviewedSourceContext | LoweredReviewedSourceContext | GuardedLoweredReviewedSourceContext
)


def reviewed_inventory(context: DirectReviewedSourceContext) -> native.Inventory:
    return context.inventory_freeze.native_inventory


def _native_review_request(context: DirectReviewedSourceContext) -> native.ReviewRequest:
    if isinstance(context, (LoweredReviewedSourceContext, GuardedLoweredReviewedSourceContext)):
        return context.review_request.native_review_request
    return context.review_request


class ReviewedEffectEnvelope(native.Record):
    protocol: Literal["source-case-effect-envelope-v2"] = "source-case-effect-envelope-v2"
    source_context_sha256: str = Field(pattern=native.HASH)
    source_request_sha256: str = Field(pattern=native.HASH)
    inventory_sha256: str = Field(pattern=native.HASH)
    effects: tuple[GapEffect, ...]
    envelope_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewedEffectEnvelope:
        native.unique([e.gap_id for e in self.effects], "gap effect")
        native.check_hash(self, "envelope_sha256")
        return self


class ReviewedEffectReview(native.Record):
    request_sha256: str = Field(pattern=native.HASH)
    effect_review: EffectReview


class ReviewedEffectReviewRequest(native.Record):
    protocol: Literal["source-case-effect-review-v1"] = "source-case-effect-review-v1"
    source_context_sha256: str = Field(pattern=native.HASH)
    native_source_review_request: native.ReviewRequest
    effect_envelope: ReviewedEffectEnvelope
    review_schema: dict[str, Any]
    review_contract: Literal[
        "Review every effect restriction independently. Value-only means all possible values of named policy variables with all other cited source clauses retained; it never follows from a stage label. Unknown effects and possible overrides remain blocking."
    ]
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewedEffectReviewRequest:
        if self.review_schema != ReviewedEffectReview.model_json_schema():
            raise ValueError("effect review schema changed")
        native.check_hash(self, "request_sha256")
        return self


class LoweredEffectReviewRequest(native.Record):
    protocol: Literal["source-case-effect-review-v2"] = "source-case-effect-review-v2"
    source_context_sha256: str = Field(pattern=native.HASH)
    native_source_review_request: native.ReviewRequest
    lowered_source_review_request: lowered_authoring.ReviewRequest
    effect_envelope: ReviewedEffectEnvelope
    review_schema: dict[str, Any]
    review_contract: str = Field(min_length=1)
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> LoweredEffectReviewRequest:
        if self.review_schema != ReviewedEffectReview.model_json_schema():
            raise ValueError("effect review schema changed")
        if (
            self.native_source_review_request
            != self.lowered_source_review_request.native_review_request
        ):
            raise ValueError("effect source evidence differs from lowering lineage")
        native.check_hash(self, "request_sha256")
        return self


class GuardedLoweredEffectReviewRequest(native.Record):
    protocol: Literal["source-case-effect-review-v3"] = "source-case-effect-review-v3"
    source_context_sha256: str = Field(pattern=native.HASH)
    native_source_review_request: native.ReviewRequest
    guarded_source_review_request: guarded_authoring.ReviewRequest
    effect_envelope: ReviewedEffectEnvelope
    review_schema: dict[str, Any]
    review_contract: str = Field(min_length=1)
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> GuardedLoweredEffectReviewRequest:
        if self.review_schema != ReviewedEffectReview.model_json_schema():
            raise ValueError("effect review schema changed")
        if (
            self.native_source_review_request
            != self.guarded_source_review_request.native_review_request
        ):
            raise ValueError("effect source evidence differs from guarded lowering lineage")
        native.check_hash(self, "request_sha256")
        return self


def _validated_effects(
    inventory: native.Inventory, effects: tuple[GapEffect, ...]
) -> tuple[GapEffect, ...]:
    effects = tuple(GapEffect.model_validate(e.model_dump(mode="json")) for e in effects)
    gaps = {g.gap_id: g for g in inventory.gaps}
    predicates = {p.predicate_id: p for p in inventory.predicates}
    native.unique([e.gap_id for e in effects], "gap effect")
    if {e.gap_id for e in effects} != set(gaps):
        raise native.Error("effect_coverage", "every source gap needs an explicit effect entry")
    for effect in effects:
        gap = gaps[effect.gap_id]
        native.unique(list(effect.unresolved_predicate_ids), "unresolved effect predicate")
        if not set(effect.source_quote_ids) <= set(gap.source_quote_ids):
            raise native.Error(
                "effect_citation", "restriction must retain the gap's owned source citations"
            )
        if effect.effect_class == "value_only":
            if not effect.unresolved_predicate_ids or not set(
                effect.unresolved_predicate_ids
            ) <= set(gap.predicate_ids):
                raise native.Error(
                    "effect_binding", "value-only effects need explicit affected policy variables"
                )
            if any(
                predicates[pid].semantic_kind != "derived" or predicates[pid].sort != "Bool"
                for pid in effect.unresolved_predicate_ids
            ):
                raise native.Error(
                    "effect_role",
                    "unresolved policy values must be derived Boolean state, not observations",
                )
        elif effect.unresolved_predicate_ids:
            raise native.Error(
                "effect_binding", "unknown/override effects cannot smuggle a value-only bound"
            )
    return effects


def _effect_review_blockers(
    source: native.Discovery,
    effects: tuple[GapEffect, ...],
    envelope_sha256: str,
    effect_review: EffectReview,
) -> list[str]:
    if effect_review.envelope_sha256 != envelope_sha256:
        raise native.Error("case_review_binding", "effect review belongs to another envelope")
    ids = [e.gap_id for e in effects]
    native.unique(list(effect_review.reviewed_gap_ids), "reviewed effect gap")
    if set(effect_review.reviewed_gap_ids) != set(ids):
        raise native.Error("effect_coverage", "review must explicitly cover every gap restriction")
    for finding in effect_review.findings:
        if finding.gap_id not in ids:
            raise native.Error("effect_binding", "effect finding names an unknown issue")
        native.v2._check_quote_ids(
            finding.source_quote_ids,
            {q.citation_id for q in source.citation_catalog},
            "effect finding",
        )
    blockers = []
    if not effect_review.approved or effect_review.findings:
        blockers.append("effect_review_findings")
    if any(e.effect_class != "value_only" for e in effects):
        blockers.append("unbounded_source_effect")
    return blockers


def verify_reviewed_context(context: DirectReviewedSourceContext) -> native.Review:
    """Replay ordinary reviewed authoring, including versioned lowering lineages."""
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        guarded_expected = guarded_authoring.make_review_request(
            context.source,
            context.inventory_freeze,
            authoring_request=context.authoring_request,
            raw_response=context.raw_author_response,
        )
        if guarded_expected != context.review_request:
            raise native.Error(
                "case_source_binding", "guarded source review request is not exact replay"
            )
        return guarded_authoring.verify_review(
            context.source, context.review_request, context.raw_review_response
        )
    if isinstance(context, LoweredReviewedSourceContext):
        lowered_expected = lowered_authoring.make_review_request(
            context.source,
            context.inventory_freeze,
            authoring_request=context.authoring_request,
            raw_response=context.raw_author_response,
        )
        if lowered_expected != context.review_request:
            raise native.Error(
                "case_source_binding", "lowered source review request is not exact replay"
            )
        return lowered_authoring.verify_review(
            context.source, context.review_request, context.raw_review_response
        )

    expected = authoring.make_review_request(
        context.source,
        context.inventory_freeze,
        authoring_request=context.authoring_request,
        raw_response=context.raw_author_response,
    )
    if expected != context.review_request:
        raise native.Error("case_source_binding", "reviewed source request is not exact replay")
    review = native.Review.model_validate(
        native.v2._strict_object(context.raw_review_response, "reviewed source inventory")
    )
    native.prepare_vocabulary(
        context.source.target,
        context.source,
        context.inventory_freeze.native_inventory,
        context.review_request,
        review,
    )
    return review


def reviewed_context_sha256(context: DirectReviewedSourceContext) -> str:
    review = verify_reviewed_context(context)
    if isinstance(context, ReviewedSourceContext):
        # V3.4 context identity is frozen for exact historical V2 proof replay.
        return native.digest(
            dict(
                protocol="source-case-reviewed-context-v1",
                source_request_sha256=context.source.request_sha256,
                authoring_request_sha256=context.authoring_request.request_sha256,
                raw_author_sha256=native.v2.bytes_digest(context.raw_author_response),
                inventory_freeze_sha256=context.inventory_freeze.freeze_sha256,
                inventory_sha256=context.inventory_freeze.native_inventory_sha256,
                review_request_sha256=context.review_request.request_sha256,
                raw_review_sha256=native.v2.bytes_digest(context.raw_review_response),
                source_review_sha256=native.digest(review),
            )
        )
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        return native.digest(
            dict(
                protocol="source-case-reviewed-context-v3",
                source_request_sha256=context.source.request_sha256,
                authoring_request_sha256=context.authoring_request.request_sha256,
                raw_author_sha256=native.v2.bytes_digest(context.raw_author_response),
                lowering_freeze_sha256=context.inventory_freeze.freeze_sha256,
                inventory_sha256=context.inventory_freeze.native_inventory_sha256,
                guarded_review_request_sha256=context.review_request.request_sha256,
                native_review_request_sha256=context.review_request.native_review_request.request_sha256,
                raw_review_sha256=native.v2.bytes_digest(context.raw_review_response),
                source_review_sha256=native.digest(review),
            )
        )
    return native.digest(
        dict(
            protocol="source-case-reviewed-context-v2",
            source_request_sha256=context.source.request_sha256,
            authoring_request_sha256=context.authoring_request.request_sha256,
            raw_author_sha256=native.v2.bytes_digest(context.raw_author_response),
            lowering_freeze_sha256=context.inventory_freeze.freeze_sha256,
            inventory_sha256=context.inventory_freeze.native_inventory_sha256,
            lowered_review_request_sha256=context.review_request.request_sha256,
            native_review_request_sha256=context.review_request.native_review_request.request_sha256,
            raw_review_sha256=native.v2.bytes_digest(context.raw_review_response),
            source_review_sha256=native.digest(review),
        )
    )


def make_reviewed_envelope(
    context: DirectReviewedSourceContext, effects: tuple[GapEffect, ...] = ()
) -> ReviewedEffectEnvelope:
    context_sha256 = reviewed_context_sha256(context)
    inventory = reviewed_inventory(context)
    effects = _validated_effects(inventory, effects)
    return native.sealed(
        ReviewedEffectEnvelope,
        dict(
            protocol="source-case-effect-envelope-v2",
            source_context_sha256=context_sha256,
            source_request_sha256=context.source.request_sha256,
            inventory_sha256=context.inventory_freeze.native_inventory_sha256,
            effects=[e.model_dump(mode="json") for e in effects],
        ),
        "envelope_sha256",
    )


def make_reviewed_effect_review_request(
    context: DirectReviewedSourceContext, envelope: ReviewedEffectEnvelope
) -> ReviewedEffectReviewRequest | LoweredEffectReviewRequest | GuardedLoweredEffectReviewRequest:
    if envelope != make_reviewed_envelope(context, envelope.effects):
        raise native.Error("effect_binding", "reviewed effect envelope is not exact replay")
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        return native.sealed(
            GuardedLoweredEffectReviewRequest,
            dict(
                protocol="source-case-effect-review-v3",
                source_context_sha256=reviewed_context_sha256(context),
                native_source_review_request=context.review_request.native_review_request.model_dump(
                    mode="json"
                ),
                guarded_source_review_request=context.review_request.model_dump(mode="json"),
                effect_envelope=envelope.model_dump(mode="json"),
                review_schema=ReviewedEffectReview.model_json_schema(),
                review_contract="Review every effect restriction against the complete source, frozen guarded-route lowering, quantity domains and original gap lineage. Value-only requires all named policy values with all retained source clauses; compiler-normalized requirements and neutral anchors add no permission.",
            ),
            "request_sha256",
        )
    if isinstance(context, LoweredReviewedSourceContext):
        return native.sealed(
            LoweredEffectReviewRequest,
            dict(
                protocol="source-case-effect-review-v2",
                source_context_sha256=reviewed_context_sha256(context),
                native_source_review_request=context.review_request.native_review_request.model_dump(
                    mode="json"
                ),
                lowered_source_review_request=context.review_request.model_dump(mode="json"),
                effect_envelope=envelope.model_dump(mode="json"),
                review_schema=ReviewedEffectReview.model_json_schema(),
                review_contract="Review every effect restriction against the complete source, original/lowered lineage and quantity domains. Value-only requires all named policy values with all retained source clauses; unknown effects and possible overrides remain blocking.",
            ),
            "request_sha256",
        )
    return native.sealed(
        ReviewedEffectReviewRequest,
        dict(
            protocol="source-case-effect-review-v1",
            source_context_sha256=reviewed_context_sha256(context),
            native_source_review_request=_native_review_request(context).model_dump(mode="json"),
            effect_envelope=envelope.model_dump(mode="json"),
            review_schema=ReviewedEffectReview.model_json_schema(),
            review_contract="Review every effect restriction independently. Value-only means all possible values of named policy variables with all other cited source clauses retained; it never follows from a stage label. Unknown effects and possible overrides remain blocking.",
        ),
        "request_sha256",
    )


def reviewed_effect_blockers(
    context: DirectReviewedSourceContext,
    envelope: ReviewedEffectEnvelope,
    request: ReviewedEffectReviewRequest
    | LoweredEffectReviewRequest
    | GuardedLoweredEffectReviewRequest,
    raw_review: bytes,
) -> list[str]:
    if request != make_reviewed_effect_review_request(context, envelope):
        raise native.Error("case_review_binding", "effect review request changed")
    review = ReviewedEffectReview.model_validate(
        native.v2._strict_object(raw_review, "source/case effect review")
    )
    if review.request_sha256 != request.request_sha256:
        raise native.Error("case_review_binding", "effect review belongs to another request")
    return _effect_review_blockers(
        context.source, envelope.effects, envelope.envelope_sha256, review.effect_review
    )


def make_envelope(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    effects: tuple[GapEffect, ...],
) -> EffectEnvelope:
    correction.verify_correction(evidence, child)
    effects = _validated_effects(child.child_inventory, effects)
    return native.sealed(
        EffectEnvelope,
        dict(
            protocol="source-case-effect-envelope-v1",
            source_request_sha256=evidence.source.request_sha256,
            correction_sha256=child.correction_sha256,
            inventory_sha256=child.child_inventory_sha256,
            effects=[e.model_dump(mode="json") for e in effects],
        ),
        "envelope_sha256",
    )


def make_review_request(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: EffectEnvelope,
) -> CaseReviewRequest:
    if envelope != make_envelope(evidence, child, envelope.effects):
        raise native.Error("effect_binding", "effect envelope is not exact replay")
    return native.sealed(
        CaseReviewRequest,
        dict(
            protocol="source-correction-case-review-v1",
            native_source_review_request=correction.make_review_request(evidence, child).model_dump(
                mode="json"
            ),
            effect_envelope=envelope.model_dump(mode="json"),
            review_schema=CombinedReview.model_json_schema(),
            review_contract="Review source classification and every effect restriction independently. Value-only means all possible values of named policy variables with all other cited source clauses retained; it never follows from a stage label. Unknown effects and possible overrides remain blocking.",
        ),
        "request_sha256",
    )


def review_blockers(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: EffectEnvelope,
    request: CaseReviewRequest,
    raw_review: bytes,
) -> list[str]:
    if request != make_review_request(evidence, child, envelope):
        raise native.Error("case_review_binding", "combined review request changed")
    review = CombinedReview.model_validate(
        native.v2._strict_object(raw_review, "source/case review")
    )
    if (
        review.request_sha256 != request.request_sha256
        or review.effect_review.envelope_sha256 != envelope.envelope_sha256
    ):
        raise native.Error(
            "case_review_binding", "review belongs to a different source/effect envelope"
        )
    blockers = []
    try:
        native.prepare_vocabulary(
            evidence.source.target,
            evidence.source,
            child.child_inventory,
            request.native_source_review_request,
            review.source_review,
        )
    except native.Error as error:
        if error.code != "review_findings":
            raise
        blockers.append("source_review_findings")
    blockers.extend(
        _effect_review_blockers(
            evidence.source, envelope.effects, envelope.envelope_sha256, review.effect_review
        )
    )
    return blockers


def _duplicate_complete_grant(
    requirement: native.Requirement,
    inventory: native.Inventory,
    original_conditions: Mapping[str, Expr] | None = None,
    moved_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = (),
) -> bool:
    """Recognize a source implication redundant with one complete enabling relation."""
    if (
        requirement.kind not in {"prerequisite", "constraint", "alternative", "definition"}
        or requirement.exception_links
        or requirement.applies_when.kind != "unconditional"
        or requirement.assertion.op != ExprOp.IMPLIES
        or requirement.assertion.antecedent is None
        or requirement.assertion.consequent is None
        or requirement.assertion.consequent.op != ExprOp.REF
    ):
        return False
    for relation in inventory.acquisition_relations:
        feasible = next(
            p.symbol_id
            for p in inventory.predicates
            if p.predicate_id == relation.feasibility_predicate_id
        )
        if (
            relation.direction == "enables"
            and relation.scope == requirement.scope
            and requirement.requirement_id in relation.requirement_ids
            and requirement.assertion.consequent.symbol_id == feasible
            and requirement.assertion.antecedent
            in (
                relation.condition,
                (original_conditions or {}).get(relation.relation_id, relation.condition),
            )
        ):
            return True
    predicates = {p.predicate_id: p for p in inventory.predicates}
    for moved_relation in moved_relations:
        feasible = predicates[moved_relation.feasibility_predicate_id].symbol_id
        if (
            moved_relation.direction == "enables"
            and moved_relation.scope == requirement.scope
            and requirement.requirement_id in moved_relation.requirement_ids
            and requirement.assertion.consequent.symbol_id == feasible
            and requirement.assertion.antecedent == moved_relation.condition
        ):
            return True
    return False


def compile_case_formula(
    source: native.Discovery,
    inventory: native.Inventory,
    observations: Mapping[str, object],
    *,
    extra_rules: tuple[FormulaRule, ...] = (),
    allow_duplicate_complete_grants: bool = False,
    duplicate_grant_original_conditions: Mapping[str, Expr] | None = None,
    duplicate_grant_moved_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = (),
) -> FormulaReply:
    """Use only frozen source assertions and native acquisition/domain rules."""
    native.validate_parent(source, inventory)
    if source.target.question_kind != "feasible_acquisition":
        raise native.Error(
            "case_target", "case proof currently supports feasible acquisition targets"
        )
    facts = native.validate_observations(inventory, observations)
    scope = native.project_scope(source.target, inventory)
    rules = list(native.compile_mandatory_rules(source.target, inventory))
    rules.extend(extra_rules)
    for requirement in inventory.requirements:
        if requirement.requirement_id not in scope.operative_requirement_ids:
            continue
        if allow_duplicate_complete_grants and _duplicate_complete_grant(
            requirement,
            inventory,
            duplicate_grant_original_conditions,
            duplicate_grant_moved_relations,
        ):
            # The native enabling rule already existentially projects the same complete plan.
            continue
        if requirement.exception_links or requirement.kind == "exception":
            raise native.Error(
                "case_fragment", "exception modification needs a separately qualified compiler"
            )
        if requirement.assertion.op not in {ExprOp.IMPLIES, ExprOp.EQ}:
            raise native.Error("case_fragment", "bare criteria are not global source assertions")
        assertion = requirement.assertion
        if requirement.applies_when.kind == "conditional":
            assertion = Expr(
                op=ExprOp.IMPLIES,
                antecedent=requirement.applies_when.expression,
                consequent=assertion,
            )
        rules.append(
            FormulaRule(
                rule_id="source_requirement_" + requirement.requirement_id, assertion=assertion
            )
        )
    by_id = {p.predicate_id: p for p in inventory.predicates}
    premise = Expr(
        op=ExprOp.AND,
        args=tuple(
            Expr(
                op=ExprOp.EQ,
                left=Expr.ref(by_id[pid].symbol_id),
                right=Expr.boolean(value) if type(value) is bool else Expr.integer(value),
            )
            for pid, value in sorted(facts.items())
        ),
    )
    declarations = [
        FormulaSymbol(symbol_id=p.symbol_id, sort=p.sort, role=p.role, description=p.description)
        for p in inventory.predicates
    ]
    declarations.append(
        FormulaSymbol(
            symbol_id=source.target.output_symbol_id,
            sort="Bool",
            role="decision",
            description=source.target.output_description,
        )
    )
    return native.v2.validate_neutral_formula_skeleton(
        dict(
            declarations=[d.model_dump(mode="json") for d in declarations],
            rules=[r.model_dump(mode="json") for r in rules],
            premise=premise.model_dump(mode="json"),
            query=source.target.query.model_dump(mode="json"),
            outputs=[source.target.output_symbol_id],
            interpretation="Conditional case proof from frozen source hypotheses and explicit structured observations.",
        )
    )


def _validate_reviewed_case_fragment(
    source: native.Discovery,
    inventory: native.Inventory,
    *,
    allow_duplicate_complete_grants: bool = False,
    duplicate_grant_original_conditions: Mapping[str, Expr] | None = None,
    duplicate_grant_moved_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = (),
) -> None:
    """Reject criteria/global-fact and incomplete action-plan interpretations.

    Native vocabulary review admits more source shapes than this case compiler
    supports. In particular, a prerequisite is not an observed true proposition,
    and action projection is sound only for complete relation conditions.
    """
    scope = native.project_scope(source.target, inventory)
    requirements = [
        r for r in inventory.requirements if r.requirement_id in scope.operative_requirement_ids
    ]
    actions = {p.symbol_id for p in inventory.predicates if p.semantic_kind == "action"}
    results = {p.symbol_id for p in inventory.predicates if p.semantic_kind == "result"}
    derived = {
        p.symbol_id
        for p in inventory.predicates
        if p.semantic_kind == "derived" and p.sort == "Bool"
    }

    def result_postcondition(assertion: Expr) -> bool:
        return (
            assertion.op == ExprOp.IMPLIES
            and assertion.antecedent is not None
            and assertion.antecedent.op == ExprOp.REF
            and assertion.antecedent.symbol_id in results
            and assertion.consequent is not None
            and not (native.v2.refs(assertion.consequent) & results)
        )

    for requirement in requirements:
        assertion = requirement.assertion
        duplicate_grant = allow_duplicate_complete_grants and _duplicate_complete_grant(
            requirement,
            inventory,
            duplicate_grant_original_conditions,
            duplicate_grant_moved_relations,
        )
        symbols = native.v2.refs(assertion)
        if (
            symbols & (actions | results)
            and not result_postcondition(assertion)
            and not duplicate_grant
        ):
            raise native.Error(
                "case_fragment",
                "action constraints must be included in complete acquisition relation conditions; only realized-result postconditions may remain separate",
            )
        if duplicate_grant:
            continue
        if assertion.op == ExprOp.EQ:
            heads = (assertion.left, assertion.right)
            if requirement.kind != "definition" or not any(
                head is not None and head.op == ExprOp.REF and head.symbol_id in derived
                for head in heads
            ):
                raise native.Error(
                    "case_fragment",
                    "equality must define derived policy state, not assert a criterion as fact",
                )
        if requirement.kind == "prerequisite":
            antecedent = assertion.antecedent if assertion.op == ExprOp.IMPLIES else None
            terms = (
                antecedent.args
                if antecedent is not None and antecedent.op == ExprOp.AND
                else (antecedent,)
            )
            if not any(
                term is not None and term.op == ExprOp.REF and term.symbol_id in (derived | results)
                for term in terms
            ):
                raise native.Error(
                    "case_fragment",
                    "prerequisites need an explicit derived/result antecedent; bare or unconditional criteria are not facts",
                )


def _solve_case(
    source: native.Discovery,
    inventory: native.Inventory,
    effects: tuple[GapEffect, ...],
    observations: Mapping[str, object],
    blockers: list[str],
    timeout_ms: int,
    *,
    extra_rules: tuple[FormulaRule, ...] = (),
    allow_duplicate_complete_grants: bool = False,
    duplicate_grant_original_conditions: Mapping[str, Expr] | None = None,
    duplicate_grant_moved_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = (),
    precompiled_formula: FormulaReply | None = None,
) -> dict[str, Any]:
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    blockers = list(blockers)
    if precompiled_formula is None:
        formula = compile_case_formula(
            source,
            inventory,
            observations,
            extra_rules=extra_rules,
            allow_duplicate_complete_grants=allow_duplicate_complete_grants,
            duplicate_grant_original_conditions=duplicate_grant_original_conditions,
            duplicate_grant_moved_relations=duplicate_grant_moved_relations,
        )
    else:
        # Only separately replayed source-proof modes supply a precompiled
        # theory. Ordinary case entry points never accept this parameter.
        if (
            extra_rules
            or allow_duplicate_complete_grants
            or duplicate_grant_original_conditions
            or duplicate_grant_moved_relations
        ):
            raise native.Error(
                "case_theory", "precompiled and full-source compilation cannot be combined"
            )
        native.validate_parent(source, inventory)
        facts = native.validate_observations(inventory, observations)
        formula = native.v2.validate_neutral_formula_skeleton(
            precompiled_formula.model_dump(mode="json")
        )
        by_id = {p.predicate_id: p for p in inventory.predicates}
        premise = Expr(
            op=ExprOp.AND,
            args=tuple(
                Expr(
                    op=ExprOp.EQ,
                    left=Expr.ref(by_id[pid].symbol_id),
                    right=Expr.boolean(value) if type(value) is bool else Expr.integer(value),
                )
                for pid, value in sorted(facts.items())
            ),
        )
        if formula.premise != premise:
            raise native.Error(
                "case_observation_binding", "precompiled premise differs from explicit observations"
            )
        if formula.query != source.target.query or formula.outputs != (
            source.target.output_symbol_id,
        ):
            raise native.Error("case_target", "precompiled theory changes the fixed target")
        expected: dict[str, tuple[str, str]] = {
            p.symbol_id: (p.sort, p.role) for p in inventory.predicates
        }
        expected[source.target.output_symbol_id] = ("Bool", "decision")
        if {d.symbol_id: (d.sort, d.role) for d in formula.declarations} != expected:
            raise native.Error(
                "case_vocabulary", "precompiled theory changes the frozen declarations"
            )
    # Lazy native imports keep source authoring/review/schema construction solver-free.
    import z3

    from app.compiler.evaluator import evaluate, validate_assignment
    from app.compiler.z3_compiler import compile_expr, compile_policy, decode_model
    from app.dsl.ast import PolicyModule, Rule, Sort, SortKind, SymbolDecl

    module = PolicyModule(
        module_id="scoped_source_case",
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
                raise native.Error("case_witness", "native evaluator rejected the case witness")
            if label in {"positive", "negative"} and bool(evaluate(formula.query, assignment)) != (
                label == "positive"
            ):
                raise native.Error("case_witness", "witness has the wrong query polarity")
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
        blockers.append("inconsistent_source_observations")
    elif "unknown" in statuses.values():
        answer = "timeout"
        blockers.append("solver_unknown")
    elif statuses["positive"] == "unsat":
        answer = "no"
    elif statuses["negative"] == "unsat":
        answer = "yes"
    unknown_checks = []
    symbols = {p.predicate_id: p.symbol_id for p in inventory.predicates}
    for pid in sorted({pid for effect in effects for pid in effect.unresolved_predicate_ids}):
        term = compiled.context.symbols[symbols[pid]]
        unknown_checks.extend(
            [
                probe("policy:" + pid + ":true", term),
                probe("policy:" + pid + ":false", z3.Not(term)),
            ]
        )
    return dict(
        formula_sha256=native.digest(formula),
        observations=native.validate_observations(inventory, observations),
        formula=formula.model_dump(mode="json"),
        mathematical_answer=answer,
        source_hypothesis_qualified=not blockers,
        blocking_reasons=blockers,
        solver_checks=checks,
        policy_value_checks=unknown_checks,
        unresolved_gap_ids=[g.gap_id for g in inventory.gaps],
        answer="abstain",
        release_authority=False,
        candidate_dispatch_authorized=False,
        qualification="Source-hypothesis proof over explicit structured case inputs; English source/observation truth and external answer release are not certified.",
    )


def prove_case(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: EffectEnvelope,
    observations: Mapping[str, object],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int = 2000,
) -> dict[str, Any]:
    """Legacy corrected-source proof; the V1 serialized lineage is unchanged."""
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    request = make_review_request(evidence, child, envelope)
    checked_inputs = native.validate_observations(child.child_inventory, observations)
    for repair in child.repairs:
        if repair.month_support is not None:
            value = checked_inputs.get(repair.month_support.month_predicate_id)
            if value is not None and not 1 <= value <= 12:
                raise native.Error(
                    "observation_domain", "calendar months must be integers 1 through 12"
                )
    blockers = (
        ["fresh_source_effect_review_required"]
        if raw_review is None
        else review_blockers(evidence, child, envelope, request, raw_review)
    )
    result = _solve_case(
        evidence.source, child.child_inventory, envelope.effects, observations, blockers, timeout_ms
    )
    body = dict(
        protocol="source-case-proof-v1",
        timeout_ms=timeout_ms,
        correction_sha256=child.correction_sha256,
        envelope_sha256=envelope.envelope_sha256,
        review_request_sha256=request.request_sha256,
        raw_review_sha256=None if raw_review is None else native.v2.bytes_digest(raw_review),
        **result,
    )
    return {**body, "sha256": native.digest(body)}


def prove_reviewed_case(
    context: DirectReviewedSourceContext,
    envelope: ReviewedEffectEnvelope,
    observations: Mapping[str, object],
    *,
    raw_effect_review: bytes | None = None,
    timeout_ms: int = 2000,
) -> dict[str, Any]:
    """Run the native case proof over an ordinarily reviewed source inventory."""
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    source_review = verify_reviewed_context(context)
    if envelope != make_reviewed_envelope(context, envelope.effects):
        raise native.Error("effect_binding", "reviewed effect envelope is not exact replay")
    request = make_reviewed_effect_review_request(context, envelope)
    if raw_effect_review is None:
        blockers = ["fresh_source_effect_review_required"] if envelope.effects else []
    else:
        blockers = reviewed_effect_blockers(context, envelope, request, raw_effect_review)
    inventory = reviewed_inventory(context)
    extra_rules: tuple[FormulaRule, ...] = ()
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        guarded_authoring.validate_quantity_observations(context.inventory_freeze, observations)
        extra_rules = guarded_authoring.quantity_formula_rules(context.inventory_freeze)
    elif isinstance(context, LoweredReviewedSourceContext):
        lowered_authoring.validate_quantity_observations(context.inventory_freeze, observations)
        extra_rules = lowered_authoring.quantity_formula_rules(context.inventory_freeze)
    allow_duplicate_grants = isinstance(
        context, (LoweredReviewedSourceContext, GuardedLoweredReviewedSourceContext)
    )
    original_conditions = (
        {
            rewrite.relation_id: rewrite.original_condition
            for rewrite in context.inventory_freeze.route_rewrites
        }
        if isinstance(context, (LoweredReviewedSourceContext, GuardedLoweredReviewedSourceContext))
        else None
    )
    moved_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = ()
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        moved_relations = tuple(
            item.original_relation for item in context.inventory_freeze.guarded_route_lowerings
        )
    _validate_reviewed_case_fragment(
        context.source,
        inventory,
        allow_duplicate_complete_grants=allow_duplicate_grants,
        duplicate_grant_original_conditions=original_conditions,
        duplicate_grant_moved_relations=moved_relations,
    )
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        result = _solve_case(
            context.source,
            inventory,
            envelope.effects,
            observations,
            blockers,
            timeout_ms,
            extra_rules=extra_rules,
            allow_duplicate_complete_grants=True,
            duplicate_grant_original_conditions=original_conditions,
            duplicate_grant_moved_relations=moved_relations,
        )
    elif isinstance(context, LoweredReviewedSourceContext):
        result = _solve_case(
            context.source,
            inventory,
            envelope.effects,
            observations,
            blockers,
            timeout_ms,
            extra_rules=extra_rules,
            allow_duplicate_complete_grants=True,
            duplicate_grant_original_conditions=original_conditions,
        )
    else:
        result = _solve_case(
            context.source, inventory, envelope.effects, observations, blockers, timeout_ms
        )
    protocol = "source-case-proof-v2"
    if isinstance(context, GuardedLoweredReviewedSourceContext):
        protocol = "source-case-proof-v4"
    elif isinstance(context, LoweredReviewedSourceContext):
        protocol = "source-case-proof-v3"
    body = dict(
        protocol=protocol,
        timeout_ms=timeout_ms,
        source_context_sha256=reviewed_context_sha256(context),
        source_request_sha256=context.source.request_sha256,
        inventory_sha256=context.inventory_freeze.native_inventory_sha256,
        source_review_request_sha256=context.review_request.request_sha256,
        raw_source_review_sha256=native.v2.bytes_digest(context.raw_review_response),
        source_review_sha256=native.digest(source_review),
        envelope_sha256=envelope.envelope_sha256,
        effect_review_request_sha256=request.request_sha256,
        raw_effect_review_sha256=None
        if raw_effect_review is None
        else native.v2.bytes_digest(raw_effect_review),
        **result,
    )
    return {**body, "sha256": native.digest(body)}


def _verify_case_witnesses(
    inventory: native.Inventory, proof: Mapping[str, Any], replay: Mapping[str, Any]
) -> None:
    # SAT model choices may differ on replay. Validate each recorded witness
    # independently instead of accepting a rehashed arbitrary assignment.
    from fractions import Fraction

    from app.compiler.evaluator import evaluate

    formula = FormulaReply.model_validate(replay["formula"])
    sorts = {d.symbol_id: d.sort for d in formula.declarations}
    policy_symbols = {p.predicate_id: p.symbol_id for p in inventory.predicates}
    for key in ("solver_checks", "policy_value_checks"):
        for record in proof[key]:
            if record["status"] != "sat":
                if "witness" in record or "witness_validated" in record:
                    raise native.Error("case_witness", "non-SAT check cannot carry a witness")
                continue
            if record.get("witness_validated") is not True:
                raise native.Error("case_witness", "SAT check lacks a validated witness")
            values = dict(record.get("witness", {}))
            if set(values) != set(sorts):
                raise native.Error("case_witness", "witness declaration set changed")
            for sid, sort in sorts.items():
                value = values[sid]
                if (sort == "Bool" and type(value) is not bool) or (
                    sort == "Int" and type(value) is not int
                ):
                    raise native.Error("case_witness", "witness has an incorrect primitive type")
                if sort == "Real":
                    if not isinstance(value, str):
                        raise native.Error(
                            "case_witness", "real witness must be an exact rational string"
                        )
                    values[sid] = Fraction(value)
            if not evaluate(formula.premise, values) or not all(
                evaluate(r.assertion, values) for r in formula.rules
            ):
                raise native.Error(
                    "case_witness", "recorded assignment violates source or observations"
                )
            label = record["check"]
            if label in {"positive", "negative"} and bool(evaluate(formula.query, values)) != (
                label == "positive"
            ):
                raise native.Error("case_witness", "recorded assignment has wrong query polarity")
            if label.startswith("policy:"):
                _, pid, truth = label.split(":")
                if values[policy_symbols[pid]] is not (truth == "true"):
                    raise native.Error(
                        "case_witness", "recorded assignment has wrong policy polarity"
                    )


def verify_case(
    evidence: correction.ParentEvidence,
    child: correction.Correction,
    envelope: EffectEnvelope,
    proof: Mapping[str, Any],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("case_replay", "case proof hash changed")
    recorded_timeout = proof.get("timeout_ms")
    if type(recorded_timeout) is not int or not 1 <= recorded_timeout <= 60_000:
        raise native.Error("case_replay", "case proof lacks a valid solver budget")
    if timeout_ms is not None and timeout_ms != recorded_timeout:
        raise native.Error("case_replay", "case proof solver budget changed")
    replay = prove_case(
        evidence,
        child,
        envelope,
        proof["observations"],
        raw_review=raw_review,
        timeout_ms=recorded_timeout,
    )
    if set(proof) != set(replay):
        raise native.Error("case_replay", "case proof fields changed")
    fields = (
        "protocol",
        "timeout_ms",
        "correction_sha256",
        "envelope_sha256",
        "review_request_sha256",
        "raw_review_sha256",
        "formula_sha256",
        "formula",
        "observations",
        "mathematical_answer",
        "source_hypothesis_qualified",
        "blocking_reasons",
        "unresolved_gap_ids",
        "answer",
        "release_authority",
        "candidate_dispatch_authorized",
        "qualification",
    )
    if any(proof.get(k) != replay[k] for k in fields):
        raise native.Error("case_replay", "case result differs from native source replay")
    for key in ("solver_checks", "policy_value_checks"):
        if [(r["check"], r["status"]) for r in proof[key]] != [
            (r["check"], r["status"]) for r in replay[key]
        ]:
            raise native.Error("case_replay", "solver checks differ from replay")
    _verify_case_witnesses(child.child_inventory, proof, replay)


def verify_reviewed_case(
    context: DirectReviewedSourceContext,
    envelope: ReviewedEffectEnvelope,
    proof: Mapping[str, Any],
    *,
    raw_effect_review: bytes | None = None,
    timeout_ms: int | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("case_replay", "case proof hash changed")
    recorded_timeout = proof.get("timeout_ms")
    if type(recorded_timeout) is not int or not 1 <= recorded_timeout <= 60_000:
        raise native.Error("case_replay", "case proof lacks a valid solver budget")
    if timeout_ms is not None and timeout_ms != recorded_timeout:
        raise native.Error("case_replay", "case proof solver budget changed")
    replay = prove_reviewed_case(
        context,
        envelope,
        proof["observations"],
        raw_effect_review=raw_effect_review,
        timeout_ms=recorded_timeout,
    )
    if set(proof) != set(replay):
        raise native.Error("case_replay", "case proof fields changed")
    ignored = {"sha256", "solver_checks", "policy_value_checks"}
    if any(proof[k] != replay[k] for k in replay if k not in ignored):
        raise native.Error("case_replay", "case result differs from reviewed source replay")
    for key in ("solver_checks", "policy_value_checks"):
        if [(r["check"], r["status"]) for r in proof[key]] != [
            (r["check"], r["status"]) for r in replay[key]
        ]:
            raise native.Error("case_replay", "solver checks differ from replay")
    _verify_case_witnesses(reviewed_inventory(context), proof, replay)
