"""V3.4 source authoring bridge with code-derived executable reference metadata.

This module does not relax the V3.3 native ``Inventory`` validator.  Instead it
registers a smaller authoring IR that omits reference lists which are a pure
function of executable expressions.  A first response is strictly parsed,
materialized into a native V3.3 ``Inventory``, validated by the unchanged native
validator, and frozen with lineage hashes before an independent semantic review
can be constructed.

The bridge is prospective.  It must not be used to repair or relabel frozen V3.3
responses.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr
from app.translation import source_frontend as v2
from app.translation import source_frontend_scoped as v33

PROTOCOL: Literal["source-formula-authoring-v3.4"] = "source-formula-authoring-v3.4"
ID, HASH = v33.ID, v33.HASH
Record = v33.Record
Error = v33.Error
canonical_bytes, digest = v33.canonical_bytes, v33.digest


class AuthoringConditionalFactualGuard(Record):
    """A factual guard whose predicate inventory is derived from ``expression``."""

    kind: Literal["conditional"] = "conditional"
    expression: Expr


AuthoringFactualGuard = Annotated[
    v2.UnconditionalGuard | AuthoringConditionalFactualGuard,
    Field(discriminator="kind"),
]


class AuthoringRequirement(Record):
    """Source requirement without redundant assertion/guard reference lists."""

    requirement_id: str = Field(pattern=ID)
    kind: Literal["prerequisite", "alternative", "exception", "definition", "constraint"]
    assertion: Expr
    applies_when: AuthoringFactualGuard = Field(default_factory=v2.UnconditionalGuard)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    scope: v33.Scope
    exception_links: tuple[v33.ExceptionLink, ...] = ()

    @model_validator(mode="after")
    def explicit_exception(self) -> AuthoringRequirement:
        if (self.kind == "exception") != bool(self.exception_links):
            raise ValueError("only exceptions must have explicit cited modification links")
        v33.unique([x.requirement_id for x in self.exception_links], "exception modification")
        return self


class AuthoringAcquisitionRelation(Record):
    """Acquisition relation whose action/observation inputs are expression-derived."""

    relation_id: str = Field(pattern=ID)
    scope: v33.Scope
    direction: Literal["enables", "necessary"]
    eligibility_predicate_id: str = Field(pattern=ID)
    feasibility_predicate_id: str = Field(pattern=ID)
    result_predicate_id: str = Field(pattern=ID)
    condition: Expr
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def direction_and_scope(self) -> AuthoringAcquisitionRelation:
        if self.scope.stage != "acquisition":
            raise ValueError("acquisition relation must belong to acquisition")
        v33.unique(list(self.requirement_ids), "requirement_ids")
        return self


class AuthoringInventory(Record):
    """Model-authored source inventory before deterministic materialization."""

    source_request_sha256: str = Field(pattern=HASH)
    target_sha256: str = Field(pattern=HASH)
    citation_catalog_sha256: str = Field(pattern=HASH)
    predicates: tuple[v33.Predicate, ...] = Field(min_length=1)
    programs: tuple[v33.Program, ...] = Field(min_length=1)
    requirements: tuple[AuthoringRequirement, ...] = Field(min_length=1)
    fact_requests: tuple[v33.FactRequest, ...] = ()
    gaps: tuple[v33.PolicyGap, ...] = ()
    alternatives: tuple[v33.AlternativeGroup, ...] = ()
    acquisition_relations: tuple[AuthoringAcquisitionRelation, ...] = ()
    source_interpretation: str = Field(min_length=1)


class AuthoringRequest(Record):
    """The only source-author request exposed by the V3.4 bridge."""

    protocol: Literal["source-formula-authoring-v3.4"] = PROTOCOL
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


class DerivedReferences(Record):
    requirement_predicate_ids: dict[str, tuple[str, ...]]
    guard_predicate_ids: dict[str, tuple[str, ...]]
    acquisition_action_predicate_ids: dict[str, tuple[str, ...]]
    acquisition_external_predicate_ids: dict[str, tuple[str, ...]]


class InventoryFreeze(Record):
    """Lineage record replayed against raw bytes before independent review."""

    protocol: Literal["source-formula-authoring-v3.4"] = PROTOCOL
    phase: Literal["inventory_freeze"] = "inventory_freeze"
    source_request_sha256: str = Field(pattern=HASH)
    authoring_request_sha256: str = Field(pattern=HASH)
    raw_response_sha256: str = Field(pattern=HASH)
    authored_inventory_sha256: str = Field(pattern=HASH)
    native_inventory: v33.Inventory
    native_inventory_sha256: str = Field(pattern=HASH)
    derived_references: DerivedReferences
    freeze_sha256: str = Field(pattern=HASH)

    @model_validator(mode="after")
    def bindings(self) -> InventoryFreeze:
        if self.native_inventory.source_request_sha256 != self.source_request_sha256:
            raise ValueError("frozen native inventory belongs to another source request")
        if self.native_inventory_sha256 != digest(self.native_inventory):
            raise ValueError("frozen native inventory hash changed")
        v33.check_hash(self, "freeze_sha256")
        return self


def authoring_inventory_schema(target: v33.TargetBinding) -> dict[str, Any]:
    """Authoring schema with the reserved output symbol explicit and no derived lists."""
    schema = AuthoringInventory.model_json_schema()
    schema["$defs"]["Predicate"]["properties"]["symbol_id"]["not"] = {
        "const": target.output_symbol_id
    }
    return schema


def make_authoring_request(source: v33.Discovery) -> AuthoringRequest:
    """Build a request that hides the native schema and exposes only the authoring IR."""
    # Revalidate the exact V3.3 snapshot first; this is a prospective wrapper,
    # not a source-request adapter.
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


def _predicate_maps(
    authored: AuthoringInventory,
) -> tuple[dict[str, v33.Predicate], dict[str, str]]:
    by_id: dict[str, v33.Predicate] = {}
    by_symbol: dict[str, str] = {}
    for predicate in authored.predicates:
        if predicate.predicate_id in by_id:
            raise ValueError("duplicate predicate identity")
        if predicate.symbol_id in by_symbol:
            raise ValueError("duplicate predicate symbol binding")
        by_id[predicate.predicate_id] = predicate
        by_symbol[predicate.symbol_id] = predicate.predicate_id
    return by_id, by_symbol


def _derived_ids(
    expression: Expr, symbol_to_predicate: Mapping[str, str], label: str
) -> tuple[str, ...]:
    used = v2.refs(expression)
    unknown = used - set(symbol_to_predicate)
    if unknown:
        raise ValueError(label + " uses unbound executable symbols: " + ", ".join(sorted(unknown)))
    return tuple(sorted(symbol_to_predicate[symbol] for symbol in used))


def compile_authoring_inventory(
    source: v33.Discovery,
    authored: AuthoringInventory,
) -> tuple[v33.Inventory, DerivedReferences]:
    """Deterministically materialize and validate the unchanged native Inventory."""
    source = v33.Discovery.model_validate(source.model_dump(mode="json"))
    authored = AuthoringInventory.model_validate(authored.model_dump(mode="json"))
    predicates, symbol_to_predicate = _predicate_maps(authored)

    requirement_ids: dict[str, tuple[str, ...]] = {}
    guard_ids: dict[str, tuple[str, ...]] = {}
    requirements: list[dict[str, Any]] = []
    for requirement in authored.requirements:
        assertion_ids = _derived_ids(
            requirement.assertion,
            symbol_to_predicate,
            "source requirement " + requirement.requirement_id,
        )
        requirement_ids[requirement.requirement_id] = assertion_ids
        if isinstance(requirement.applies_when, AuthoringConditionalFactualGuard):
            derived_guard_ids = _derived_ids(
                requirement.applies_when.expression,
                symbol_to_predicate,
                "conditional guard " + requirement.requirement_id,
            )
            guard_ids[requirement.requirement_id] = derived_guard_ids
            applies_when: dict[str, Any] = dict(
                kind="conditional",
                expression=requirement.applies_when.expression.model_dump(mode="json"),
                predicate_ids=list(derived_guard_ids),
            )
        else:
            applies_when = dict(kind="unconditional")
        body = requirement.model_dump(mode="json", exclude={"applies_when"})
        body["predicate_ids"] = list(assertion_ids)
        body["applies_when"] = applies_when
        requirements.append(body)

    action_ids: dict[str, tuple[str, ...]] = {}
    external_ids: dict[str, tuple[str, ...]] = {}
    relations: list[dict[str, Any]] = []
    for relation in authored.acquisition_relations:
        used_ids = _derived_ids(
            relation.condition,
            symbol_to_predicate,
            "acquisition condition " + relation.relation_id,
        )
        derived_actions = tuple(
            pid for pid in used_ids if predicates[pid].semantic_kind == "action"
        )
        derived_external = tuple(
            pid for pid in used_ids if predicates[pid].semantic_kind == "observation"
        )
        action_ids[relation.relation_id] = derived_actions
        external_ids[relation.relation_id] = derived_external
        body = relation.model_dump(mode="json")
        body["action_predicate_ids"] = list(derived_actions)
        body["external_predicate_ids"] = list(derived_external)
        relations.append(body)

    raw = authored.model_dump(mode="json", exclude={"requirements", "acquisition_relations"})
    raw["requirements"] = requirements
    raw["acquisition_relations"] = relations
    # This unchanged native model remains authoritative for expression/type,
    # role, ownership, scope, action-budget, and exact-reference checks.
    native = v33.Inventory.model_validate(raw)
    v33.validate_parent(source, native)
    derived = DerivedReferences(
        requirement_predicate_ids=requirement_ids,
        guard_predicate_ids=guard_ids,
        acquisition_action_predicate_ids=action_ids,
        acquisition_external_predicate_ids=external_ids,
    )
    return native, derived


def materialize_authoring_reply(
    source: v33.Discovery,
    request: AuthoringRequest,
    raw_response: bytes,
) -> InventoryFreeze:
    """Strictly parse one raw first response and freeze its native materialization."""
    if request != make_authoring_request(source):
        raise Error("authoring_binding", "authoring request is not code-derived from source")
    raw = v2._strict_object(raw_response, "V3.4 source author first response")
    authored = AuthoringInventory.model_validate(raw)
    native, derived = compile_authoring_inventory(source, authored)
    body = dict(
        protocol=PROTOCOL,
        phase="inventory_freeze",
        source_request_sha256=source.request_sha256,
        authoring_request_sha256=request.request_sha256,
        raw_response_sha256=v2.bytes_digest(raw_response),
        authored_inventory_sha256=digest(authored),
        native_inventory=native.model_dump(mode="json"),
        native_inventory_sha256=digest(native),
        derived_references=derived.model_dump(mode="json"),
    )
    return v33.sealed(InventoryFreeze, body, "freeze_sha256")


def verify_materialization(
    source: v33.Discovery,
    request: AuthoringRequest,
    raw_response: bytes,
    freeze: InventoryFreeze,
) -> None:
    """Replay the exact author response and require the same frozen inventory."""
    if materialize_authoring_reply(source, request, raw_response) != freeze:
        raise Error("authoring_replay", "frozen V3.4 inventory differs from exact replay")


def make_review_request(
    source: v33.Discovery,
    freeze: InventoryFreeze,
    *,
    authoring_request: AuthoringRequest,
    raw_response: bytes,
) -> v33.ReviewRequest:
    """Replay raw authoring lineage before constructing independent review."""
    if freeze.source_request_sha256 != source.request_sha256:
        raise Error("authoring_binding", "inventory freeze belongs to another source")
    # Revalidate the freeze so callers cannot pass a mutated model-like payload.
    freeze = InventoryFreeze.model_validate(freeze.model_dump(mode="json"))
    verify_materialization(source, authoring_request, raw_response, freeze)
    return v33.make_review_request(source, freeze.native_inventory)
