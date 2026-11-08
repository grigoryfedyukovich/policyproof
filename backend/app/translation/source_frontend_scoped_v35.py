"""Prospective V3.5 source-contract lowering before native V3.3 review.

V3.4 remains immutable: this module accepts a separately versioned authoring IR,
lowers only exact cited Boolean policy constants from acquisition route conditions,
attaches explicit quantity semantics outside the native Inventory schema, and
freezes the complete original/lowered lineage before independent review.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend as v2
from app.translation import source_frontend_scoped as v33
from app.translation import source_frontend_scoped_v34 as v34
from app.translation.formula_models import FormulaRule

PROTOCOL: Literal["source-formula-authoring-v3.5"] = "source-formula-authoring-v3.5"
LOWERING_PROTOCOL: Literal["source-contract-lowering-v1"] = "source-contract-lowering-v1"
REVIEW_PROTOCOL: Literal["source-contract-lowered-review-v1"] = "source-contract-lowered-review-v1"
Record = v33.Record
Error = v33.Error
canonical_bytes, digest = v33.canonical_bytes, v33.digest
ID, HASH = v33.ID, v33.HASH


class QuantitySemantics(Record):
    """Explicit source/target-bound interpretation of one integer observation."""

    predicate_id: str = Field(pattern=ID)
    role: Literal["total_party_size", "accompanying_guests", "ticket_quantity"]
    target_sha256: str = Field(pattern=HASH)
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def unique_links(self) -> QuantitySemantics:
        v33.unique(list(self.requirement_ids), "quantity requirement")
        v33.unique(list(self.source_quote_ids), "quantity source citation")
        return self


class AuthoringInventory(v34.AuthoringInventory):
    """V3.4 authoring inventory plus explicit, non-native quantity metadata."""

    quantity_semantics: tuple[QuantitySemantics, ...] = ()

    @model_validator(mode="after")
    def unique_quantities(self) -> AuthoringInventory:
        v33.unique([q.predicate_id for q in self.quantity_semantics], "quantity predicate")
        return self


class AuthoringRequest(Record):
    protocol: Literal["source-formula-authoring-v3.5"] = PROTOCOL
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
        if self.inventory_schema != authoring_inventory_schema(self.target):
            raise ValueError("authoring inventory schema changed")
        v33.check_hash(self, "request_sha256")
        return self


class DefinitionSubstitution(Record):
    requirement_id: str = Field(pattern=ID)
    predicate_id: str = Field(pattern=ID)
    symbol_id: str = Field(pattern=ID)
    bool_value: bool
    scope: v33.Scope
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    assertion_sha256: str = Field(pattern=HASH)


class RouteRewrite(Record):
    relation_id: str = Field(pattern=ID)
    substituted_requirement_ids: tuple[str, ...] = Field(min_length=1)
    original_condition: Expr
    lowered_condition: Expr
    original_condition_sha256: str = Field(pattern=HASH)
    lowered_condition_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def hashes(self) -> RouteRewrite:
        if self.original_condition_sha256 != digest(self.original_condition):
            raise ValueError("route rewrite original hash changed")
        if self.lowered_condition_sha256 != digest(self.lowered_condition):
            raise ValueError("route rewrite lowered hash changed")
        return self


class QuantityDomainRule(Record):
    predicate_id: str = Field(pattern=ID)
    symbol_id: str = Field(pattern=ID)
    role: Literal["total_party_size", "accompanying_guests", "ticket_quantity"]
    minimum: int = Field(ge=0, le=1)
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    assertion: Expr


class GrantGapDiagnostic(Record):
    relation_id: str = Field(pattern=ID)
    gap_ids: tuple[str, ...] = Field(min_length=1)
    explicit_policy_predicate_ids: tuple[str, ...] = Field(min_length=1)
    status: Literal["explicit_policy_state_required"] = "explicit_policy_state_required"


class EquivalenceCheck(Record):
    relation_id: str = Field(pattern=ID)
    assertion_requirement_ids: tuple[str, ...] = Field(min_length=1)
    expected: Literal["unsat"] = "unsat"
    observed: Literal["unsat"] = "unsat"


class LoweringFreeze(Record):
    protocol: Literal["source-contract-lowering-v1"] = LOWERING_PROTOCOL
    phase: Literal["inventory_lowering_freeze"] = "inventory_lowering_freeze"
    source_request_sha256: str = Field(pattern=HASH)
    authoring_request_sha256: str = Field(pattern=HASH)
    raw_response_sha256: str = Field(pattern=HASH)
    authored_inventory: AuthoringInventory
    authored_inventory_sha256: str = Field(pattern=HASH)
    lowered_authoring_inventory: v34.AuthoringInventory
    lowered_authoring_inventory_sha256: str = Field(pattern=HASH)
    substituted_definitions: tuple[DefinitionSubstitution, ...] = ()
    route_rewrites: tuple[RouteRewrite, ...] = ()
    quantity_domain_rules: tuple[QuantityDomainRule, ...] = ()
    grant_gap_diagnostics: tuple[GrantGapDiagnostic, ...] = ()
    equivalence_checks: tuple[EquivalenceCheck, ...] = ()
    native_inventory: v33.Inventory
    native_inventory_sha256: str = Field(pattern=HASH)
    derived_references: v34.DerivedReferences
    freeze_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> LoweringFreeze:
        if self.authored_inventory_sha256 != digest(self.authored_inventory):
            raise ValueError("authored inventory hash changed")
        if self.lowered_authoring_inventory_sha256 != digest(self.lowered_authoring_inventory):
            raise ValueError("lowered authoring inventory hash changed")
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
    """Independent reviewer sees native packet plus immutable lowering lineage."""

    protocol: Literal["source-contract-lowered-review-v1"] = REVIEW_PROTOCOL
    source_request_sha256: str = Field(pattern=HASH)
    lowering_freeze: LoweringFreeze
    native_review_request: v33.ReviewRequest
    review_schema: dict[str, Any]
    review_contract: Literal[
        "Review the resulting native inventory against the complete source evidence and the original/lowered lineage. Definition lowering is code-derived only; quantity roles and unresolved grant sufficiency remain semantic claims requiring independent review."
    ]
    request_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        if self.review_schema != ReviewResponse.model_json_schema():
            raise ValueError("lowered review schema changed")
        if self.native_review_request.source_request.request_sha256 != self.source_request_sha256:
            raise ValueError("native review packet belongs to another source")
        if self.native_review_request.source_inventory != self.lowering_freeze.native_inventory:
            raise ValueError("native review packet differs from lowering freeze")
        v33.check_hash(self, "request_sha256")
        return self


def authoring_inventory_schema(target: v33.TargetBinding) -> dict[str, Any]:
    schema = AuthoringInventory.model_json_schema()
    schema["$defs"]["Predicate"]["properties"]["symbol_id"]["not"] = {
        "const": target.output_symbol_id
    }
    return schema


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
            inventory_schema=authoring_inventory_schema(source.target),
        ),
        "request_sha256",
    )


def _v34_inventory(authored: AuthoringInventory) -> v34.AuthoringInventory:
    return v34.AuthoringInventory.model_validate(
        authored.model_dump(mode="json", exclude={"quantity_semantics"})
    )


def _literal_definition(assertion: Expr) -> tuple[str, bool] | None:
    if assertion.op != ExprOp.EQ or assertion.left is None or assertion.right is None:
        return None
    pairs = ((assertion.left, assertion.right), (assertion.right, assertion.left))
    for head, value in pairs:
        if head.op == ExprOp.REF and value.op == ExprOp.BOOL:
            assert head.symbol_id is not None and value.bool_value is not None
            return head.symbol_id, value.bool_value
    return None


def _substitute_booleans(expression: Expr, values: Mapping[str, bool]) -> Expr:
    if expression.op == ExprOp.REF and expression.symbol_id in values:
        assert expression.symbol_id is not None
        return Expr.boolean(values[expression.symbol_id])
    updates: dict[str, Any] = {}
    for field in ("arg", "left", "right", "antecedent", "consequent"):
        child = getattr(expression, field)
        if child is not None:
            updates[field] = _substitute_booleans(child, values)
    if expression.args:
        updates["args"] = tuple(_substitute_booleans(child, values) for child in expression.args)
    return Expr.model_validate({**expression.model_dump(mode="json"), **updates})


def _quantity_rules(
    source: v33.Discovery, authored: AuthoringInventory
) -> tuple[QuantityDomainRule, ...]:
    predicates = {p.predicate_id: p for p in authored.predicates}
    requirements = {r.requirement_id: r for r in authored.requirements}
    known_quotes = {q.citation_id for q in source.citation_catalog}
    result: list[QuantityDomainRule] = []
    minimums = {"total_party_size": 1, "accompanying_guests": 0, "ticket_quantity": 0}
    for quantity in authored.quantity_semantics:
        if quantity.target_sha256 != source.target.target_sha256:
            raise Error("quantity_binding", "quantity interpretation belongs to another target")
        if not set(quantity.source_quote_ids) <= known_quotes:
            raise Error(
                "quantity_citation", "quantity interpretation cites unknown source evidence"
            )
        predicate = predicates.get(quantity.predicate_id)
        if predicate is None or predicate.semantic_kind != "observation" or predicate.sort != "Int":
            raise Error(
                "quantity_role", "quantity semantics require an integer observation predicate"
            )
        if not set(quantity.source_quote_ids) <= set(predicate.source_quote_ids):
            raise Error(
                "quantity_citation",
                "quantity interpretation must be owned by the count predicate's source evidence",
            )
        for rid in quantity.requirement_ids:
            requirement = requirements.get(rid)
            if requirement is None:
                raise Error(
                    "quantity_binding", "quantity interpretation names an unknown requirement"
                )
            if not set(quantity.source_quote_ids) & set(requirement.source_quote_ids):
                raise Error(
                    "quantity_citation", "quantity evidence must overlap its linked requirement"
                )
            used = v2.refs(requirement.assertion)
            if isinstance(requirement.applies_when, v34.AuthoringConditionalFactualGuard):
                used |= v2.refs(requirement.applies_when.expression)
            if predicate.symbol_id not in used:
                raise Error(
                    "quantity_binding", "linked quantity requirement does not use the count"
                )
        minimum = minimums[quantity.role]
        result.append(
            QuantityDomainRule(
                predicate_id=predicate.predicate_id,
                symbol_id=predicate.symbol_id,
                role=quantity.role,
                minimum=minimum,
                requirement_ids=quantity.requirement_ids,
                source_quote_ids=quantity.source_quote_ids,
                assertion=Expr(
                    op=ExprOp.GE,
                    left=Expr.ref(predicate.symbol_id),
                    right=Expr.integer(minimum),
                ),
            )
        )
    return tuple(result)


def _definition_substitutions(
    source: v33.Discovery, authored: AuthoringInventory
) -> tuple[dict[str, bool], tuple[DefinitionSubstitution, ...], tuple[RouteRewrite, ...]]:
    predicates = {p.predicate_id: p for p in authored.predicates}
    by_symbol = {p.symbol_id: p for p in authored.predicates}
    known_quotes = {q.citation_id for q in source.citation_catalog}
    exception_targets = {
        link.requirement_id
        for requirement in authored.requirements
        if requirement.kind == "exception"
        for link in requirement.exception_links
    }
    route_symbols = (
        set().union(*(v2.refs(relation.condition) for relation in authored.acquisition_relations))
        if authored.acquisition_relations
        else set()
    )
    for requirement in authored.requirements:
        if requirement.kind != "definition":
            continue
        literal = _literal_definition(requirement.assertion)
        if literal is None or literal[0] not in route_symbols:
            continue
        predicate = by_symbol.get(literal[0])
        if predicate is None or predicate.semantic_kind != "derived" or predicate.sort != "Bool":
            raise Error(
                "definition_lowering",
                "route literal definitions may only own derived Boolean policy state; observations, actions and results cannot be substituted",
            )
    needed_by_relation: dict[str, set[str]] = {}
    for relation in authored.acquisition_relations:
        used = v2.refs(relation.condition)
        eligibility = predicates[relation.eligibility_predicate_id].symbol_id
        allowed = {eligibility}
        allowed.update(
            symbol
            for symbol in used
            if symbol in by_symbol and by_symbol[symbol].semantic_kind in {"action", "observation"}
        )
        needed_by_relation[relation.relation_id] = used - allowed

    values: dict[str, bool] = {}
    substitutions: dict[str, DefinitionSubstitution] = {}
    for relation in authored.acquisition_relations:
        for symbol in sorted(needed_by_relation[relation.relation_id]):
            predicate = by_symbol.get(symbol)
            if predicate is None:
                raise Error("definition_lowering", "route condition uses an unknown policy symbol")
            if predicate.semantic_kind != "derived" or predicate.sort != "Bool":
                raise Error(
                    "definition_lowering",
                    "only derived Boolean policy constants may be lowered from route conditions",
                )
            if predicate.predicate_id in {
                relation.eligibility_predicate_id,
                relation.feasibility_predicate_id,
                relation.result_predicate_id,
            }:
                raise Error(
                    "definition_lowering", "acquisition outcome identities cannot be substituted"
                )
            owners = [
                requirement
                for requirement in authored.requirements
                if requirement.kind == "definition"
                and requirement.assertion.op == ExprOp.EQ
                and symbol in v2.refs(requirement.assertion)
            ]
            if len(owners) != 1:
                literals = [_literal_definition(r.assertion) for r in owners]
                literal_values = {
                    item[1] for item in literals if item is not None and item[0] == symbol
                }
                if len(literal_values) > 1:
                    raise Error("definition_conflict", "conflicting Boolean constant definitions")
                raise Error(
                    "definition_ownership",
                    "derived route constant needs one unambiguous definition",
                )
            requirement = owners[0]
            literal = _literal_definition(requirement.assertion)
            if literal is None or literal[0] != symbol:
                raise Error(
                    "definition_lowering",
                    "route constants require exact equality to a Boolean literal; dependency graphs are unsupported",
                )
            if not isinstance(requirement.applies_when, v2.UnconditionalGuard):
                raise Error("definition_lowering", "conditional policy constants cannot be lowered")
            if requirement.requirement_id in exception_targets:
                raise Error(
                    "definition_lowering", "exception-modified policy constants cannot be lowered"
                )
            if (
                requirement.scope.program_id != relation.scope.program_id
                or requirement.scope.stage
                not in {
                    "eligibility",
                    "acquisition",
                }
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
                    "definition_citation", "policy constant definition lacks owned source citations"
                )
            _, bool_value = literal
            if symbol in values and values[symbol] != bool_value:
                raise Error("definition_conflict", "conflicting Boolean constant definitions")
            values[symbol] = bool_value
            substitutions[symbol] = DefinitionSubstitution(
                requirement_id=requirement.requirement_id,
                predicate_id=predicate.predicate_id,
                symbol_id=symbol,
                bool_value=bool_value,
                scope=requirement.scope,
                source_quote_ids=requirement.source_quote_ids,
                assertion_sha256=digest(requirement.assertion),
            )

    rewrites: list[RouteRewrite] = []
    for relation in authored.acquisition_relations:
        symbols = needed_by_relation[relation.relation_id]
        if not symbols:
            continue
        lowered = _substitute_booleans(relation.condition, {s: values[s] for s in symbols})
        rewrites.append(
            RouteRewrite(
                relation_id=relation.relation_id,
                substituted_requirement_ids=tuple(
                    sorted(substitutions[s].requirement_id for s in symbols)
                ),
                original_condition=relation.condition,
                lowered_condition=lowered,
                original_condition_sha256=digest(relation.condition),
                lowered_condition_sha256=digest(lowered),
            )
        )
    ordered = tuple(substitutions[s] for s in sorted(substitutions))
    return values, ordered, tuple(rewrites)


def _lowered_authoring(
    authored: AuthoringInventory, rewrites: tuple[RouteRewrite, ...]
) -> v34.AuthoringInventory:
    raw = _v34_inventory(authored).model_dump(mode="json")
    replacement = {rewrite.relation_id: rewrite.lowered_condition for rewrite in rewrites}
    for relation in raw["acquisition_relations"]:
        if relation["relation_id"] in replacement:
            relation["condition"] = replacement[relation["relation_id"]].model_dump(mode="json")
    return v34.AuthoringInventory.model_validate(raw)


def _grant_gap_checks(
    inventory: v33.Inventory,
    *,
    source: v33.Discovery | None = None,
    quantity_rules: tuple[QuantityDomainRule, ...] = (),
) -> tuple[GrantGapDiagnostic, ...]:
    """Reject contradictory complete grants and recognize explicit unresolved grant state.

    The unchanged native relation schema cannot put arbitrary derived policy state
    inside a route condition.  An unresolved sufficiency question is therefore
    represented conservatively as a necessary-only acquisition relation plus a
    separate conditional grant requirement whose antecedent contains the gap-owned
    derived state and whose consequent is the feasibility symbol.
    """
    predicates = {p.predicate_id: p for p in inventory.predicates}
    requirements = {r.requirement_id: r for r in inventory.requirements}

    def grants_symbol(requirement: v33.Requirement, symbol: str) -> bool:
        assertion = requirement.assertion
        if assertion.op == ExprOp.IMPLIES and assertion.consequent is not None:
            return symbol in v2.refs(assertion.consequent)
        return assertion.op == ExprOp.EQ and symbol in v2.refs(assertion)

    diagnostics: list[GrantGapDiagnostic] = []
    for relation in inventory.acquisition_relations:
        feasibility_symbol = predicates[relation.feasibility_predicate_id].symbol_id
        linked = [
            gap
            for gap in inventory.gaps
            if relation.relation_id in gap.acquisition_relation_ids
            or relation.feasibility_predicate_id in gap.predicate_ids
            or bool(set(gap.requirement_ids) & set(relation.requirement_ids))
            or any(
                rid in requirements
                and requirements[rid].scope.program_id == relation.scope.program_id
                and requirements[rid].scope.stage in {"eligibility", "acquisition"}
                and grants_symbol(requirements[rid], feasibility_symbol)
                for rid in gap.requirement_ids
            )
        ]
        if not linked:
            continue
        if relation.direction == "enables":
            raise Error(
                "grant_gap",
                "a complete enabling relation cannot simultaneously carry an unresolved sufficiency gap; either establish the grant or keep a necessary-only relation with explicit derived policy state",
            )

        explicit: set[str] = set()
        for gap in linked:
            grants = [
                r
                for r in inventory.requirements
                if r.scope.program_id == relation.scope.program_id
                and r.scope.stage in {"eligibility", "acquisition"}
                and (
                    (
                        r.assertion.op == ExprOp.IMPLIES
                        and r.assertion.consequent is not None
                        and feasibility_symbol in v2.refs(r.assertion.consequent)
                    )
                    or (r.assertion.op == ExprOp.EQ and feasibility_symbol in v2.refs(r.assertion))
                )
            ]
            owned_grants = [r for r in grants if r.requirement_id in gap.requirement_ids]
            if owned_grants:
                grants = owned_grants
            for requirement in grants:
                assertion = requirement.assertion
                if (
                    assertion.op != ExprOp.IMPLIES
                    or assertion.antecedent is None
                    or assertion.consequent is None
                    or assertion.consequent.op != ExprOp.REF
                    or assertion.consequent.symbol_id != feasibility_symbol
                ):
                    raise Error(
                        "grant_gap",
                        "unresolved grants require an explicit conditional feasibility assertion",
                    )

                def mandatory_symbols(term: Expr) -> set[str]:
                    if term.op == ExprOp.REF and term.symbol_id is not None:
                        return {term.symbol_id}
                    if term.op == ExprOp.AND:
                        return set().union(*(mandatory_symbols(arg) for arg in term.args))
                    return set()

                guards = {
                    p.predicate_id
                    for p in inventory.predicates
                    if p.symbol_id in mandatory_symbols(assertion.antecedent)
                    and p.predicate_id in gap.predicate_ids
                    and p.semantic_kind == "derived"
                    and p.sort == "Bool"
                    and p.predicate_id
                    not in {
                        relation.eligibility_predicate_id,
                        relation.feasibility_predicate_id,
                        relation.result_predicate_id,
                    }
                }
                if not guards:
                    raise Error(
                        "grant_gap",
                        "an unresolved grant needs a mandatory positive gap-owned policy guard",
                    )
                _check_unresolved_states(inventory, relation, guards, source, quantity_rules)
                explicit.update(guards)
        if explicit:
            diagnostics.append(
                GrantGapDiagnostic(
                    relation_id=relation.relation_id,
                    gap_ids=tuple(sorted(gap.gap_id for gap in linked)),
                    explicit_policy_predicate_ids=tuple(sorted(explicit)),
                )
            )
    return tuple(diagnostics)


def _check_unresolved_states(
    inventory: v33.Inventory,
    relation: v33.AcquisitionRelation,
    predicate_ids: set[str],
    source: v33.Discovery | None,
    quantity_rules: tuple[QuantityDomainRule, ...],
) -> None:
    """An alleged unresolved policy guard cannot be globally forced by the source."""
    import z3

    from app.compiler.z3_compiler import Z3Context, compile_expr

    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    context = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in inventory.predicates},
        enums={},
    )
    stages: set[v33.Stage] = (
        set(source.target.stages)
        if source is not None and relation.scope.program_id == source.target.program_id
        else {"eligibility", "acquisition"}
    )
    solver = z3.Solver()
    solver.set(timeout=2000)
    # Use the same native acquisition/domain theory as the case compiler. The
    # internal policy-condition target suppresses only the irrelevant output
    # alias; it does not add a new source hypothesis.
    check_target = v33.TargetBinding(
        target_sha256=source.target.target_sha256 if source is not None else "0" * 64,
        output_symbol_id="sf_guard_check",
        output_description="Internal unresolved-guard consistency check.",
        query=Expr.ref("sf_guard_check"),
        program_id=relation.scope.program_id,
        stages=tuple(sorted(stages)),
        question_kind="policy_condition",
    )
    for mandatory in v33.compile_mandatory_rules(check_target, inventory):
        solver.add(compile_expr(mandatory.assertion, context))
    for requirement in inventory.requirements:
        if (
            requirement.scope.program_id != relation.scope.program_id
            or requirement.scope.stage not in stages
        ):
            continue
        if requirement.exception_links or requirement.kind == "exception":
            raise Error(
                "grant_gap",
                "exception-modified unresolved grants need a separately qualified fragment",
            )
        assertion = requirement.assertion
        if requirement.applies_when.kind == "conditional":
            assertion = Expr(
                op=ExprOp.IMPLIES,
                antecedent=requirement.applies_when.expression,
                consequent=assertion,
            )
        solver.add(compile_expr(assertion, context))
    for rule in quantity_rules:
        solver.add(compile_expr(rule.assertion, context))
    by_id = {p.predicate_id: p for p in inventory.predicates}
    for pid in sorted(predicate_ids):
        term = context.symbols[by_id[pid].symbol_id]
        for value in (term, z3.Not(term)):
            solver.push()
            solver.add(value)
            status = solver.check()
            solver.pop()
            if status != z3.sat:
                raise Error(
                    "grant_gap",
                    "unresolved policy guards must retain both source-consistent values before case observations",
                )


def _equivalence_checks(
    authored: AuthoringInventory,
    substitutions: tuple[DefinitionSubstitution, ...],
    rewrites: tuple[RouteRewrite, ...],
    *,
    timeout_ms: int = 2000,
) -> tuple[EquivalenceCheck, ...]:
    if not rewrites:
        return ()
    # Native solver check is intentionally lazy so schema/review construction stays solver-free.
    import z3

    from app.compiler.z3_compiler import Z3Context, compile_expr

    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    context = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in authored.predicates},
        enums={},
    )
    requirements = {r.requirement_id: r for r in authored.requirements}
    result: list[EquivalenceCheck] = []
    for rewrite in rewrites:
        solver = z3.Solver()
        solver.set(timeout=timeout_ms)
        for rid in rewrite.substituted_requirement_ids:
            solver.add(compile_expr(requirements[rid].assertion, context))
        solver.add(
            z3.Xor(
                compile_expr(rewrite.original_condition, context),
                compile_expr(rewrite.lowered_condition, context),
            )
        )
        status = solver.check()
        if status != z3.unsat:
            raise Error(
                "definition_equivalence",
                "native solver did not prove route lowering equivalent under retained definitions",
            )
        result.append(
            EquivalenceCheck(
                relation_id=rewrite.relation_id,
                assertion_requirement_ids=rewrite.substituted_requirement_ids,
            )
        )
    return tuple(result)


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
    tuple[QuantityDomainRule, ...],
    tuple[GrantGapDiagnostic, ...],
    tuple[EquivalenceCheck, ...],
]:
    """Lower only exact route constants and validate the unchanged native inventory."""
    source = v33.Discovery.model_validate(source.model_dump(mode="json"))
    authored = AuthoringInventory.model_validate(authored.model_dump(mode="json"))
    quantity_rules = _quantity_rules(source, authored)
    _, substitutions, rewrites = _definition_substitutions(source, authored)
    lowered = _lowered_authoring(authored, rewrites)
    native, references = v34.compile_authoring_inventory(source, lowered)
    diagnostics = _grant_gap_checks(native, source=source, quantity_rules=quantity_rules)
    checks = _equivalence_checks(
        authored, substitutions, rewrites, timeout_ms=equivalence_timeout_ms
    )
    return (
        lowered,
        native,
        references,
        substitutions,
        rewrites,
        quantity_rules,
        diagnostics,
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
        raise Error("authoring_binding", "V3.5 authoring request is not code-derived from source")
    raw = v2._strict_object(raw_response, "V3.5 source author first response")
    authored = AuthoringInventory.model_validate(raw)
    (
        lowered,
        native,
        references,
        substitutions,
        rewrites,
        quantity_rules,
        diagnostics,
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
            lowered_authoring_inventory=lowered.model_dump(mode="json"),
            lowered_authoring_inventory_sha256=digest(lowered),
            substituted_definitions=[x.model_dump(mode="json") for x in substitutions],
            route_rewrites=[x.model_dump(mode="json") for x in rewrites],
            quantity_domain_rules=[x.model_dump(mode="json") for x in quantity_rules],
            grant_gap_diagnostics=[x.model_dump(mode="json") for x in diagnostics],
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
        source,
        request,
        raw_response,
        equivalence_timeout_ms=equivalence_timeout_ms,
    )
    if replay != freeze:
        raise Error("authoring_replay", "frozen V3.5 lowering differs from exact replay")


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
            review_contract="Review the resulting native inventory against the complete source evidence and the original/lowered lineage. Definition lowering is code-derived only; quantity roles and unresolved grant sufficiency remain semantic claims requiring independent review.",
        ),
        "request_sha256",
    )


def verify_review(
    source: v33.Discovery,
    request: ReviewRequest,
    raw_review_response: bytes,
) -> v33.Review:
    if request.source_request_sha256 != source.request_sha256:
        raise Error("review_binding", "lowered review request belongs to another source")
    response = ReviewResponse.model_validate(
        v2._strict_object(raw_review_response, "V3.5 lowered source review")
    )
    if response.request_sha256 != request.request_sha256:
        raise Error("review_binding", "lowered source review belongs to another lowering lineage")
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
            # Native observation validation owns the primitive type diagnostic.
            continue
        if value < rule.minimum:
            raise Error(
                "observation_domain",
                f"{rule.role} must be at least {rule.minimum}; invalid quantities are not policy denials",
            )
