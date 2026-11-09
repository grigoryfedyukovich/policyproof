"""Prospective scoped source admission: policy meaning is not an observation.

V2 inputs and results remain V2. This module inventories program/stage ownership,
reviews fact requests separately from policy gaps, and records vocabulary
readiness without granting dispatch or answer-release authority for open gaps.
Discovery/review import no solver. Initial-reply validation lazily checks
observation consistency; no model, source repair or historical adapter is invoked.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from functools import cache
from itertools import product
from typing import Any, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend as v2
from app.translation.formula_models import FormulaReply, FormulaRule
from app.translation.source_frontend import FrontendPreflightError as Error
from app.translation.source_frontend import Record

PROTOCOL: Literal["source-formula-frontend-v3.3"] = "source-formula-frontend-v3.3"
ID, HASH = r"^[a-z][a-z0-9_]*$", r"^[0-9a-f]{64}$"
type Stage = Literal["eligibility", "application", "acquisition", "activation", "use"]
digest, canonical_bytes = v2.digest, v2.canonical_bytes


def unique(values: list[str], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + label)


class Scope(Record):
    program_id: str = Field(pattern=ID)
    stage: Stage


class TargetBinding(v2.TargetOutputBinding):
    program_id: str = Field(pattern=ID)
    stages: tuple[Stage, ...] = Field(min_length=1)
    question_kind: Literal["policy_condition", "feasible_acquisition", "realized_acquisition"]

    @model_validator(mode="after")
    def stage_identity(self) -> TargetBinding:
        unique(list(self.stages), "target stage")
        if self.question_kind != "policy_condition" and "acquisition" not in self.stages:
            raise ValueError("acquisition targets must include the acquisition stage")
        return self


class Program(Record):
    program_id: str = Field(pattern=ID)
    description: str = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)


class ExceptionLink(Record):
    requirement_id: str = Field(pattern=ID)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    basis: str = Field(min_length=1)


class Requirement(v2.SourceRequirement):
    scope: Scope
    exception_links: tuple[ExceptionLink, ...] = ()

    @model_validator(mode="after")
    def explicit_exception(self) -> Requirement:
        if (self.kind == "exception") != bool(self.exception_links):
            raise ValueError("only exceptions must have explicit cited modification links")
        unique([x.requirement_id for x in self.exception_links], "exception modification")
        return self


class Predicate(v2.SourcePredicateBinding):
    semantic_kind: Literal["observation", "action", "result", "derived"]
    value_domain: Literal["boolean", "integer", "nonnegative_integer", "real"]

    @model_validator(mode="after")
    def semantics(self) -> Predicate:
        expected = "fact" if self.semantic_kind == "observation" else "derived"
        if self.role != expected:
            raise ValueError("only observations are primitive facts; actions/results are not facts")
        domains = {"Bool": {"boolean"}, "Int": {"integer", "nonnegative_integer"}, "Real": {"real"}}
        if self.value_domain not in domains[self.sort]:
            raise ValueError("predicate domain does not match its sort")
        if self.semantic_kind in {"action", "result"} and self.sort != "Bool":
            raise ValueError("acquisition actions and results must be Boolean")
        return self


class AcquisitionRelation(Record):
    """A cited directional relation, never an automatically completed equivalence.

    An enabling condition describes a complete feasible plan. Boolean action
    choices are existentially projected out. Necessary conditions cannot contain
    action choices. Actual issuance is a separate result and is not implied.
    """

    relation_id: str = Field(pattern=ID)
    scope: Scope
    direction: Literal["enables", "necessary"]
    eligibility_predicate_id: str = Field(pattern=ID)
    feasibility_predicate_id: str = Field(pattern=ID)
    result_predicate_id: str = Field(pattern=ID)
    condition: Expr
    action_predicate_ids: tuple[str, ...] = Field(default=(), max_length=6)
    external_predicate_ids: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def direction_and_scope(self) -> AcquisitionRelation:
        if self.scope.stage != "acquisition":
            raise ValueError("acquisition relation must belong to acquisition")
        if self.direction == "necessary" and self.action_predicate_ids:
            raise ValueError("necessary conditions must be action-free")
        for key in ("action_predicate_ids", "external_predicate_ids", "requirement_ids"):
            unique(list(getattr(self, key)), key)
        return self


class FactRequest(Record):
    request_id: str = Field(pattern=ID)
    owner: Literal["scenario_fact"]
    scope: Scope
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class PolicyGap(Record):
    gap_id: str = Field(pattern=ID)
    owner: Literal["policy_semantics"]
    scope: Scope = Field(
        description="Primary locus of the ambiguity; additional affected scopes are derived from its explicit requirement links."
    )
    kind: Literal[
        "missing_rule", "ambiguous_rule", "conflicting_rules", "unsupported_interpretation"
    ]
    unresolved_rule: str = Field(min_length=1)
    predicate_ids: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    acquisition_relation_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class AlternativeGroup(Record):
    group_id: str = Field(pattern=ID)
    scope: Scope
    requirement_ids: tuple[str, ...] = Field(min_length=2)
    coverage: Literal["open", "source_exhaustive"] = "open"
    exhaustiveness_basis: str | None = Field(default=None, min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def no_implicit_complement(self) -> AlternativeGroup:
        if (self.coverage == "source_exhaustive") != (self.exhaustiveness_basis is not None):
            raise ValueError(
                "exhaustiveness requires an explicit source basis; open coverage has none"
            )
        unique(list(self.requirement_ids), "alternative requirement")
        return self


class Inventory(Record):
    source_request_sha256: str = Field(pattern=HASH)
    target_sha256: str = Field(pattern=HASH)
    citation_catalog_sha256: str = Field(pattern=HASH)
    predicates: tuple[Predicate, ...] = Field(min_length=1)
    programs: tuple[Program, ...] = Field(min_length=1)
    requirements: tuple[Requirement, ...] = Field(min_length=1)
    fact_requests: tuple[FactRequest, ...] = ()
    gaps: tuple[PolicyGap, ...] = ()
    alternatives: tuple[AlternativeGroup, ...] = ()
    acquisition_relations: tuple[AcquisitionRelation, ...] = ()
    source_interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def scoped_inventory(self) -> Inventory:
        # Reuse native reference/type checks. The conservative validation-only
        # view preserves every gap as unresolved; it never receives admission.
        base = self._validation_view()
        programs = {p.program_id for p in self.programs}
        unique([p.program_id for p in self.programs], "program")
        unique([f.request_id for f in self.fact_requests], "fact request")
        unique([a.group_id for a in self.alternatives], "alternative group")
        unique([r.relation_id for r in self.acquisition_relations], "acquisition relation")
        if {f.request_id for f in self.fact_requests} & {g.gap_id for g in self.gaps}:
            raise ValueError("fact requests and policy gaps must have disjoint identities")
        predicates = {p.predicate_id: p for p in self.predicates}
        requirements = {r.requirement_id: r for r in self.requirements}

        def scope_links(scope: Scope, ids: tuple[str, ...], label: str) -> None:
            if scope.program_id not in programs:
                raise ValueError(label + " names an undefined program")
            unique(list(ids), label + " requirement")
            for rid in ids:
                if rid not in requirements or requirements[rid].scope != scope:
                    raise ValueError(
                        label + " must link requirements in its exact program and stage"
                    )

        for r in self.requirements:
            scope_links(r.scope, (), "requirement")
            for link in r.exception_links:
                scope_links(r.scope, (link.requirement_id,), "exception")
                if (
                    link.requirement_id == r.requirement_id
                    or requirements[link.requirement_id].kind == "exception"
                ):
                    raise ValueError(
                        "exception must modify a base requirement, not itself or another exception"
                    )
        for f in self.fact_requests:
            scope_links(f.scope, f.requirement_ids, "fact request")
            unique(list(f.predicate_ids), "fact request predicate")
            if any(
                pid not in predicates or predicates[pid].role != "fact" for pid in f.predicate_ids
            ):
                raise ValueError("fact requests must name declared primitive facts")
            linked: set[str] = set()
            symbol_ids = {p.symbol_id: p.predicate_id for p in self.predicates}
            for rid in f.requirement_ids:
                r = requirements[rid]
                linked.update(r.predicate_ids)
                linked.update(
                    symbol_ids[s] for s in v2.refs(v2.compile_guard(r.applies_when, base))
                )
            if not set(f.predicate_ids) <= linked:
                raise ValueError(
                    "requested facts must occur in their linked requirements or factual guards"
                )
        for g in self.gaps:
            scope_links(g.scope, (), "policy gap")
            unique(list(g.requirement_ids), "policy gap requirement")
            if not set(g.requirement_ids) <= set(requirements):
                raise ValueError("policy gap names an unknown affected requirement")
            unique(list(g.predicate_ids), "policy gap predicate")
            if not set(g.predicate_ids) <= set(predicates):
                raise ValueError("policy gap names an unknown predicate")
            unique(list(g.acquisition_relation_ids), "policy gap acquisition relation")
            if not set(g.acquisition_relation_ids) <= {
                r.relation_id for r in self.acquisition_relations
            }:
                raise ValueError("policy gap names an unknown acquisition relation")
        for a in self.alternatives:
            scope_links(a.scope, a.requirement_ids, "alternative group")
        identities: dict[str, tuple[str, str]] = {}
        for relation in self.acquisition_relations:
            scope_links(relation.scope, (), "acquisition relation")
            for rid in relation.requirement_ids:
                if (
                    rid not in requirements
                    or requirements[rid].scope.program_id != relation.scope.program_id
                ):
                    raise ValueError("acquisition relation must link requirements in its program")
                if requirements[rid].scope.stage not in {"eligibility", "acquisition"}:
                    raise ValueError("acquisition relation cannot depend on later use requirements")
            relation_requirements = [requirements[rid] for rid in relation.requirement_ids]
            if not any(r.scope.stage == "acquisition" for r in relation_requirements):
                raise ValueError("acquisition relation needs a linked acquisition requirement")
            if not any(
                r.scope.stage == "eligibility"
                and relation.eligibility_predicate_id in r.predicate_ids
                for r in relation_requirements
            ):
                raise ValueError("acquisition relation needs a linked eligibility assertion")
            linked_ids = set().union(*(set(r.predicate_ids) for r in relation_requirements))
            for r in relation_requirements:
                if isinstance(r.applies_when, v2.ConditionalFactualGuard):
                    linked_ids.update(r.applies_when.predicate_ids)
            if not set(relation.external_predicate_ids) <= linked_ids:
                raise ValueError(
                    "external acquisition observations must occur in linked requirements/guards"
                )
            triple = (
                relation.eligibility_predicate_id,
                relation.feasibility_predicate_id,
                relation.result_predicate_id,
            )
            if len(set(triple)) != 3:
                raise ValueError(
                    "eligibility, feasible acquisition and realized result must be distinct"
                )
            for pid, kind in zip(triple, ("derived", "derived", "result"), strict=True):
                if (
                    pid not in predicates
                    or predicates[pid].semantic_kind != kind
                    or predicates[pid].sort != "Bool"
                ):
                    raise ValueError("acquisition outcomes have incorrect predicate roles/types")
            outcome_pair = (relation.feasibility_predicate_id, relation.result_predicate_id)
            prior = identities.setdefault(relation.scope.program_id, outcome_pair)
            if prior != outcome_pair:
                raise ValueError(
                    "a program's acquisition relations must share the same feasibility/result identities"
                )
            for ids, kind in (
                (relation.action_predicate_ids, "action"),
                (relation.external_predicate_ids, "observation"),
            ):
                if any(
                    pid not in predicates or predicates[pid].semantic_kind != kind for pid in ids
                ):
                    raise ValueError(
                        "acquisition conditions have incorrect action/observation roles"
                    )
            required = {
                predicates[pid].symbol_id
                for pid in (*relation.action_predicate_ids, *relation.external_predicate_ids)
            }
            eligibility_symbol = predicates[relation.eligibility_predicate_id].symbol_id
            if relation.direction == "enables":
                required.add(eligibility_symbol)
            allowed = required | {eligibility_symbol}
            used = v2.refs(relation.condition)
            if not required <= used <= allowed:
                raise ValueError(
                    "acquisition condition must use its declared inputs; enabling conditions also require eligibility"
                )
            v2._require_boolean(relation.condition, self.predicates, "acquisition condition")
        return self

    def _validation_view(self) -> v2.SourceInventoryDraft:
        return v2.SourceInventoryDraft(
            source_request_sha256=self.source_request_sha256,
            target_sha256=self.target_sha256,
            citation_catalog_sha256=self.citation_catalog_sha256,
            predicates=tuple(
                v2.SourcePredicateBinding.model_validate(
                    p.model_dump(include=set(v2.SourcePredicateBinding.model_fields))
                )
                for p in self.predicates
            ),
            requirements=tuple(
                v2.SourceRequirement.model_validate(
                    {
                        key: value
                        for key, value in r.model_dump(mode="json").items()
                        if key in v2.SourceRequirement.model_fields
                    }
                )
                for r in self.requirements
            ),
            gaps=tuple(
                v2.SourceGap(
                    gap_id=g.gap_id,
                    kind="unsupported_semantics",
                    source_quote_ids=g.source_quote_ids,
                    reason=g.reason,
                )
                for g in self.gaps
            ),
            source_interpretation=self.source_interpretation,
        )


@cache
def _source_inventory_schema(output_symbol_id: str) -> dict[str, Any]:
    """Cache the target-specific schema template without exposing mutable state."""
    schema = Inventory.model_json_schema()
    schema["$defs"]["Predicate"]["properties"]["symbol_id"]["not"] = {
        "const": output_symbol_id
    }
    return schema


def source_inventory_schema(target: TargetBinding) -> dict[str, Any]:
    """Make the reserved fixed output explicit before source authoring."""
    return deepcopy(_source_inventory_schema(target.output_symbol_id))


class Discovery(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    phase: Literal["source_discovery"] = "source_discovery"
    target: TargetBinding
    source_sha256: str = Field(pattern=HASH)
    citation_catalog_sha256: str = Field(pattern=HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[v2.SourceCitation, ...] = Field(min_length=1)
    inventory_schema: dict[str, Any]
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> Discovery:
        # Reuse the existing native span/schema validator without changing V2.
        parent = v2.make_source_request(
            self.target, policy_text=self.policy_text, citation_catalog=list(self.citation_catalog)
        )
        if (
            self.source_sha256 != parent.source_sha256
            or self.citation_catalog_sha256 != parent.citation_catalog_sha256
        ):
            raise ValueError("discovery source or citation binding changed")
        if self.inventory_schema != source_inventory_schema(self.target):
            raise ValueError("scoped inventory schema changed")
        check_hash(self, "request_sha256")
        return self


class Finding(Record):
    finding_id: str = Field(pattern=ID)
    kind: Literal[
        "unsupported_assumption",
        "missing_prerequisite",
        "missing_alternative",
        "missing_exception",
        "role_error",
        "citation_error",
        "misclassified_fact",
        "misclassified_policy_gap",
        "wrong_program",
        "wrong_stage",
        "unsupported_exhaustiveness",
        "exception_scope",
    ]
    predicate_ids: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    program_ids: tuple[str, ...] = ()
    gap_ids: tuple[str, ...] = ()
    fact_request_ids: tuple[str, ...] = ()
    alternative_ids: tuple[str, ...] = ()
    acquisition_relation_ids: tuple[str, ...] = ()


class Review(Record):
    source_request_sha256: str = Field(pattern=HASH)
    review_request_sha256: str = Field(pattern=HASH)
    target_sha256: str = Field(pattern=HASH)
    inventory_sha256: str = Field(pattern=HASH)
    reviewed_predicate_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_requirement_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_program_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_fact_request_ids: tuple[str, ...]
    reviewed_policy_gap_ids: tuple[str, ...]
    reviewed_alternative_ids: tuple[str, ...]
    reviewed_acquisition_relation_ids: tuple[str, ...]
    classification_complete: bool = Field(strict=True)
    findings: tuple[Finding, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> Review:
        for key in type(self).model_fields:
            if key.startswith("reviewed_"):
                unique(list(getattr(self, key)), key)
        unique([f.finding_id for f in self.findings], "review finding")
        return self


class ScopeProjection(Record):
    operative_requirement_ids: tuple[str, ...]
    contextual_requirement_ids: tuple[str, ...]
    operative_fact_request_ids: tuple[str, ...]
    contextual_fact_request_ids: tuple[str, ...]
    operative_acquisition_relation_ids: tuple[str, ...]
    contextual_acquisition_relation_ids: tuple[str, ...]


def project_scope(target: TargetBinding, inventory: Inventory) -> ScopeProjection:
    def active(scope: Scope) -> bool:
        return scope.program_id == target.program_id and scope.stage in target.stages

    groups = {
        "requirement": [(r.requirement_id, r.scope) for r in inventory.requirements],
        "fact_request": [(f.request_id, f.scope) for f in inventory.fact_requests],
        "acquisition_relation": [(r.relation_id, r.scope) for r in inventory.acquisition_relations],
    }
    return ScopeProjection.model_validate(
        {
            prefix + "_" + name + "_ids": sorted(
                rid for rid, scope in rows if active(scope) == operative
            )
            for name, rows in groups.items()
            for prefix, operative in [("operative", True), ("contextual", False)]
        }
    )


class ReviewRequest(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    phase: Literal["source_review"] = "source_review"
    source_request: Discovery
    source_inventory: Inventory
    scope_projection: ScopeProjection
    context_handling: Literal[
        "Review all clauses and their scope assignments. Contextual clauses are not target prerequisites or requested observations; challenge their scope only with a cited source/target error."
    ] = "Review all clauses and their scope assignments. Contextual clauses are not target prerequisites or requested observations; challenge their scope only with a cited source/target error."
    review_schema: dict[str, Any]
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> ReviewRequest:
        validate_parent(self.source_request, self.source_inventory)
        if self.scope_projection != project_scope(
            self.source_request.target, self.source_inventory
        ):
            raise ValueError("review scope projection must be code-derived")
        if self.review_schema != Review.model_json_schema():
            raise ValueError("scoped review schema changed")
        check_hash(self, "request_sha256")
        return self


class VocabularyReadiness(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    status: Literal["vocabulary_ready"] = "vocabulary_ready"
    target_sha256: str = Field(pattern=HASH)
    target_binding_sha256: str = Field(pattern=HASH)
    source_request_sha256: str = Field(pattern=HASH)
    source_inventory_sha256: str = Field(pattern=HASH)
    source_review_request_sha256: str = Field(pattern=HASH)
    source_review_sha256: str = Field(pattern=HASH)
    vocabulary: v2.NeutralVocabulary
    operative_requirement_ids: tuple[str, ...] = Field(min_length=1)
    nonoperative_requirement_ids: tuple[str, ...]
    fact_request_ids: tuple[str, ...]
    open_policy_gap_ids: tuple[str, ...]
    policy_gap_affected_scopes: dict[str, tuple[Scope, ...]]
    scope_projection: ScopeProjection
    candidate_dispatch_authorized: Literal[False] = False
    release_authority: Literal[False] = False
    readiness_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> VocabularyReadiness:
        if (
            self.vocabulary.target_sha256 != self.target_sha256
            or self.vocabulary.source_inventory_sha256 != self.source_inventory_sha256
        ):
            raise ValueError("readiness vocabulary binding changed")
        if set(self.policy_gap_affected_scopes) != set(self.open_policy_gap_ids):
            raise ValueError("every pending policy gap must retain its affected scopes")
        check_hash(self, "readiness_sha256")
        return self


class Admission(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    status: Literal["admitted"] = "admitted"
    readiness: VocabularyReadiness
    candidate_dispatch_authorized: Literal[True] = True
    release_authority: Literal[False] = False
    admission_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> Admission:
        if self.readiness.open_policy_gap_ids:
            raise ValueError("open policy gaps cannot receive source admission")
        check_hash(self, "admission_sha256")
        return self


class InitialRequest(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    phase: Literal["initial_generation"] = "initial_generation"
    target_sha256: str = Field(pattern=HASH)
    target_binding_sha256: str = Field(pattern=HASH)
    source_request_sha256: str = Field(pattern=HASH)
    source_admission_sha256: str = Field(pattern=HASH)
    vocabulary_sha256: str = Field(pattern=HASH)
    fixed_query: Expr
    declarations: tuple[v2.FormulaSymbol, ...] = Field(min_length=1)
    source_predicates: tuple[Predicate, ...] = Field(min_length=1)
    scope_projection: ScopeProjection
    acquisition_relations: tuple[AcquisitionRelation, ...]
    mandatory_rules: tuple[FormulaRule, ...]
    observations: dict[str, StrictBool | StrictInt]
    operative_requirements: tuple[Requirement, ...]
    formula_schema: dict[str, Any]
    public: v2.InitialPublicPayload
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> InitialRequest:
        if self.formula_schema != FormulaReply.model_json_schema():
            raise ValueError("native formula schema changed")
        check_hash(self, "request_sha256")
        return self


class Registration(Record):
    protocol: Literal["source-formula-frontend-v3.3"] = PROTOCOL
    phase: Literal["initial_generation"] = "initial_generation"
    target_sha256: str = Field(pattern=HASH)
    target_binding_sha256: str = Field(pattern=HASH)
    source_request_sha256: str = Field(pattern=HASH)
    source_admission_sha256: str = Field(pattern=HASH)
    vocabulary_sha256: str = Field(pattern=HASH)
    request_sha256: str = Field(pattern=HASH)
    request_bytes_sha256: str = Field(pattern=HASH)
    attempt_budget: Literal[1] = 1
    registration_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> Registration:
        check_hash(self, "registration_sha256")
        return self


def check_hash(record: Record, field: str) -> None:
    if getattr(record, field) != digest(record.model_dump(mode="json", exclude={field})):
        raise ValueError(field + " changed")


def sealed[T: Record](model: type[T], body: dict[str, Any], field: str) -> T:
    return model.model_validate({**body, field: digest(body)})


def make_source_request(
    target: TargetBinding, *, policy_text: str, citation_catalog: list[dict[str, Any]]
) -> Discovery:
    target = TargetBinding.model_validate(target.model_dump(mode="json"))
    parent = v2.make_source_request(
        target, policy_text=policy_text, citation_catalog=citation_catalog
    )
    return sealed(
        Discovery,
        dict(
            protocol=PROTOCOL,
            phase="source_discovery",
            target=target.model_dump(mode="json"),
            source_sha256=parent.source_sha256,
            citation_catalog_sha256=parent.citation_catalog_sha256,
            policy_text=policy_text,
            citation_catalog=[x.model_dump(mode="json") for x in parent.citation_catalog],
            inventory_schema=source_inventory_schema(target),
        ),
        "request_sha256",
    )


def validate_parent(source: Discovery, inventory: Inventory) -> None:
    if (
        inventory.source_request_sha256 != source.request_sha256
        or inventory.target_sha256 != source.target.target_sha256
        or inventory.citation_catalog_sha256 != source.citation_catalog_sha256
    ):
        raise Error("source_binding", "scoped inventory belongs to another source or target")
    if source.target.output_symbol_id in {p.symbol_id for p in inventory.predicates}:
        raise Error(
            "role_binding", "target output is reserved and cannot be a source vocabulary symbol"
        )
    known = {x.citation_id for x in source.citation_catalog}
    for group in (
        inventory.programs,
        inventory.predicates,
        inventory.requirements,
        inventory.fact_requests,
        inventory.gaps,
        inventory.alternatives,
        inventory.acquisition_relations,
    ):
        for item in group:
            v2._check_quote_ids(item.source_quote_ids, known, type(item).__name__)
    for requirement in inventory.requirements:
        for link in requirement.exception_links:
            v2._check_quote_ids(link.source_quote_ids, known, "exception modification link")
    if source.target.question_kind != "policy_condition":
        relations = [
            r
            for r in inventory.acquisition_relations
            if r.scope.program_id == source.target.program_id
        ]
        if not relations:
            raise Error(
                "acquisition_link",
                "acquisition targets need an explicit eligibility/feasibility/result relation",
            )
        if source.target.question_kind == "feasible_acquisition" and not any(
            r.direction == "enables" for r in relations
        ):
            related = {r.relation_id for r in relations}
            if not any(related & set(g.acquisition_relation_ids) for g in inventory.gaps):
                raise Error(
                    "acquisition_link",
                    "necessary-only acquisition needs an explicit unresolved sufficiency gap",
                )


def make_review_request(source: Discovery, inventory: Inventory) -> ReviewRequest:
    inventory = Inventory.model_validate(inventory.model_dump(mode="json"))
    validate_parent(source, inventory)
    return sealed(
        ReviewRequest,
        dict(
            protocol=PROTOCOL,
            phase="source_review",
            source_request=source.model_dump(mode="json"),
            source_inventory=inventory.model_dump(mode="json"),
            scope_projection=project_scope(source.target, inventory).model_dump(mode="json"),
            context_handling=ReviewRequest.model_fields["context_handling"].default,
            review_schema=Review.model_json_schema(),
        ),
        "request_sha256",
    )


def prepare_vocabulary(
    target: TargetBinding,
    source: Discovery,
    inventory: Inventory,
    review_request: ReviewRequest,
    review: Review,
) -> VocabularyReadiness:
    inventory = Inventory.model_validate(inventory.model_dump(mode="json"))
    review = Review.model_validate(review.model_dump(mode="json"))
    if target != source.target:
        raise Error("target_binding", "reviewed program/stage target changed")
    validate_parent(source, inventory)
    if make_review_request(source, inventory) != review_request:
        raise Error("review_binding", "scoped review request is not code-derived")
    if (
        review.source_request_sha256 != source.request_sha256
        or review.review_request_sha256 != review_request.request_sha256
        or review.target_sha256 != target.target_sha256
        or review.inventory_sha256 != digest(inventory)
    ):
        raise Error("review_binding", "scoped review belongs to another inventory")
    sets = {
        "predicate": {p.predicate_id for p in inventory.predicates},
        "requirement": {r.requirement_id for r in inventory.requirements},
        "program": {p.program_id for p in inventory.programs},
        "fact_request": {f.request_id for f in inventory.fact_requests},
        "policy_gap": {g.gap_id for g in inventory.gaps},
        "alternative": {a.group_id for a in inventory.alternatives},
        "acquisition_relation": {r.relation_id for r in inventory.acquisition_relations},
    }
    for kind, ids in sets.items():
        if set(getattr(review, "reviewed_" + kind + "_ids")) != ids:
            raise Error("review_coverage", "review must cover every " + kind)
    known_quotes = {q.citation_id for q in source.citation_catalog}
    for finding in review.findings:
        for field, kind in [
            ("predicate_ids", "predicate"),
            ("requirement_ids", "requirement"),
            ("program_ids", "program"),
            ("gap_ids", "policy_gap"),
            ("fact_request_ids", "fact_request"),
            ("alternative_ids", "alternative"),
            ("acquisition_relation_ids", "acquisition_relation"),
        ]:
            values = getattr(finding, field)
            unique(list(values), "finding " + field)
            if not set(values) <= sets[kind]:
                raise Error("review_binding", "finding names an unknown " + kind)
        v2._check_quote_ids(finding.source_quote_ids, known_quotes, "finding")
    if not review.classification_complete or review.findings:
        raise Error("review_findings", "source scope/fact/gap classifications remain unqualified")
    if target.program_id not in sets["program"]:
        raise Error("target_binding", "target program is not inventoried")
    projection = project_scope(target, inventory)
    active = list(projection.operative_requirement_ids)
    if not active:
        raise Error(
            "target_binding", "no requirements belong to the exact target program and stages"
        )
    vocabulary = v2.NeutralVocabulary(
        target_sha256=target.target_sha256,
        source_inventory_sha256=digest(inventory),
        symbols=tuple(
            v2.FormulaSymbol(
                symbol_id=p.symbol_id, sort=p.sort, description=p.description, role=p.role
            )
            for p in inventory.predicates
        ),
    )
    if target.output_symbol_id in {p.symbol_id for p in vocabulary.symbols}:
        raise Error("role_binding", "target output collides with source vocabulary")
    return sealed(
        VocabularyReadiness,
        dict(
            protocol=PROTOCOL,
            status="vocabulary_ready",
            target_sha256=target.target_sha256,
            target_binding_sha256=digest(target),
            source_request_sha256=source.request_sha256,
            source_inventory_sha256=digest(inventory),
            source_review_request_sha256=review_request.request_sha256,
            source_review_sha256=digest(review),
            vocabulary=vocabulary.model_dump(mode="json"),
            operative_requirement_ids=active,
            nonoperative_requirement_ids=sorted(sets["requirement"] - set(active)),
            fact_request_ids=list(projection.operative_fact_request_ids),
            scope_projection=projection.model_dump(mode="json"),
            open_policy_gap_ids=sorted(sets["policy_gap"]),
            policy_gap_affected_scopes={
                g.gap_id: [
                    dict(program_id=program, stage=stage)
                    for program, stage in sorted(
                        {
                            (g.scope.program_id, g.scope.stage),
                            *(
                                (r.scope.program_id, r.scope.stage)
                                for r in inventory.requirements
                                if r.requirement_id in g.requirement_ids
                            ),
                            *(
                                (r.scope.program_id, r.scope.stage)
                                for r in inventory.acquisition_relations
                                if r.relation_id in g.acquisition_relation_ids
                            ),
                        }
                    )
                ]
                for g in inventory.gaps
            },
            candidate_dispatch_authorized=False,
            release_authority=False,
        ),
        "readiness_sha256",
    )


def admit_source(
    target: TargetBinding,
    source: Discovery,
    inventory: Inventory,
    review_request: ReviewRequest,
    review: Review,
) -> Admission:
    ready = prepare_vocabulary(target, source, inventory, review_request, review)
    if ready.open_policy_gap_ids:
        raise Error(
            "source_gap",
            "policy issues require case qualification: " + ", ".join(ready.open_policy_gap_ids),
        )
    return sealed(
        Admission,
        dict(
            protocol=PROTOCOL,
            status="admitted",
            readiness=ready.model_dump(mode="json"),
            candidate_dispatch_authorized=True,
            release_authority=False,
        ),
        "admission_sha256",
    )


def existential_actions(condition: Expr, action_symbols: tuple[str, ...]) -> Expr:
    """Finite Boolean projection, not factual grounding or actual execution."""
    if len(action_symbols) > 6:
        raise Error("action_budget", "at most six Boolean actions per enabling condition")
    unique(list(action_symbols), "action symbol")

    def substitute(expr: Expr, values: dict[str, bool]) -> Expr:
        if expr.op == "ref" and expr.symbol_id in values:
            return Expr.boolean(values[expr.symbol_id])
        updates: dict[str, Any] = {}
        for field in ("arg", "left", "right", "antecedent", "consequent"):
            child = getattr(expr, field)
            if child is not None:
                updates[field] = substitute(child, values)
        if expr.args:
            updates["args"] = tuple(substitute(x, values) for x in expr.args)
        return Expr.model_validate({**expr.model_dump(), **updates})

    if not action_symbols:
        return condition
    return Expr(
        op=ExprOp.OR,
        args=tuple(
            substitute(condition, dict(zip(action_symbols, values, strict=True)))
            for values in product((False, True), repeat=len(action_symbols))
        ),
    )


def compile_mandatory_rules(target: TargetBinding, inventory: Inventory) -> tuple[FormulaRule, ...]:
    predicates = {p.predicate_id: p for p in inventory.predicates}
    rules = [
        FormulaRule(
            rule_id="sf_domain_" + p.predicate_id,
            assertion=Expr(op=ExprOp.GE, left=Expr.ref(p.symbol_id), right=Expr.integer(0)),
        )
        for p in inventory.predicates
        if p.value_domain == "nonnegative_integer"
    ]
    relations = [
        r
        for r in inventory.acquisition_relations
        if r.scope.program_id == target.program_id and r.scope.stage in target.stages
    ]
    for relation in relations:
        condition = existential_actions(
            relation.condition,
            tuple(predicates[pid].symbol_id for pid in relation.action_predicate_ids),
        )
        feasible = Expr.ref(predicates[relation.feasibility_predicate_id].symbol_id)
        antecedent, consequent = (
            (condition, feasible) if relation.direction == "enables" else (feasible, condition)
        )
        rules.append(
            FormulaRule(
                rule_id="sf_acquisition_" + relation.relation_id,
                assertion=Expr(op=ExprOp.IMPLIES, antecedent=antecedent, consequent=consequent),
            )
        )
    if target.question_kind != "policy_condition":
        if not relations:
            raise Error("acquisition_link", "acquisition target has no operative relation")
        relation = relations[0]
        pid = (
            relation.feasibility_predicate_id
            if target.question_kind == "feasible_acquisition"
            else relation.result_predicate_id
        )
        rules.append(
            FormulaRule(
                rule_id="sf_target_binding",
                assertion=Expr(
                    op=ExprOp.EQ, left=target.query, right=Expr.ref(predicates[pid].symbol_id)
                ),
            )
        )
    return tuple(rules)


def validate_observations(
    inventory: Inventory, observations: Mapping[str, object]
) -> dict[str, bool | int]:
    """Validate explicit primitive inputs; never extract or invent them from prose."""
    predicates = {p.predicate_id: p for p in inventory.predicates}
    checked: dict[str, bool | int] = {}
    for pid, value in observations.items():
        p = predicates.get(pid)
        if p is None or p.semantic_kind != "observation":
            raise Error("observation_role", "only declared primitive observations may be supplied")
        if (
            (p.sort == "Bool" and type(value) is not bool)
            or (p.sort == "Int" and type(value) is not int)
            or p.sort == "Real"
        ):
            raise Error(
                "observation_type",
                "explicit observations currently support strict Bool and Int values",
            )
        assert isinstance(value, (bool, int))
        if p.value_domain == "nonnegative_integer" and value < 0:
            raise Error(
                "observation_domain", "negative counts are invalid observations, not policy denials"
            )
        checked[pid] = value
    return checked


def make_initial_request(
    target: TargetBinding,
    admission: Admission,
    source: Discovery,
    *,
    inventory: Inventory,
    question: str,
    scenario: str,
    observations: Mapping[str, object] | None = None,
) -> InitialRequest:
    if not isinstance(admission, Admission):
        raise Error(
            "admission_required", "vocabulary readiness is not candidate dispatch authority"
        )
    admission = Admission.model_validate(admission.model_dump(mode="json"))
    inventory = Inventory.model_validate(inventory.model_dump(mode="json"))
    validate_parent(source, inventory)
    ready = admission.readiness
    if (
        target != source.target
        or ready.target_binding_sha256 != digest(target)
        or ready.source_request_sha256 != source.request_sha256
        or ready.source_inventory_sha256 != digest(inventory)
    ):
        raise Error("target_binding", "initial request source/program/stage binding changed")
    declarations = [p.model_dump(mode="json") for p in ready.vocabulary.symbols]
    checked = validate_observations(inventory, observations or {})
    by_id = {p.predicate_id: p for p in inventory.predicates}
    observation_rules = tuple(
        FormulaRule(
            rule_id="sf_observation_" + pid,
            assertion=Expr(
                op=ExprOp.EQ,
                left=Expr.ref(by_id[pid].symbol_id),
                right=Expr.boolean(value) if type(value) is bool else Expr.integer(value),
            ),
        )
        for pid, value in sorted(checked.items())
    )
    mandatory = compile_mandatory_rules(target, inventory) + observation_rules
    declarations.append(
        dict(
            symbol_id=target.output_symbol_id,
            sort="Bool",
            role="decision",
            description=target.output_description,
        )
    )
    skeleton = v2.validate_neutral_formula_skeleton(
        dict(
            declarations=declarations,
            rules=[r.model_dump(mode="json") for r in mandatory],
            premise=Expr.boolean(True).model_dump(mode="json"),
            query=target.query.model_dump(mode="json"),
            outputs=[target.output_symbol_id],
            interpretation="Scoped source-derived neutral skeleton.",
        )
    )
    return sealed(
        InitialRequest,
        dict(
            protocol=PROTOCOL,
            phase="initial_generation",
            target_sha256=target.target_sha256,
            target_binding_sha256=digest(target),
            source_request_sha256=source.request_sha256,
            source_admission_sha256=admission.admission_sha256,
            vocabulary_sha256=digest(ready.vocabulary),
            fixed_query=target.query.model_dump(mode="json"),
            declarations=[d.model_dump(mode="json") for d in skeleton.declarations],
            source_predicates=[p.model_dump(mode="json") for p in inventory.predicates],
            scope_projection=project_scope(target, inventory).model_dump(mode="json"),
            acquisition_relations=[
                r.model_dump(mode="json") for r in inventory.acquisition_relations
            ],
            operative_requirements=[
                r.model_dump(mode="json")
                for r in inventory.requirements
                if r.requirement_id in ready.operative_requirement_ids
            ],
            mandatory_rules=[r.model_dump(mode="json") for r in mandatory],
            observations=checked,
            formula_schema=FormulaReply.model_json_schema(),
            public=dict(policy_text=source.policy_text, question=question, scenario=scenario),
        ),
        "request_sha256",
    )


def validate_initial_formula(initial: InitialRequest, raw: Mapping[str, Any]) -> FormulaReply:
    """Candidate boundary; does not certify source fidelity or answer release."""
    initial = InitialRequest.model_validate(initial.model_dump(mode="json"))
    formula = v2.validate_neutral_formula_skeleton(raw)
    if (
        formula.declarations != initial.declarations
        or formula.query != initial.fixed_query
        or formula.outputs != (initial.fixed_query.symbol_id,)
    ):
        raise Error("initial_binding", "candidate changed declarations, target or outputs")
    ids = [r.rule_id for r in formula.rules]
    unique(ids, "candidate rule")
    rules = {r.rule_id: r for r in formula.rules}
    if any(rules.get(r.rule_id) != r for r in initial.mandatory_rules):
        raise Error("mandatory_rule", "candidate omitted or changed a source/domain rule")
    primitive = {p.symbol_id for p in initial.source_predicates if p.semantic_kind == "observation"}
    if not v2.refs(formula.premise) <= primitive:
        raise Error(
            "observation_role",
            "candidate premise may not ground actions, results or derived conclusions",
        )
    _validate_observation_premise(initial, formula.premise)
    return formula


def _validate_observation_premise(initial: InitialRequest, premise: Expr) -> None:
    # Lazy solver import: discovery/review/schema parsing stay solver-free.
    # Check only observation consistency and domains, never eligibility rules.
    import z3

    from app.compiler.z3_compiler import Z3Context, compile_expr

    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    context = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in initial.source_predicates},
        enums={},
    )
    solver = z3.Solver()
    solver.set(timeout=1000)
    solver.add(compile_expr(premise, context))
    for rule in initial.mandatory_rules:
        if rule.rule_id.startswith(("sf_domain_", "sf_observation_")):
            solver.add(compile_expr(rule.assertion, context))
    status = solver.check()
    if status == z3.unsat:
        raise Error(
            "observation_domain",
            "candidate observations contradict their domains or supplied observations",
        )
    if status != z3.sat:
        raise Error("observation_unknown", "observation consistency could not be established")


def make_registration(initial: InitialRequest, raw: bytes) -> Registration:
    if raw != canonical_bytes(initial):
        raise Error("request_encoding", "registration requires canonical initial bytes")
    body = {
        name: getattr(initial, name)
        for name in [
            "target_sha256",
            "target_binding_sha256",
            "source_request_sha256",
            "source_admission_sha256",
            "vocabulary_sha256",
            "request_sha256",
        ]
    }
    body.update(
        protocol=PROTOCOL,
        phase="initial_generation",
        request_bytes_sha256=v2.bytes_digest(raw),
        attempt_budget=1,
    )
    return sealed(Registration, body, "registration_sha256")


def preflight_dispatch(
    *, target: TargetBinding, payloads: Mapping[str, bytes], expected_hashes: Mapping[str, str]
) -> dict[str, Any]:
    models: dict[str, type[Record]] = {
        "source_request": Discovery,
        "inventory": Inventory,
        "review_request": ReviewRequest,
        "review": Review,
        "initial_request": InitialRequest,
        "registration": Registration,
    }
    if set(payloads) != set(models) or set(expected_hashes) != set(models):
        raise Error(
            "byte_binding", "exactly six scoped dispatch parents and trusted hashes are required"
        )
    parsed: dict[str, Any] = {}
    for key, model in models.items():
        v2._trusted_hash(payloads[key], expected_hashes[key], key)
        parsed[key] = model.model_validate(v2._strict_object(payloads[key], key))
    admission = admit_source(
        target,
        parsed["source_request"],
        parsed["inventory"],
        parsed["review_request"],
        parsed["review"],
    )
    initial = parsed["initial_request"]
    expected = make_initial_request(
        target,
        admission,
        parsed["source_request"],
        inventory=parsed["inventory"],
        question=initial.public.question,
        scenario=initial.public.scenario,
        observations=initial.observations,
    )
    if initial != expected or parsed["registration"] != make_registration(
        expected, payloads["initial_request"]
    ):
        raise Error("initial_binding", "scoped initial/registration is not code-derived")
    return dict(
        status="ready",
        protocol=PROTOCOL,
        admission_sha256=admission.admission_sha256,
        trusted_hashes=dict(expected_hashes),
        release_authority=False,
    )
