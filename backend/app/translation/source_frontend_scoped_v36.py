"""V3.6 guarded-route lowering into conditional requirements.

This successor is prospective and leaves V3.5 immutable.  It accepts the same
source authoring inventory, but when an acquisition relation contains explicit
unresolved derived Boolean policy state that is owned by a source gap, the
relation is moved into a native requirement:

* enables:  exists(Boolean actions, condition) => feasibility
* necessary: feasibility => condition

Unknown policy state is never guessed or substituted.  Original authoring and
gap records remain frozen, native gaps are deterministically rewired, and a
code-owned neutral necessary anchor is introduced only when removing guarded
relations would otherwise erase the acquisition identity from the native
schema.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend as v2
from app.translation import source_frontend_scoped as v33
from app.translation import source_frontend_scoped_v34 as v34
from app.translation import source_frontend_scoped_v35 as v35
from app.translation.formula_models import FormulaRule

PROTOCOL: Literal["source-formula-authoring-v3.6"] = "source-formula-authoring-v3.6"
LOWERING_PROTOCOL: Literal["source-contract-lowering-v2"] = "source-contract-lowering-v2"
REVIEW_PROTOCOL: Literal["source-contract-lowered-review-v2"] = "source-contract-lowered-review-v2"
Record = v33.Record
Error = v33.Error
canonical_bytes, digest = v33.canonical_bytes, v33.digest
ID, HASH = v33.ID, v33.HASH

# The authoring language is intentionally unchanged from V3.5.  Only the
# deterministic compiler beneath it is versioned here.
AuthoringInventory = v35.AuthoringInventory
QuantitySemantics = v35.QuantitySemantics
DefinitionSubstitution = v35.DefinitionSubstitution
RouteRewrite = v35.RouteRewrite
QuantityDomainRule = v35.QuantityDomainRule


class AuthoringRequest(Record):
    protocol: Literal["source-formula-authoring-v3.6"] = PROTOCOL
    phase: Literal["source_authoring"] = "source_authoring"
    source_request_sha256: str = Field(pattern=HASH)
    target: v33.TargetBinding
    source_sha256: str = Field(pattern=HASH)
    citation_catalog_sha256: str = Field(pattern=HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[v2.SourceCitation, ...] = Field(min_length=1)
    inventory_schema: dict[str, Any]
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> AuthoringRequest:
        source = v33.make_source_request(
            self.target,
            policy_text=self.policy_text,
            citation_catalog=[x.model_dump(mode="json") for x in self.citation_catalog],
        )
        if self.source_request_sha256 != source.request_sha256:
            raise ValueError("authoring request source snapshot changed")
        if (
            self.source_sha256 != source.source_sha256
            or self.citation_catalog_sha256 != source.citation_catalog_sha256
        ):
            raise ValueError("authoring source or citation binding changed")
        if self.inventory_schema != v35.authoring_inventory_schema(self.target):
            raise ValueError("authoring inventory schema changed")
        v33.check_hash(self, "request_sha256")
        return self


class GuardedRouteLowering(Record):
    relation_id: str = Field(pattern=ID)
    normalized_requirement_id: str = Field(pattern=ID)
    direction: Literal["enables", "necessary"]
    original_relation: v34.AuthoringAcquisitionRelation
    original_relation_sha256: str = Field(pattern=HASH)
    constant_lowered_condition: Expr
    projected_condition: Expr
    normalized_assertion: Expr
    normalized_assertion_sha256: str = Field(pattern=HASH)
    unresolved_policy_predicate_ids: tuple[str, ...] = Field(min_length=1)
    action_predicate_ids: tuple[str, ...] = ()
    gap_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def hashes(self) -> GuardedRouteLowering:
        if self.original_relation_sha256 != digest(self.original_relation):
            raise ValueError("guarded route original hash changed")
        if self.normalized_assertion_sha256 != digest(self.normalized_assertion):
            raise ValueError("guarded route normalized assertion hash changed")
        v33.unique(list(self.unresolved_policy_predicate_ids), "guarded route policy predicate")
        v33.unique(list(self.action_predicate_ids), "guarded route action predicate")
        v33.unique(list(self.gap_ids), "guarded route gap")
        return self


class GapRewrite(Record):
    gap_id: str = Field(pattern=ID)
    removed_relation_ids: tuple[str, ...] = Field(min_length=1)
    added_requirement_ids: tuple[str, ...] = Field(min_length=1)
    added_carrier_relation_ids: tuple[str, ...] = ()
    original_gap_sha256: str = Field(pattern=HASH)
    native_gap_sha256: str = Field(pattern=HASH)


class NeutralAnchor(Record):
    relation_id: str = Field(pattern=ID)
    program_id: str = Field(pattern=ID)
    eligibility_predicate_id: str = Field(pattern=ID)
    feasibility_predicate_id: str = Field(pattern=ID)
    result_predicate_id: str = Field(pattern=ID)
    source_relation_ids: tuple[str, ...] = Field(min_length=1)


class GuardGapDiagnostic(Record):
    relation_id: str = Field(pattern=ID)
    normalized_requirement_id: str = Field(pattern=ID)
    gap_ids: tuple[str, ...] = Field(min_length=1)
    explicit_policy_predicate_ids: tuple[str, ...] = Field(min_length=1)
    status: Literal["guard_preserved_unknown"] = "guard_preserved_unknown"


class EquivalenceCheck(Record):
    relation_id: str = Field(pattern=ID)
    normalized_requirement_id: str = Field(pattern=ID)
    assertion_requirement_ids: tuple[str, ...] = ()
    context_status: Literal["sat"] = "sat"
    expected: Literal["unsat"] = "unsat"
    observed: Literal["unsat"] = "unsat"


class LoweringFreeze(Record):
    protocol: Literal["source-contract-lowering-v2"] = LOWERING_PROTOCOL
    phase: Literal["inventory_lowering_freeze"] = "inventory_lowering_freeze"
    source_request_sha256: str = Field(pattern=HASH)
    authoring_request_sha256: str = Field(pattern=HASH)
    raw_response_sha256: str = Field(pattern=HASH)
    authored_inventory: AuthoringInventory
    authored_inventory_sha256: str = Field(pattern=HASH)
    normalized_authoring_inventory: v34.AuthoringInventory
    normalized_authoring_inventory_sha256: str = Field(pattern=HASH)
    substituted_definitions: tuple[DefinitionSubstitution, ...] = ()
    route_rewrites: tuple[RouteRewrite, ...] = ()
    guarded_route_lowerings: tuple[GuardedRouteLowering, ...] = ()
    gap_rewrites: tuple[GapRewrite, ...] = ()
    neutral_anchors: tuple[NeutralAnchor, ...] = ()
    quantity_domain_rules: tuple[QuantityDomainRule, ...] = ()
    legacy_grant_gap_diagnostics: tuple[v35.GrantGapDiagnostic, ...] = ()
    guard_gap_diagnostics: tuple[GuardGapDiagnostic, ...] = ()
    definition_equivalence_checks: tuple[v35.EquivalenceCheck, ...] = ()
    equivalence_checks: tuple[EquivalenceCheck, ...] = ()
    native_inventory: v33.Inventory
    native_inventory_sha256: str = Field(pattern=HASH)
    derived_references: v34.DerivedReferences
    freeze_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> LoweringFreeze:
        if self.authored_inventory_sha256 != digest(self.authored_inventory):
            raise ValueError("authored inventory hash changed")
        if self.normalized_authoring_inventory_sha256 != digest(
            self.normalized_authoring_inventory
        ):
            raise ValueError("normalized authoring inventory hash changed")
        if self.native_inventory_sha256 != digest(self.native_inventory):
            raise ValueError("native inventory hash changed")
        if self.native_inventory.source_request_sha256 != self.source_request_sha256:
            raise ValueError("lowered native inventory belongs to another source")
        v33.check_hash(self, "freeze_sha256")
        return self


class ReviewResponse(Record):
    request_sha256: str = Field(pattern=HASH)
    source_review: v33.Review


class ReviewRequest(Record):
    protocol: Literal["source-contract-lowered-review-v2"] = REVIEW_PROTOCOL
    source_request_sha256: str = Field(pattern=HASH)
    lowering_freeze: LoweringFreeze
    native_review_request: v33.ReviewRequest
    review_schema: dict[str, Any]
    review_contract: Literal[
        "Review the native inventory against the complete source and frozen original/normalized route lineage. Guard lowering preserves unresolved policy symbols; generated requirements and neutral anchors are compiler artifacts, not new source permissions. Quantity roles, gap ownership and effect restrictions require independent review."
    ]
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        if self.review_schema != ReviewResponse.model_json_schema():
            raise ValueError("guarded-route review schema changed")
        if self.native_review_request.source_request.request_sha256 != self.source_request_sha256:
            raise ValueError("native review packet belongs to another source")
        if self.native_review_request.source_inventory != self.lowering_freeze.native_inventory:
            raise ValueError("native review packet differs from lowering freeze")
        v33.check_hash(self, "request_sha256")
        return self


def make_authoring_request(source: v33.Discovery) -> AuthoringRequest:
    source = v33.Discovery.model_validate(source.model_dump(mode="json"))
    return v33.sealed(
        AuthoringRequest,
        dict(
            protocol=PROTOCOL,
            phase="source_authoring",
            source_request_sha256=source.request_sha256,
            target=source.target.model_dump(mode="json"),
            source_sha256=source.source_sha256,
            citation_catalog_sha256=source.citation_catalog_sha256,
            policy_text=source.policy_text,
            citation_catalog=[x.model_dump(mode="json") for x in source.citation_catalog],
            inventory_schema=v35.authoring_inventory_schema(source.target),
        ),
        "request_sha256",
    )


def _mandatory_positive_symbols(term: Expr) -> set[str]:
    if term.op == ExprOp.REF and term.symbol_id is not None:
        return {term.symbol_id}
    if term.op == ExprOp.AND:
        return set().union(*(_mandatory_positive_symbols(arg) for arg in term.args))
    if term.op == ExprOp.OR and term.args:
        return set.intersection(*(_mandatory_positive_symbols(arg) for arg in term.args))
    return set()


def _conjunction(symbols: list[str]) -> Expr:
    terms = tuple(Expr.ref(symbol) for symbol in symbols)
    if not terms:
        return Expr.boolean(True)
    if len(terms) == 1:
        return terms[0]
    return Expr(op=ExprOp.AND, args=terms)


def _definition_partition(
    source: v33.Discovery, authored: AuthoringInventory
) -> tuple[
    dict[str, bool],
    tuple[DefinitionSubstitution, ...],
    tuple[RouteRewrite, ...],
    dict[str, tuple[str, ...]],
]:
    """Lower exact constants but preserve gap-owned unknown derived route state."""
    # Fail duplicate predicate identities/symbols before any rewrite decision.
    _by_id, _symbol_to_id = v34._predicate_maps(v35._v34_inventory(authored))
    by_symbol = {p.symbol_id: p for p in authored.predicates}
    predicates = {p.predicate_id: p for p in authored.predicates}
    known_quotes = {q.citation_id for q in source.citation_catalog}
    exception_targets = {
        link.requirement_id
        for requirement in authored.requirements
        if requirement.kind == "exception"
        for link in requirement.exception_links
    }
    values: dict[str, bool] = {}
    substitutions: dict[str, DefinitionSubstitution] = {}
    unresolved: dict[str, tuple[str, ...]] = {}

    for relation in authored.acquisition_relations:
        for pid in (
            relation.eligibility_predicate_id,
            relation.feasibility_predicate_id,
            relation.result_predicate_id,
        ):
            if pid not in predicates:
                raise Error(
                    "route_binding", "acquisition relation names an unknown outcome predicate"
                )
        used = v2.refs(relation.condition)
        unknown = used - set(by_symbol)
        if unknown:
            raise Error(
                "route_binding",
                "acquisition condition uses unbound symbols: " + ", ".join(sorted(unknown)),
            )
        v2._require_boolean(relation.condition, authored.predicates, "acquisition condition")
        eligibility_symbol = predicates[relation.eligibility_predicate_id].symbol_id
        action_symbols = {p.symbol_id for p in authored.predicates if p.semantic_kind == "action"}
        observation_symbols = {
            p.symbol_id for p in authored.predicates if p.semantic_kind == "observation"
        }
        if relation.direction == "enables" and eligibility_symbol not in used:
            raise Error("route_shape", "enabling acquisition conditions must require eligibility")
        if relation.direction == "necessary" and used & action_symbols:
            raise Error("route_shape", "necessary acquisition conditions must be action-free")
        action_ids = [
            p.predicate_id
            for p in authored.predicates
            if p.semantic_kind == "action" and p.symbol_id in used
        ]
        if len(action_ids) > 6:
            raise Error("route_shape", "acquisition action projection exceeds the native bound")

        extras = used - action_symbols - observation_symbols - {eligibility_symbol}
        for symbol in sorted(extras):
            predicate = by_symbol[symbol]
            if predicate.predicate_id in {
                relation.eligibility_predicate_id,
                relation.feasibility_predicate_id,
                relation.result_predicate_id,
            }:
                raise Error("route_shape", "acquisition outcome identities cannot guard routes")
            if predicate.semantic_kind != "derived" or predicate.sort != "Bool":
                raise Error(
                    "route_shape",
                    "only derived Boolean policy state may extend native acquisition conditions",
                )
            owners = [
                requirement
                for requirement in authored.requirements
                if requirement.kind == "definition"
                and requirement.assertion.op == ExprOp.EQ
                and symbol in v2.refs(requirement.assertion)
            ]
            literal_owners = [(r, v35._literal_definition(r.assertion)) for r in owners]
            literal_owners = [
                (r, item) for r, item in literal_owners if item is not None and item[0] == symbol
            ]
            if literal_owners:
                literal_values = {item[1] for _, item in literal_owners if item is not None}
                if len(literal_owners) != 1 or len(literal_values) != 1:
                    raise Error("definition_conflict", "conflicting Boolean constant definitions")
                if len(owners) != 1:
                    raise Error(
                        "definition_ownership",
                        "derived route constant has multiple definition owners",
                    )
                requirement, literal = literal_owners[0]
                assert literal is not None
                if not isinstance(requirement.applies_when, v2.UnconditionalGuard):
                    raise Error(
                        "definition_lowering", "conditional policy constants cannot be lowered"
                    )
                if requirement.requirement_id in exception_targets:
                    raise Error(
                        "definition_lowering",
                        "exception-modified policy constants cannot be lowered",
                    )
                if (
                    requirement.scope.program_id != relation.scope.program_id
                    or requirement.scope.stage not in {"eligibility", "acquisition"}
                ):
                    raise Error(
                        "definition_scope",
                        "policy constant definition has incompatible program/stage scope",
                    )
                if (
                    relation.scope.program_id == source.target.program_id
                    and relation.scope.stage in source.target.stages
                    and requirement.scope.stage not in source.target.stages
                ):
                    raise Error(
                        "definition_scope",
                        "operative route lowering cannot assume a contextual definition",
                    )
                if not set(requirement.source_quote_ids) <= known_quotes:
                    raise Error(
                        "definition_citation",
                        "policy constant definition lacks owned source citations",
                    )
                value = literal[1]
                if symbol in values and values[symbol] != value:
                    raise Error("definition_conflict", "conflicting Boolean constant definitions")
                values[symbol] = value
                substitutions[symbol] = DefinitionSubstitution(
                    requirement_id=requirement.requirement_id,
                    predicate_id=predicate.predicate_id,
                    symbol_id=symbol,
                    bool_value=value,
                    scope=requirement.scope,
                    source_quote_ids=requirement.source_quote_ids,
                    assertion_sha256=digest(requirement.assertion),
                )
                continue
            if owners:
                raise Error(
                    "definition_lowering",
                    "nonconstant derived route definitions cannot be reclassified as unknown policy state",
                )
            gap_ids = tuple(
                sorted(
                    gap.gap_id
                    for gap in authored.gaps
                    if predicate.predicate_id in gap.predicate_ids
                    and relation.relation_id in gap.acquisition_relation_ids
                )
            )
            if not gap_ids:
                raise Error(
                    "guard_gap",
                    "unlowerable derived route state must be explicitly owned by a gap linked to that route",
                )
            unresolved.setdefault(relation.relation_id, ())
            unresolved[relation.relation_id] = tuple(
                sorted(set(unresolved[relation.relation_id]) | {predicate.predicate_id})
            )

    rewrites: list[RouteRewrite] = []
    for relation in authored.acquisition_relations:
        used_values = {
            symbol: value
            for symbol, value in values.items()
            if symbol in v2.refs(relation.condition)
        }
        if not used_values:
            continue
        lowered = v35._substitute_booleans(relation.condition, used_values)
        rewrites.append(
            RouteRewrite(
                relation_id=relation.relation_id,
                substituted_requirement_ids=tuple(
                    sorted(substitutions[symbol].requirement_id for symbol in used_values)
                ),
                original_condition=relation.condition,
                lowered_condition=lowered,
                original_condition_sha256=digest(relation.condition),
                lowered_condition_sha256=digest(lowered),
            )
        )
    return (
        values,
        tuple(substitutions[s] for s in sorted(substitutions)),
        tuple(rewrites),
        unresolved,
    )


def _preflight_original(
    source: v33.Discovery,
    authored: AuthoringInventory,
    rewrites: tuple[RouteRewrite, ...],
    unresolved: Mapping[str, tuple[str, ...]],
) -> None:
    """Validate every source-owned field before rewriting unsupported route conditions."""
    lowered = v35._lowered_authoring(authored, rewrites)
    by_symbol = {p.symbol_id: p for p in authored.predicates}
    sanitized: list[dict[str, Any]] = []
    for relation in lowered.acquisition_relations:
        if relation.relation_id not in unresolved:
            sanitized.append(relation.model_dump(mode="json"))
            continue
        body = relation.model_dump(mode="json")
        # This is only a structural validation view. Preserve typed numeric
        # comparisons and action expressions; conjoining raw Int references
        # would turn a valid original Boolean condition into an invalid one.
        body["condition"] = v35._substitute_booleans(
            relation.condition,
            {
                by_symbol[s].symbol_id: True
                for s in v2.refs(relation.condition)
                if by_symbol[s].predicate_id in unresolved[relation.relation_id]
            },
        ).model_dump(mode="json")
        sanitized.append(body)
    preflight = v34.AuthoringInventory.model_validate(
        {
            **lowered.model_dump(mode="json", exclude={"acquisition_relations"}),
            "acquisition_relations": sanitized,
        }
    )
    # This unchanged native compiler checks source/target hashes, citations,
    # ownership, stage/program links, action bounds, outcome identities and all
    # requirement/guard expression references before any route is moved.
    v34.compile_authoring_inventory(source, preflight)


def _route_lowerings(
    authored: AuthoringInventory,
    lowered: v34.AuthoringInventory,
    unresolved: Mapping[str, tuple[str, ...]],
) -> tuple[GuardedRouteLowering, ...]:
    predicates = {p.predicate_id: p for p in authored.predicates}
    original = {r.relation_id: r for r in authored.acquisition_relations}
    result: list[GuardedRouteLowering] = []
    existing_requirement_ids = {r.requirement_id for r in authored.requirements}
    for relation in lowered.acquisition_relations:
        policy_ids = unresolved.get(relation.relation_id)
        if not policy_ids:
            continue
        policy_symbols = {predicates[pid].symbol_id for pid in policy_ids}
        if not policy_symbols <= _mandatory_positive_symbols(relation.condition):
            raise Error(
                "guard_gap",
                "unresolved policy guards must be mandatory positive conjuncts of the original guarded route",
            )
        requirement_id = "lowered_route_" + relation.relation_id
        if requirement_id in existing_requirement_ids:
            raise Error(
                "route_lowering_id_collision",
                "generated guarded-route requirement identity collides with source inventory",
            )
        existing_requirement_ids.add(requirement_id)
        action_ids = tuple(
            sorted(
                p.predicate_id
                for p in authored.predicates
                if p.semantic_kind == "action" and p.symbol_id in v2.refs(relation.condition)
            )
        )
        if relation.direction == "necessary" and action_ids:
            raise Error("route_shape", "necessary guarded routes must remain action-free")
        projected = (
            v33.existential_actions(
                relation.condition, tuple(predicates[pid].symbol_id for pid in action_ids)
            )
            if relation.direction == "enables"
            else relation.condition
        )
        feasible = Expr.ref(predicates[relation.feasibility_predicate_id].symbol_id)
        # Boolean projection is an OR of action assignments. Preserve the
        # already-proved mandatory policy guards explicitly at the outer AND
        # so the unchanged native grant/gap validator can inspect them too.
        guarded_projected = Expr(
            op=ExprOp.AND,
            args=tuple(Expr.ref(symbol) for symbol in sorted(policy_symbols)) + (projected,),
        )
        assertion = Expr(
            op=ExprOp.IMPLIES,
            antecedent=guarded_projected if relation.direction == "enables" else feasible,
            consequent=feasible if relation.direction == "enables" else projected,
        )
        gap_ids = tuple(
            sorted(
                gap.gap_id
                for gap in authored.gaps
                if relation.relation_id in gap.acquisition_relation_ids
                and bool(set(gap.predicate_ids) & set(policy_ids))
            )
        )
        if not gap_ids:
            raise Error("guard_gap", "guarded route has no gap owning its unresolved policy state")
        result.append(
            GuardedRouteLowering(
                relation_id=relation.relation_id,
                normalized_requirement_id=requirement_id,
                direction=relation.direction,
                original_relation=original[relation.relation_id],
                original_relation_sha256=digest(original[relation.relation_id]),
                constant_lowered_condition=relation.condition,
                projected_condition=projected,
                normalized_assertion=assertion,
                normalized_assertion_sha256=digest(assertion),
                unresolved_policy_predicate_ids=policy_ids,
                action_predicate_ids=action_ids,
                gap_ids=gap_ids,
                source_quote_ids=relation.source_quote_ids,
            )
        )
    return tuple(result)


def _normalize_inventory(
    authored: AuthoringInventory,
    lowered: v34.AuthoringInventory,
    route_lowerings: tuple[GuardedRouteLowering, ...],
) -> tuple[v34.AuthoringInventory, tuple[GapRewrite, ...], tuple[NeutralAnchor, ...]]:
    if not route_lowerings:
        return lowered, (), ()
    moved = {x.relation_id: x for x in route_lowerings}
    requirements = [r.model_dump(mode="json") for r in lowered.requirements]
    for item in route_lowerings:
        requirements.append(
            v34.AuthoringRequirement(
                requirement_id=item.normalized_requirement_id,
                kind="constraint",
                assertion=item.normalized_assertion,
                applies_when=v2.UnconditionalGuard(),
                source_quote_ids=item.source_quote_ids,
                interpretation=(
                    "Compiler-normalized guarded acquisition relation; preserves the frozen source route and unknown policy guard without adding permission."
                ),
                scope=item.original_relation.scope,
                exception_links=(),
            ).model_dump(mode="json")
        )

    remaining = [
        r.model_dump(mode="json")
        for r in lowered.acquisition_relations
        if r.relation_id not in moved
    ]
    relation_ids = {r["relation_id"] for r in remaining}
    existing_requirement_ids = {r["requirement_id"] for r in requirements}
    if len(existing_requirement_ids) != len(requirements):
        raise Error(
            "route_lowering_id_collision", "normalized requirement identities are not unique"
        )

    groups: dict[tuple[str, str, str, str], list[GuardedRouteLowering]] = defaultdict(list)
    for item in route_lowerings:
        relation = item.original_relation
        groups[
            (
                relation.scope.program_id,
                relation.eligibility_predicate_id,
                relation.feasibility_predicate_id,
                relation.result_predicate_id,
            )
        ].append(item)

    anchors: list[NeutralAnchor] = []
    carrier_for_old: dict[str, str] = {}
    for (program_id, eligibility, feasibility, result), items in sorted(groups.items()):
        matching_identity = any(
            r["scope"]["program_id"] == program_id
            and r["eligibility_predicate_id"] == eligibility
            and r["feasibility_predicate_id"] == feasibility
            and r["result_predicate_id"] == result
            for r in remaining
        )
        if matching_identity and any(
            r["scope"]["program_id"] == program_id and r["direction"] == "enables"
            for r in remaining
        ):
            continue
        anchor_id = "lowered_anchor_" + program_id
        if sum(key[0] == program_id for key in groups) > 1:
            anchor_id += "_" + digest((program_id, eligibility, feasibility, result))[:12]
        if anchor_id in relation_ids or anchor_id in {
            r.relation_id for r in lowered.acquisition_relations
        }:
            raise Error(
                "route_lowering_id_collision",
                "generated neutral anchor identity collides with source inventory",
            )
        requirement_ids = sorted(
            set().union(*(set(x.original_relation.requirement_ids) for x in items))
        )
        source_quotes = sorted(set().union(*(set(x.source_quote_ids) for x in items)))
        remaining.append(
            v34.AuthoringAcquisitionRelation(
                relation_id=anchor_id,
                scope=items[0].original_relation.scope,
                direction="necessary",
                eligibility_predicate_id=eligibility,
                feasibility_predicate_id=feasibility,
                result_predicate_id=result,
                condition=Expr.boolean(True),
                requirement_ids=tuple(requirement_ids),
                source_quote_ids=tuple(source_quotes),
                interpretation=(
                    "Code-owned neutral acquisition identity anchor created after guarded routes were normalized into requirements; feasibility implies true and no permission is added."
                ),
            ).model_dump(mode="json")
        )
        relation_ids.add(anchor_id)
        anchors.append(
            NeutralAnchor(
                relation_id=anchor_id,
                program_id=program_id,
                eligibility_predicate_id=eligibility,
                feasibility_predicate_id=feasibility,
                result_predicate_id=result,
                source_relation_ids=tuple(sorted(x.relation_id for x in items)),
            )
        )
        for item in items:
            carrier_for_old[item.relation_id] = anchor_id

    gaps: list[dict[str, Any]] = []
    rewrites: list[GapRewrite] = []
    for gap in lowered.gaps:
        removed = tuple(sorted(rid for rid in gap.acquisition_relation_ids if rid in moved))
        body = gap.model_dump(mode="json")
        if removed:
            added_requirements = tuple(
                sorted(moved[rid].normalized_requirement_id for rid in removed)
            )
            body["acquisition_relation_ids"] = sorted(
                rid for rid in gap.acquisition_relation_ids if rid not in moved
            )
            added_carriers = tuple(
                sorted({carrier_for_old[rid] for rid in removed if rid in carrier_for_old})
            )
            body["acquisition_relation_ids"] = sorted(
                set(body["acquisition_relation_ids"]) | set(added_carriers)
            )
            body["requirement_ids"] = sorted(set(gap.requirement_ids) | set(added_requirements))
            native_gap = v33.PolicyGap.model_validate(body)
            rewrites.append(
                GapRewrite(
                    gap_id=gap.gap_id,
                    removed_relation_ids=removed,
                    added_requirement_ids=added_requirements,
                    added_carrier_relation_ids=added_carriers,
                    original_gap_sha256=digest(gap),
                    native_gap_sha256=digest(native_gap),
                )
            )
            gaps.append(native_gap.model_dump(mode="json"))
        else:
            gaps.append(body)

    raw = lowered.model_dump(mode="json", exclude={"requirements", "gaps", "acquisition_relations"})
    raw["requirements"] = requirements
    raw["gaps"] = gaps
    raw["acquisition_relations"] = remaining
    normalized = v34.AuthoringInventory.model_validate(raw)
    return normalized, tuple(rewrites), tuple(anchors)


def _is_original_complete_plan_implication(
    requirement: v33.Requirement,
    item: GuardedRouteLowering,
    predicates: Mapping[str, v33.Predicate],
) -> bool:
    """Identify the exact source implication represented by a moved enabling route."""
    relation = item.original_relation
    assertion = requirement.assertion
    return bool(
        relation.direction == "enables"
        and requirement.scope == relation.scope
        and requirement.applies_when.kind == "unconditional"
        and not requirement.exception_links
        and requirement.kind != "exception"
        and requirement.requirement_id in relation.requirement_ids
        and assertion.op == ExprOp.IMPLIES
        and assertion.antecedent == relation.condition
        and assertion.consequent is not None
        and assertion.consequent.op == ExprOp.REF
        and assertion.consequent.symbol_id
        == predicates[relation.feasibility_predicate_id].symbol_id
    )


def _check_unknown_guards(
    source: v33.Discovery,
    native: v33.Inventory,
    route_lowerings: tuple[GuardedRouteLowering, ...],
    quantity_rules: tuple[QuantityDomainRule, ...],
    *,
    timeout_ms: int,
) -> tuple[GuardGapDiagnostic, ...]:
    if not route_lowerings:
        return ()
    import z3

    from app.compiler.z3_compiler import Z3Context, compile_expr

    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    context = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in native.predicates},
        enums={},
    )
    predicates = {p.predicate_id: p for p in native.predicates}
    generated = {x.normalized_requirement_id for x in route_lowerings if x.direction == "enables"}
    result: list[GuardGapDiagnostic] = []
    for item in route_lowerings:
        stages: set[v33.Stage] = (
            set(source.target.stages)
            if item.original_relation.scope.program_id == source.target.program_id
            else {"eligibility", "acquisition"}
        )
        solver = z3.Solver()
        solver.set(timeout=timeout_ms)
        check_target = v33.TargetBinding(
            target_sha256=source.target.target_sha256,
            output_symbol_id="sf_guarded_route_check",
            output_description="Internal guarded-route consistency check.",
            query=Expr.ref("sf_guarded_route_check"),
            program_id=item.original_relation.scope.program_id,
            stages=tuple(sorted(stages)),
            question_kind="policy_condition",
        )
        for rule in v33.compile_mandatory_rules(check_target, native):
            solver.add(compile_expr(rule.assertion, context))
        # Crucially exclude generated enabling requirements here: unresolved
        # state must be possible before using the consequence introduced by the
        # normalization itself.
        for requirement in native.requirements:
            if requirement.requirement_id in generated:
                continue
            if any(
                _is_original_complete_plan_implication(requirement, moved, predicates)
                for moved in route_lowerings
            ):
                # Do not prove an unresolved policy guard by assuming the same
                # complete-plan consequence that was normalized from the route.
                continue
            if (
                requirement.scope.program_id != item.original_relation.scope.program_id
                or requirement.scope.stage not in stages
            ):
                continue
            if requirement.exception_links or requirement.kind == "exception":
                raise Error(
                    "guard_gap",
                    "exception-modified guarded routes need a separately qualified compiler",
                )
            assertion = requirement.assertion
            if requirement.applies_when.kind == "conditional":
                assertion = Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=requirement.applies_when.expression,
                    consequent=assertion,
                )
            solver.add(compile_expr(assertion, context))
        for quantity_rule in quantity_rules:
            solver.add(compile_expr(quantity_rule.assertion, context))
        if solver.check() != z3.sat:
            raise Error(
                "guard_gap",
                "guarded-route source context must remain nonempty before case observations",
            )
        if item.direction == "enables":
            solver.push()
            solver.add(compile_expr(item.projected_condition, context))
            reachable = solver.check()
            solver.pop()
            if reachable != z3.sat:
                raise Error(
                    "guard_gap",
                    "guarded enabling plan must have a source-consistent witness before case observations",
                )
        for pid in item.unresolved_policy_predicate_ids:
            term = context.symbols[predicates[pid].symbol_id]
            for value in (term, z3.Not(term)):
                solver.push()
                solver.add(value)
                status = solver.check()
                solver.pop()
                if status != z3.sat:
                    raise Error(
                        "guard_gap",
                        "unresolved guarded-route permission must retain both source-consistent values before case observations",
                    )
        result.append(
            GuardGapDiagnostic(
                relation_id=item.relation_id,
                normalized_requirement_id=item.normalized_requirement_id,
                gap_ids=item.gap_ids,
                explicit_policy_predicate_ids=item.unresolved_policy_predicate_ids,
            )
        )
    return tuple(result)


def _equivalence_checks(
    authored: AuthoringInventory,
    substitutions: tuple[DefinitionSubstitution, ...],
    route_lowerings: tuple[GuardedRouteLowering, ...],
    *,
    timeout_ms: int,
) -> tuple[EquivalenceCheck, ...]:
    if not route_lowerings:
        return ()
    import z3

    from app.compiler.z3_compiler import Z3Context, compile_expr

    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    context = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in authored.predicates},
        enums={},
    )
    requirements = {r.requirement_id: r for r in authored.requirements}
    substitution_by_relation = {
        rewrite.relation_id: rewrite.substituted_requirement_ids
        for rewrite in _constant_rewrites(authored, substitutions)
    }
    predicates = {p.predicate_id: p for p in authored.predicates}
    result: list[EquivalenceCheck] = []
    for item in route_lowerings:
        solver = z3.Solver()
        solver.set(timeout=timeout_ms)
        assertion_ids = substitution_by_relation.get(item.relation_id, ())
        for rid in assertion_ids:
            solver.add(compile_expr(requirements[rid].assertion, context))
        if solver.check() != z3.sat:
            raise Error(
                "route_equivalence",
                "guarded-route equivalence context is empty under retained source definitions",
            )
        original = item.original_relation
        action_ids = tuple(
            p.predicate_id
            for p in authored.predicates
            if p.semantic_kind == "action" and p.symbol_id in v2.refs(original.condition)
        )
        projected = (
            v33.existential_actions(
                original.condition, tuple(predicates[pid].symbol_id for pid in action_ids)
            )
            if original.direction == "enables"
            else original.condition
        )
        feasible = Expr.ref(predicates[original.feasibility_predicate_id].symbol_id)
        expected = Expr(
            op=ExprOp.IMPLIES,
            antecedent=projected if original.direction == "enables" else feasible,
            consequent=feasible if original.direction == "enables" else projected,
        )
        solver.add(
            z3.Xor(
                compile_expr(expected, context),
                compile_expr(item.normalized_assertion, context),
            )
        )
        status = solver.check()
        if status != z3.unsat:
            raise Error(
                "route_equivalence",
                "native solver did not prove guarded-route conditional-requirement equivalence",
            )
        result.append(
            EquivalenceCheck(
                relation_id=item.relation_id,
                normalized_requirement_id=item.normalized_requirement_id,
                assertion_requirement_ids=assertion_ids,
            )
        )
    return tuple(result)


def _constant_rewrites(
    authored: AuthoringInventory,
    substitutions: tuple[DefinitionSubstitution, ...],
) -> tuple[RouteRewrite, ...]:
    values = {s.symbol_id: s.bool_value for s in substitutions}
    by_requirement = {s.symbol_id: s.requirement_id for s in substitutions}
    result: list[RouteRewrite] = []
    for relation in authored.acquisition_relations:
        used = sorted(set(v2.refs(relation.condition)) & set(values))
        if not used:
            continue
        lowered = v35._substitute_booleans(
            relation.condition, {symbol: values[symbol] for symbol in used}
        )
        result.append(
            RouteRewrite(
                relation_id=relation.relation_id,
                substituted_requirement_ids=tuple(
                    sorted(by_requirement[symbol] for symbol in used)
                ),
                original_condition=relation.condition,
                lowered_condition=lowered,
                original_condition_sha256=digest(relation.condition),
                lowered_condition_sha256=digest(lowered),
            )
        )
    return tuple(result)


def _reject_gap_guard_role_bypass(authored: AuthoringInventory) -> None:
    """A gap-owned route guard cannot be downgraded to an observation or action."""
    predicates = {p.predicate_id: p for p in authored.predicates}
    by_symbol = {p.symbol_id: p for p in authored.predicates}
    for relation in authored.acquisition_relations:
        used = v2.refs(relation.condition)
        used_ids = {by_symbol[s].predicate_id for s in used if s in by_symbol}
        for gap in authored.gaps:
            if relation.relation_id not in gap.acquisition_relation_ids:
                continue
            for pid in set(gap.predicate_ids) & used_ids:
                predicate = predicates[pid]
                if predicate.semantic_kind != "derived" or predicate.sort != "Bool":
                    raise Error(
                        "guard_gap",
                        "gap-owned acquisition guards must remain derived Boolean policy state, not observations, actions or results",
                    )
                if any(
                    requirement.kind == "definition"
                    and (literal := v35._literal_definition(requirement.assertion)) is not None
                    and literal[0] == predicate.symbol_id
                    for requirement in authored.requirements
                ):
                    raise Error(
                        "guard_gap",
                        "a gap-owned policy guard cannot be collapsed to a Boolean literal",
                    )


def _validate_legacy_gaps(
    source: v33.Discovery,
    native: v33.Inventory,
    route_lowerings: tuple[GuardedRouteLowering, ...],
    quantity_rules: tuple[QuantityDomainRule, ...],
) -> tuple[v35.GrantGapDiagnostic, ...]:
    if not native.gaps:
        return ()
    # Moving a guarded route never exempts sibling grants sharing its gap.
    return v35._grant_gap_checks(native, source=source, quantity_rules=quantity_rules)


def lower_authoring_inventory(
    source: v33.Discovery,
    authored: AuthoringInventory,
    *,
    equivalence_timeout_ms: int = 2000,
) -> tuple[
    v34.AuthoringInventory,
    v33.Inventory,
    v34.DerivedReferences,
    tuple[DefinitionSubstitution, ...],
    tuple[RouteRewrite, ...],
    tuple[GuardedRouteLowering, ...],
    tuple[GapRewrite, ...],
    tuple[NeutralAnchor, ...],
    tuple[QuantityDomainRule, ...],
    tuple[v35.GrantGapDiagnostic, ...],
    tuple[GuardGapDiagnostic, ...],
    tuple[v35.EquivalenceCheck, ...],
    tuple[EquivalenceCheck, ...],
]:
    if type(equivalence_timeout_ms) is not int or not 1 <= equivalence_timeout_ms <= 60_000:
        raise Error("solver_budget", "equivalence timeout must be an integer from 1 through 60000")
    source = v33.Discovery.model_validate(source.model_dump(mode="json"))
    authored = AuthoringInventory.model_validate(authored.model_dump(mode="json"))
    quantity_rules = v35._quantity_rules(source, authored)
    # V3.6 refuses semantic-role laundering before delegating ordinary cases
    # to the unchanged V3.5 compiler. Historical V3.5 replay still uses V3.5
    # directly and is therefore untouched.
    _reject_gap_guard_role_bypass(authored)

    # Reuse exact V3.5 lowering whenever no new guarded-route capability is
    # needed.  This also keeps the old blanket grant/gap check intact.
    try:
        (
            old_lowered,
            old_native,
            old_refs,
            substitutions,
            rewrites,
            old_quantity,
            _old_diagnostics,
            old_checks,
        ) = v35.lower_authoring_inventory(
            source, authored, equivalence_timeout_ms=equivalence_timeout_ms
        )
        return (
            old_lowered,
            old_native,
            old_refs,
            substitutions,
            rewrites,
            (),
            (),
            (),
            old_quantity,
            _old_diagnostics,
            (),
            old_checks,
            (),
        )
    except Error as error:
        if error.code not in {"definition_ownership", "definition_lowering", "grant_gap"}:
            raise

    _values, substitutions, rewrites, unresolved = _definition_partition(source, authored)
    if not unresolved:
        # A V3.5 semantic grant/gap failure without an actual guarded source
        # relation is not eligible for this new lineage.
        raise Error(
            "guard_gap",
            "V3.6 guarded-route lowering requires an explicit gap-owned derived policy guard in the original route",
        )
    _preflight_original(source, authored, rewrites, unresolved)
    lowered = v35._lowered_authoring(authored, rewrites)
    route_lowerings = _route_lowerings(authored, lowered, unresolved)
    normalized, gap_rewrites, anchors = _normalize_inventory(authored, lowered, route_lowerings)
    native, refs = v34.compile_authoring_inventory(source, normalized)
    legacy_diagnostics = _validate_legacy_gaps(source, native, route_lowerings, quantity_rules)
    definition_checks = v35._equivalence_checks(
        authored, substitutions, rewrites, timeout_ms=equivalence_timeout_ms
    )
    diagnostics = _check_unknown_guards(
        source,
        native,
        route_lowerings,
        quantity_rules,
        timeout_ms=equivalence_timeout_ms,
    )
    checks = _equivalence_checks(
        authored,
        substitutions,
        route_lowerings,
        timeout_ms=equivalence_timeout_ms,
    )
    return (
        normalized,
        native,
        refs,
        substitutions,
        rewrites,
        route_lowerings,
        gap_rewrites,
        anchors,
        quantity_rules,
        legacy_diagnostics,
        diagnostics,
        definition_checks,
        checks,
    )


def materialize_authoring_reply(
    source: v33.Discovery,
    request: AuthoringRequest,
    raw_response: bytes,
    *,
    equivalence_timeout_ms: int = 2000,
) -> LoweringFreeze:
    if request != make_authoring_request(source):
        raise Error("authoring_binding", "V3.6 authoring request is not code-derived from source")
    raw = v2._strict_object(raw_response, "V3.6 source author first response")
    authored = AuthoringInventory.model_validate(raw)
    (
        normalized,
        native,
        references,
        substitutions,
        rewrites,
        guarded,
        gap_rewrites,
        anchors,
        quantity_rules,
        legacy_diagnostics,
        diagnostics,
        definition_checks,
        checks,
    ) = lower_authoring_inventory(source, authored, equivalence_timeout_ms=equivalence_timeout_ms)
    return v33.sealed(
        LoweringFreeze,
        dict(
            protocol=LOWERING_PROTOCOL,
            phase="inventory_lowering_freeze",
            source_request_sha256=source.request_sha256,
            authoring_request_sha256=request.request_sha256,
            raw_response_sha256=v2.bytes_digest(raw_response),
            authored_inventory=authored.model_dump(mode="json"),
            authored_inventory_sha256=digest(authored),
            normalized_authoring_inventory=normalized.model_dump(mode="json"),
            normalized_authoring_inventory_sha256=digest(normalized),
            substituted_definitions=[x.model_dump(mode="json") for x in substitutions],
            route_rewrites=[x.model_dump(mode="json") for x in rewrites],
            guarded_route_lowerings=[x.model_dump(mode="json") for x in guarded],
            gap_rewrites=[x.model_dump(mode="json") for x in gap_rewrites],
            neutral_anchors=[x.model_dump(mode="json") for x in anchors],
            quantity_domain_rules=[x.model_dump(mode="json") for x in quantity_rules],
            legacy_grant_gap_diagnostics=[x.model_dump(mode="json") for x in legacy_diagnostics],
            guard_gap_diagnostics=[x.model_dump(mode="json") for x in diagnostics],
            definition_equivalence_checks=[x.model_dump(mode="json") for x in definition_checks],
            equivalence_checks=[x.model_dump(mode="json") for x in checks],
            native_inventory=native.model_dump(mode="json"),
            native_inventory_sha256=digest(native),
            derived_references=references.model_dump(mode="json"),
        ),
        "freeze_sha256",
    )


def verify_materialization(
    source: v33.Discovery,
    request: AuthoringRequest,
    raw_response: bytes,
    freeze: LoweringFreeze,
    *,
    equivalence_timeout_ms: int = 2000,
) -> None:
    replay = materialize_authoring_reply(
        source, request, raw_response, equivalence_timeout_ms=equivalence_timeout_ms
    )
    if replay != freeze:
        raise Error("authoring_replay", "frozen V3.6 lowering differs from exact replay")


def make_review_request(
    source: v33.Discovery,
    freeze: LoweringFreeze,
    *,
    authoring_request: AuthoringRequest,
    raw_response: bytes,
    equivalence_timeout_ms: int = 2000,
) -> ReviewRequest:
    freeze = LoweringFreeze.model_validate(freeze.model_dump(mode="json"))
    verify_materialization(
        source,
        authoring_request,
        raw_response,
        freeze,
        equivalence_timeout_ms=equivalence_timeout_ms,
    )
    native_request = v33.make_review_request(source, freeze.native_inventory)
    return v33.sealed(
        ReviewRequest,
        dict(
            protocol=REVIEW_PROTOCOL,
            source_request_sha256=source.request_sha256,
            lowering_freeze=freeze.model_dump(mode="json"),
            native_review_request=native_request.model_dump(mode="json"),
            review_schema=ReviewResponse.model_json_schema(),
            review_contract="Review the native inventory against the complete source and frozen original/normalized route lineage. Guard lowering preserves unresolved policy symbols; generated requirements and neutral anchors are compiler artifacts, not new source permissions. Quantity roles, gap ownership and effect restrictions require independent review.",
        ),
        "request_sha256",
    )


def verify_review(
    source: v33.Discovery,
    request: ReviewRequest,
    raw_review_response: bytes,
) -> v33.Review:
    if request.source_request_sha256 != source.request_sha256:
        raise Error("review_binding", "guarded-route review belongs to another source")
    response = ReviewResponse.model_validate(
        v2._strict_object(raw_review_response, "V3.6 guarded-route source review")
    )
    if response.request_sha256 != request.request_sha256:
        raise Error("review_binding", "guarded-route source review belongs to another lineage")
    review = response.source_review
    v33.prepare_vocabulary(
        source.target,
        source,
        request.lowering_freeze.native_inventory,
        request.native_review_request,
        review,
    )
    return review


def quantity_formula_rules(freeze: LoweringFreeze) -> tuple[FormulaRule, ...]:
    freeze = LoweringFreeze.model_validate(freeze.model_dump(mode="json"))
    return tuple(
        FormulaRule(rule_id="sf_quantity_" + rule.predicate_id, assertion=rule.assertion)
        for rule in freeze.quantity_domain_rules
    )


def validate_quantity_observations(
    freeze: LoweringFreeze, observations: Mapping[str, object]
) -> None:
    for rule in freeze.quantity_domain_rules:
        if rule.predicate_id not in observations:
            continue
        value = observations[rule.predicate_id]
        if type(value) is not int:
            continue
        if value < rule.minimum:
            raise Error(
                "observation_domain",
                f"{rule.role} must be at least {rule.minimum}; invalid quantities are not policy denials",
            )
