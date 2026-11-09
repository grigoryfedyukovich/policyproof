"""Negative-only proofs from independently reviewed preserved necessities.

The weakened theory deliberately omits grants, routes and all other policy
constraints. Its models are not witnesses for any complete source policy.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, StrictBool, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring
from app.translation import source_frontend_scoped_v36 as guarded
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol

Context = cases.GuardedLoweredReviewedSourceContext
CONTRACT = (
    "Independently decide whether EVERY completion of EVERY retained policy gap preserves "
    "the nominated original feasibility necessities and the frozen primitive quantity/domain "
    "meaning for this exact target, scope and citations. All other grants, routes, channels, "
    "transaction structure and policy constraints may change arbitrarily and are omitted "
    "from the proof theory. Approval preserves ONLY these nominated necessities and domains, "
    "not a value-only effect restriction or any other source rule. Unknown preservation or "
    "a possible exception/override of a nominated necessity or quantity must decline. "
    "Review full original/lowered source evidence independently. No case observations or "
    "answer labels are supplied."
)


class Envelope(native.Record):
    protocol: Literal["preserved-necessity-envelope-v1"] = "preserved-necessity-envelope-v1"
    source_context_sha256: str = Field(pattern=native.HASH)
    source_request_sha256: str = Field(pattern=native.HASH)
    inventory_sha256: str = Field(pattern=native.HASH)
    target: native.TargetBinding
    gap_ids: tuple[str, ...]
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    original_requirements: tuple[authoring.AuthoringRequirement, ...] = Field(min_length=1)
    quantity_domain_rules: tuple[guarded.QuantityDomainRule, ...]
    envelope_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> Envelope:
        native.unique(list(self.gap_ids), "preserved necessity gap")
        native.unique(list(self.requirement_ids), "preserved necessity requirement")
        if tuple(r.requirement_id for r in self.original_requirements) != self.requirement_ids:
            raise ValueError("preserved original requirements do not match their identities")
        native.check_hash(self, "envelope_sha256")
        return self


class Finding(native.Record):
    gap_ids: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class Review(native.Record):
    protocol: Literal["preserved-necessity-review-v1"] = "preserved-necessity-review-v1"
    request_sha256: str = Field(pattern=native.HASH)
    envelope_sha256: str = Field(pattern=native.HASH)
    reviewed_gap_ids: tuple[str, ...]
    reviewed_requirement_ids: tuple[str, ...] = Field(min_length=1)
    approved: StrictBool
    findings: tuple[Finding, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def unique_coverage(self) -> Review:
        native.unique(list(self.reviewed_gap_ids), "necessity review gap")
        native.unique(list(self.reviewed_requirement_ids), "necessity review requirement")
        return self


class ReviewRequest(native.Record):
    protocol: Literal["preserved-necessity-review-request-v1"] = (
        "preserved-necessity-review-request-v1"
    )
    source_context_sha256: str = Field(pattern=native.HASH)
    guarded_source_review_request: guarded.ReviewRequest
    approved_source_review: native.Review
    raw_source_review_sha256: str = Field(pattern=native.HASH)
    envelope: Envelope
    review_schema: dict[str, Any]
    review_contract: str = CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        if self.review_contract != CONTRACT:
            raise ValueError("preserved necessity review contract changed")
        if self.review_schema != Review.model_json_schema():
            raise ValueError("preserved necessity review schema changed")
        if self.source_context_sha256 != self.envelope.source_context_sha256:
            raise ValueError("preserved necessity source context changed")
        native.check_hash(self, "request_sha256")
        return self


def _context(context: Context) -> tuple[native.Inventory, str]:
    if not isinstance(context, Context):
        raise native.Error(
            "necessity_context", "only current guarded lowered reviewed contexts are supported"
        )
    cases.verify_reviewed_context(context)
    if context.source.target.question_kind != "feasible_acquisition":
        raise native.Error(
            "necessity_target", "preserved necessity requires a feasible acquisition target"
        )
    return cases.reviewed_inventory(context), cases.reviewed_context_sha256(context)


def make_envelope(context: Context, requirement_ids: tuple[str, ...]) -> Envelope:
    inventory, context_hash = _context(context)
    native.unique(list(requirement_ids), "preserved necessity requirement")
    if not requirement_ids:
        raise native.Error("necessity_requirement", "at least one original necessity is required")
    target = context.source.target
    originals = {
        r.requirement_id: r for r in context.inventory_freeze.authored_inventory.requirements
    }
    operative = set(native.project_scope(target, inventory).operative_requirement_ids)
    relations = [
        r
        for r in context.inventory_freeze.authored_inventory.acquisition_relations
        if r.scope.program_id == target.program_id and r.scope.stage in target.stages
    ]
    feasible_ids = {r.feasibility_predicate_id for r in relations}
    if len(feasible_ids) != 1:
        raise native.Error(
            "necessity_target", "target program must have one original feasibility identity"
        )
    predicates = {p.predicate_id: p for p in inventory.predicates}
    feasible = Expr.ref(predicates[next(iter(feasible_ids))].symbol_id)
    primitive_symbols = {
        p.symbol_id for p in inventory.predicates if p.semantic_kind == "observation"
    }
    retained = []
    for rid in sorted(requirement_ids):
        requirement = originals.get(rid)
        if requirement is None or rid not in operative:
            raise native.Error(
                "necessity_requirement",
                "nominated necessity must be an operative original authored requirement",
            )
        if (
            requirement.scope.program_id != target.program_id
            or requirement.scope.stage not in target.stages
            or requirement.applies_when.kind != "unconditional"
            or requirement.exception_links
            or requirement.kind == "exception"
        ):
            raise native.Error(
                "necessity_requirement",
                "preserved necessity must be unconditional in exact target scope without exceptions",
            )
        if any(
            link.requirement_id == rid for r in originals.values() for link in r.exception_links
        ):
            raise native.Error(
                "necessity_exception", "a nominated necessity has a linked modifying exception"
            )
        assertion = requirement.assertion
        if (
            assertion.op != ExprOp.IMPLIES
            or assertion.antecedent != feasible
            or assertion.consequent is None
            or not native.v2.refs(assertion.consequent) <= primitive_symbols
        ):
            raise native.Error(
                "necessity_shape",
                "original necessity must be feasibility REF implies primitive observations only",
            )
        # Source replay already type-checks and citation-checks every assertion.
        retained.append(requirement.model_dump(mode="json"))
    return native.sealed(
        Envelope,
        dict(
            protocol="preserved-necessity-envelope-v1",
            source_context_sha256=context_hash,
            source_request_sha256=context.source.request_sha256,
            inventory_sha256=context.inventory_freeze.native_inventory_sha256,
            target=target.model_dump(mode="json"),
            gap_ids=sorted(g.gap_id for g in inventory.gaps),
            requirement_ids=sorted(requirement_ids),
            original_requirements=retained,
            quantity_domain_rules=[
                r.model_dump(mode="json") for r in context.inventory_freeze.quantity_domain_rules
            ],
        ),
        "envelope_sha256",
    )


def _verify_envelope(context: Context, envelope: Envelope) -> None:
    envelope = Envelope.model_validate(envelope.model_dump(mode="json"))
    if envelope != make_envelope(context, envelope.requirement_ids):
        raise native.Error(
            "necessity_binding", "preserved necessity envelope differs from exact source replay"
        )


def make_review_request(context: Context, envelope: Envelope) -> ReviewRequest:
    _verify_envelope(context, envelope)
    review = cases.verify_reviewed_context(context)
    return native.sealed(
        ReviewRequest,
        dict(
            protocol="preserved-necessity-review-request-v1",
            source_context_sha256=envelope.source_context_sha256,
            guarded_source_review_request=context.review_request.model_dump(mode="json"),
            approved_source_review=review.model_dump(mode="json"),
            raw_source_review_sha256=native.v2.bytes_digest(context.raw_review_response),
            envelope=envelope.model_dump(mode="json"),
            review_schema=Review.model_json_schema(),
            review_contract=CONTRACT,
        ),
        "request_sha256",
    )


def review_blockers(
    context: Context, envelope: Envelope, request: ReviewRequest, raw_review: bytes
) -> list[str]:
    if request != make_review_request(context, envelope):
        raise native.Error(
            "necessity_review_binding", "necessity review request is not exact replay"
        )
    review = Review.model_validate(
        native.v2._strict_object(raw_review, "preserved necessity review first response")
    )
    if (
        review.request_sha256 != request.request_sha256
        or review.envelope_sha256 != envelope.envelope_sha256
    ):
        raise native.Error(
            "necessity_review_binding", "necessity review belongs to another request or envelope"
        )
    if set(review.reviewed_gap_ids) != set(envelope.gap_ids) or set(
        review.reviewed_requirement_ids
    ) != set(envelope.requirement_ids):
        raise native.Error(
            "necessity_review_coverage",
            "necessity review must cover every gap and nominated requirement",
        )
    known_quotes = {q.citation_id for q in context.source.citation_catalog}
    for finding in review.findings:
        native.unique(list(finding.gap_ids), "necessity finding gap")
        native.unique(list(finding.requirement_ids), "necessity finding requirement")
        if not set(finding.gap_ids) <= set(envelope.gap_ids) or not set(
            finding.requirement_ids
        ) <= set(envelope.requirement_ids):
            raise native.Error(
                "necessity_review_binding", "necessity finding names an unreviewed identity"
            )
        native.v2._check_quote_ids(
            finding.source_quote_ids, known_quotes, "necessity review finding"
        )
    blockers = []
    if not review.approved:
        blockers.append("preserved_necessity_review_declined")
    if review.findings:
        blockers.append("preserved_necessity_review_findings")
    return blockers


def compile_formula(
    context: Context, envelope: Envelope, observations: Mapping[str, object]
) -> FormulaReply:
    _verify_envelope(context, envelope)
    inventory = cases.reviewed_inventory(context)
    facts = native.validate_observations(inventory, observations)
    guarded.validate_quantity_observations(context.inventory_freeze, facts)
    predicates = {p.predicate_id: p for p in inventory.predicates}
    feasible_ids = {
        r.feasibility_predicate_id
        for r in context.inventory_freeze.authored_inventory.acquisition_relations
        if r.scope.program_id == context.source.target.program_id
        and r.scope.stage in context.source.target.stages
    }
    feasible = Expr.ref(predicates[next(iter(feasible_ids))].symbol_id)
    rules = [
        FormulaRule(
            rule_id="pn_nonnegative_" + p.predicate_id,
            assertion=Expr(op=ExprOp.GE, left=Expr.ref(p.symbol_id), right=Expr.integer(0)),
        )
        for p in inventory.predicates
        if p.value_domain == "nonnegative_integer"
    ]
    rules.extend(guarded.quantity_formula_rules(context.inventory_freeze))
    rules.extend(
        FormulaRule(rule_id="pn_original_" + r.requirement_id, assertion=r.assertion)
        for r in envelope.original_requirements
    )
    rules.append(
        FormulaRule(
            rule_id="pn_target_binding",
            assertion=Expr(op=ExprOp.EQ, left=context.source.target.query, right=feasible),
        )
    )
    terms = tuple(
        Expr(
            op=ExprOp.EQ,
            left=Expr.ref(predicates[pid].symbol_id),
            right=Expr.boolean(value) if type(value) is bool else Expr.integer(value),
        )
        for pid, value in sorted(facts.items())
    )
    premise = Expr(op=ExprOp.AND, args=terms)
    declarations = [
        FormulaSymbol(symbol_id=p.symbol_id, sort=p.sort, role=p.role, description=p.description)
        for p in context.inventory_freeze.authored_inventory.predicates
    ]
    declarations.append(
        FormulaSymbol(
            symbol_id=context.source.target.output_symbol_id,
            sort="Bool",
            role="decision",
            description=context.source.target.output_description,
        )
    )
    return native.v2.validate_neutral_formula_skeleton(
        dict(
            declarations=[d.model_dump(mode="json") for d in declarations],
            rules=[r.model_dump(mode="json") for r in rules],
            premise=premise.model_dump(mode="json"),
            query=context.source.target.query.model_dump(mode="json"),
            outputs=[context.source.target.output_symbol_id],
            interpretation="Weakened preserved-necessity theory only. All grants, routes and non-nominated policy constraints are omitted. SAT models are not full-source witnesses.",
        )
    )


def prove_case(
    context: Context,
    envelope: Envelope,
    observations: Mapping[str, object],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int = 2000,
) -> dict[str, Any]:
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    request = make_review_request(context, envelope)
    blockers = (
        ["fresh_preserved_necessity_review_required"]
        if raw_review is None
        else review_blockers(context, envelope, request, raw_review)
    )
    formula = compile_formula(context, envelope, observations)
    inventory = cases.reviewed_inventory(context)
    result = cases._solve_case(
        context.source,
        inventory,
        (),
        observations,
        blockers,
        timeout_ms,
        precompiled_formula=formula,
    )
    if result["mathematical_answer"] == "yes":
        raise native.Error(
            "necessity_soundness",
            "a weakened necessity theory must never establish positive feasibility",
        )
    result["qualification"] = (
        "Negative-only conditional proof in the weakened preserved-necessity theory; SAT models are not witnesses for a full source policy or any particular completion of a policy gap."
    )
    body = dict(
        protocol="preserved-necessity-proof-v1",
        timeout_ms=timeout_ms,
        source_context_sha256=envelope.source_context_sha256,
        source_request_sha256=context.source.request_sha256,
        inventory_sha256=context.inventory_freeze.native_inventory_sha256,
        source_review_request_sha256=context.review_request.request_sha256,
        raw_source_review_sha256=native.v2.bytes_digest(context.raw_review_response),
        envelope_sha256=envelope.envelope_sha256,
        necessity_review_request_sha256=request.request_sha256,
        raw_necessity_review_sha256=None
        if raw_review is None
        else native.v2.bytes_digest(raw_review),
        preserved_requirement_ids=list(envelope.requirement_ids),
        omitted_native_requirement_ids=sorted(
            r.requirement_id
            for r in inventory.requirements
            if r.requirement_id not in envelope.requirement_ids
        ),
        omitted_original_acquisition_relation_ids=sorted(
            r.relation_id for r in context.inventory_freeze.authored_inventory.acquisition_relations
        ),
        omitted_native_acquisition_relation_ids=sorted(
            r.relation_id for r in inventory.acquisition_relations
        ),
        witness_scope="weakened_preserved_necessity_theory_only",
        **result,
    )
    return {**body, "sha256": native.digest(body)}


def verify_case(
    context: Context,
    envelope: Envelope,
    proof: Mapping[str, Any],
    *,
    raw_review: bytes | None = None,
    timeout_ms: int | None = None,
) -> None:
    if proof.get("sha256") != native.digest({k: v for k, v in proof.items() if k != "sha256"}):
        raise native.Error("necessity_replay", "preserved necessity proof hash changed")
    budget = proof.get("timeout_ms")
    if (
        type(budget) is not int
        or not 1 <= budget <= 60_000
        or (timeout_ms is not None and timeout_ms != budget)
    ):
        raise native.Error("necessity_replay", "preserved necessity solver budget changed")
    replay = prove_case(
        context, envelope, proof["observations"], raw_review=raw_review, timeout_ms=budget
    )
    ignored = {"sha256", "solver_checks", "policy_value_checks"}
    if set(proof) != set(replay) or any(proof[k] != replay[k] for k in replay if k not in ignored):
        raise native.Error(
            "necessity_replay",
            "preserved necessity proof differs from reconstructed weakened theory",
        )
    for key in ("solver_checks", "policy_value_checks"):
        if [(r["check"], r["status"]) for r in proof[key]] != [
            (r["check"], r["status"]) for r in replay[key]
        ]:
            raise native.Error(
                "necessity_replay", "preserved necessity solver checks differ from replay"
            )
    cases._verify_case_witnesses(cases.reviewed_inventory(context), proof, replay)
