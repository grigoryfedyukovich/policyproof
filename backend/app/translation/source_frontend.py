"""Fail-closed frontend for source-first formula generation.

This module implements the structural boundary exposed by the richer source-first
transfer experiment:

* source discovery happens before a generation vocabulary is frozen;
* the source inventory can describe prerequisites, alternatives, exceptions and
  definitions, but it cannot author the candidate query;
* applicability guards are either explicitly unconditional or factual-only;
* the generation request receives only public text, sanitized typed declarations
  and a query compiled from an operator-reviewed target binding;
* exact source/inventory/review/initial/registration bytes are checked before a
  provider can be invoked.

No function here calls a model or a solver.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import cache
from collections.abc import Callable, Iterable, Mapping
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import BOOL, Expr, ExprOp, Sort, SortKind, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort, validate_expression_complexity
from app.translation.formula_models import FormulaReply, FormulaSymbol

PROTOCOL: Literal["source-formula-frontend-v2"] = "source-formula-frontend-v2"
_HEX64 = r"^[0-9a-f]{64}$"
_ID = r"^[a-z][a-z0-9_]*$"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _jsonable(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    return value


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def bytes_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def refs(expr: Expr) -> set[str]:
    result = {expr.symbol_id} if expr.op == ExprOp.REF and expr.symbol_id else set()
    for child in (
        expr.arg,
        expr.left,
        expr.right,
        expr.antecedent,
        expr.consequent,
        *expr.args,
    ):
        if child is not None:
            result |= refs(child)
    return result


def _require_boolean(
    expression: Expr,
    symbols: Iterable[FormulaSymbol | SourcePredicateBinding],
    label: str,
) -> None:
    """Use the native solver-free type checker, including all nested operands."""
    environment = TypeEnvironment(
        symbols={
            s.symbol_id: SymbolDecl(
                symbol_id=s.symbol_id,
                name=s.symbol_id,
                sort=Sort(kind=SortKind(s.sort)),
                description=s.description,
            )
            for s in symbols
        },
        enums={},
        aliases={},
        groups={},
    )
    try:
        validate_expression_complexity(expression, environment)
        if infer_sort(expression, environment) != BOOL:
            raise ValueError("Boolean expression required")
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error


class TargetOutputBinding(Record):
    """Reviewed target identity from which the candidate query is compiled."""

    target_sha256: str = Field(pattern=_HEX64)
    output_symbol_id: str = Field(pattern=_ID)
    output_description: str = Field(min_length=1)
    query: Expr

    @model_validator(mode="after")
    def query_is_bound(self) -> TargetOutputBinding:
        if self.query != Expr.ref(self.output_symbol_id):
            raise ValueError("target query must be exactly the bound output reference")
        return self


class SourceCitation(Record):
    citation_id: str = Field(pattern=_ID)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)


@cache
def _source_inventory_schema() -> dict[str, Any]:
    """Cache the immutable schema template used by discovery replay."""
    return SourceInventoryDraft.model_json_schema()


class SourceDiscoveryRequest(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    phase: Literal["source_discovery"] = "source_discovery"
    target_sha256: str = Field(pattern=_HEX64)
    target_description: str = Field(min_length=1)
    source_sha256: str = Field(pattern=_HEX64)
    citation_catalog_sha256: str = Field(pattern=_HEX64)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[SourceCitation, ...] = Field(min_length=1)
    inventory_schema: dict[str, Any]
    request_sha256: str = Field(pattern=_HEX64)

    @model_validator(mode="after")
    def validate_bindings(self) -> SourceDiscoveryRequest:
        if self.source_sha256 != text_digest(self.policy_text):
            raise ValueError("source discovery policy-text hash changed")
        ids = [entry.citation_id for entry in self.citation_catalog]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate source citation identity")
        for entry in self.citation_catalog:
            if not 0 <= entry.start < entry.end <= len(self.policy_text):
                raise ValueError("source citation span is outside policy text")
            if self.policy_text[entry.start : entry.end] != entry.quote:
                raise ValueError("source citation does not match policy text")
        if self.citation_catalog_sha256 != digest(self.citation_catalog):
            raise ValueError("source citation catalog hash changed")
        if self.inventory_schema != _source_inventory_schema():
            raise ValueError("source inventory draft schema changed")
        body = self.model_dump(mode="json", exclude={"request_sha256"})
        if self.request_sha256 != digest(body):
            raise ValueError("source discovery request self hash changed")
        return self


class SourcePredicateBinding(Record):
    predicate_id: str = Field(pattern=_ID)
    symbol_id: str = Field(pattern=_ID)
    sort: Literal["Bool", "Int", "Real"] = "Bool"
    role: Literal["fact", "derived"]
    description: str = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)


class UnconditionalGuard(Record):
    kind: Literal["unconditional"] = "unconditional"


class ConditionalFactualGuard(Record):
    kind: Literal["conditional"] = "conditional"
    expression: Expr
    predicate_ids: tuple[str, ...] = Field(min_length=1)


FactualGuard = Annotated[
    UnconditionalGuard | ConditionalFactualGuard,
    Field(discriminator="kind"),
]


class SourceRequirement(Record):
    requirement_id: str = Field(pattern=_ID)
    kind: Literal["prerequisite", "alternative", "exception", "definition", "constraint"]
    assertion: Expr
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    applies_when: FactualGuard = Field(default_factory=UnconditionalGuard)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class SourceGap(Record):
    gap_id: str = Field(pattern=_ID)
    kind: Literal[
        "missing_prerequisite",
        "missing_alternative",
        "missing_exception",
        "ambiguous_scope",
        "unsupported_semantics",
    ]
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class SourceInventoryDraft(Record):
    source_request_sha256: str = Field(pattern=_HEX64)
    target_sha256: str = Field(pattern=_HEX64)
    citation_catalog_sha256: str = Field(pattern=_HEX64)
    predicates: tuple[SourcePredicateBinding, ...] = Field(min_length=1)
    requirements: tuple[SourceRequirement, ...] = Field(min_length=1)
    gaps: tuple[SourceGap, ...] = ()
    source_interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_inventory(self) -> SourceInventoryDraft:
        def unique(values: list[str], label: str) -> None:
            if len(values) != len(set(values)):
                raise ValueError("duplicate " + label)

        unique([p.predicate_id for p in self.predicates], "predicate identity")
        unique([p.symbol_id for p in self.predicates], "predicate symbol binding")
        unique([r.requirement_id for r in self.requirements], "source requirement")
        unique([g.gap_id for g in self.gaps], "source gap")

        predicates = {p.predicate_id: p for p in self.predicates}
        symbol_to_predicate = {p.symbol_id: p.predicate_id for p in self.predicates}

        for requirement in self.requirements:
            unique(list(requirement.predicate_ids), "requirement predicate identity")
            if not set(requirement.predicate_ids) <= set(predicates):
                raise ValueError(
                    "source requirement refers to an unknown predicate binding: "
                    + requirement.requirement_id
                )
            used = refs(requirement.assertion)
            unknown = used - set(symbol_to_predicate)
            if unknown:
                raise ValueError(
                    "source requirement uses unbound executable symbols: "
                    + ", ".join(sorted(unknown))
                )
            used_ids = {symbol_to_predicate[s] for s in used}
            if used_ids != set(requirement.predicate_ids):
                raise ValueError(
                    "source requirement predicate_ids differ from executable references: "
                    + requirement.requirement_id
                )
            _require_boolean(
                requirement.assertion,
                self.predicates,
                "source requirement " + requirement.requirement_id,
            )
            guard = requirement.applies_when
            if isinstance(guard, ConditionalFactualGuard):
                unique(list(guard.predicate_ids), "guard predicate identity")
                if not set(guard.predicate_ids) <= set(predicates):
                    raise ValueError("conditional guard refers to an unknown predicate binding")
                guard_used = refs(guard.expression)
                guard_unknown = guard_used - set(symbol_to_predicate)
                if guard_unknown:
                    raise ValueError(
                        "conditional guard uses unbound executable symbols: "
                        + ", ".join(sorted(guard_unknown))
                    )
                guard_ids = {symbol_to_predicate[s] for s in guard_used}
                if guard_ids != set(guard.predicate_ids):
                    raise ValueError("guard predicate_ids differ from executable references")
                nonfactual = sorted(pid for pid in guard_ids if predicates[pid].role != "fact")
                if nonfactual:
                    raise ValueError(
                        "conditional guard may reference factual predicates only: "
                        + ", ".join(nonfactual)
                    )
                _require_boolean(guard.expression, self.predicates, "conditional guard")
        return self


class SourceReviewFinding(Record):
    finding_id: str = Field(pattern=_ID)
    kind: Literal[
        "unsupported_assumption",
        "missing_prerequisite",
        "missing_alternative",
        "missing_exception",
        "role_error",
        "citation_error",
    ]
    predicate_ids: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class SourceInventoryReview(Record):
    source_request_sha256: str = Field(pattern=_HEX64)
    review_request_sha256: str = Field(pattern=_HEX64)
    target_sha256: str = Field(pattern=_HEX64)
    inventory_sha256: str = Field(pattern=_HEX64)
    reviewed_predicate_ids: tuple[str, ...] = Field(min_length=1)
    reviewed_requirement_ids: tuple[str, ...] = Field(min_length=1)
    complete: bool
    findings: tuple[SourceReviewFinding, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> SourceInventoryReview:
        for values, label in (
            (self.reviewed_predicate_ids, "reviewed predicate identity"),
            (self.reviewed_requirement_ids, "reviewed requirement identity"),
            (tuple(f.finding_id for f in self.findings), "source review finding identity"),
        ):
            if len(values) != len(set(values)):
                raise ValueError("duplicate " + label)
        return self


class SourceReviewRequest(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    phase: Literal["source_review"] = "source_review"
    target_sha256: str = Field(pattern=_HEX64)
    source_request_sha256: str = Field(pattern=_HEX64)
    source_inventory_sha256: str = Field(pattern=_HEX64)
    source_request: SourceDiscoveryRequest
    source_inventory: SourceInventoryDraft
    review_schema: dict[str, Any]
    request_sha256: str = Field(pattern=_HEX64)

    @model_validator(mode="after")
    def validate_bindings(self) -> SourceReviewRequest:
        if self.source_request.target_sha256 != self.target_sha256:
            raise ValueError("source review request target changed")
        if self.source_request.request_sha256 != self.source_request_sha256:
            raise ValueError("source review request source parent changed")
        if digest(self.source_inventory) != self.source_inventory_sha256:
            raise ValueError("source review request inventory hash changed")
        if self.source_inventory.source_request_sha256 != self.source_request_sha256:
            raise ValueError("source review request inventory belongs to another source request")
        if self.review_schema != SourceInventoryReview.model_json_schema():
            raise ValueError("source review response schema changed")
        body = self.model_dump(mode="json", exclude={"request_sha256"})
        if self.request_sha256 != digest(body):
            raise ValueError("source review request self hash changed")
        return self


class NeutralVocabulary(Record):
    target_sha256: str = Field(pattern=_HEX64)
    source_inventory_sha256: str = Field(pattern=_HEX64)
    symbols: tuple[FormulaSymbol, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_symbols(self) -> NeutralVocabulary:
        ids = [symbol.symbol_id for symbol in self.symbols]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate vocabulary symbol")
        if any(symbol.role == "decision" for symbol in self.symbols):
            raise ValueError("source vocabulary cannot contain decision outputs")
        return self


class SourceAdmission(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    status: Literal["admitted"] = "admitted"
    target_sha256: str = Field(pattern=_HEX64)
    source_request_sha256: str = Field(pattern=_HEX64)
    source_inventory_sha256: str = Field(pattern=_HEX64)
    source_review_request_sha256: str = Field(pattern=_HEX64)
    source_review_sha256: str = Field(pattern=_HEX64)
    vocabulary: NeutralVocabulary
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    admission_sha256: str = Field(pattern=_HEX64)

    @model_validator(mode="after")
    def self_hash(self) -> SourceAdmission:
        if self.vocabulary.target_sha256 != self.target_sha256:
            raise ValueError("admitted vocabulary target changed")
        if self.vocabulary.source_inventory_sha256 != self.source_inventory_sha256:
            raise ValueError("admitted vocabulary source inventory changed")
        body = self.model_dump(mode="json", exclude={"admission_sha256"})
        if self.admission_sha256 != digest(body):
            raise ValueError("source admission hash changed")
        return self


class InitialPublicPayload(Record):
    policy_text: str = Field(min_length=1)
    question: str = Field(min_length=1)
    scenario: str


class InitialGenerationRequest(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    phase: Literal["initial_generation"] = "initial_generation"
    target_sha256: str = Field(pattern=_HEX64)
    source_request_sha256: str = Field(pattern=_HEX64)
    source_admission_sha256: str = Field(pattern=_HEX64)
    vocabulary_sha256: str = Field(pattern=_HEX64)
    fixed_query: Expr
    declarations: tuple[FormulaSymbol, ...] = Field(min_length=1)
    formula_schema: dict[str, Any]
    public: InitialPublicPayload
    request_sha256: str = Field(pattern=_HEX64)

    @model_validator(mode="after")
    def self_hash(self) -> InitialGenerationRequest:
        if self.formula_schema != FormulaReply.model_json_schema():
            raise ValueError("initial FormulaReply schema changed")
        body = self.model_dump(mode="json", exclude={"request_sha256"})
        if self.request_sha256 != digest(body):
            raise ValueError("initial generation request self hash changed")
        return self


class InitialRegistration(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    phase: Literal["initial_generation"] = "initial_generation"
    target_sha256: str = Field(pattern=_HEX64)
    source_request_sha256: str = Field(pattern=_HEX64)
    source_admission_sha256: str = Field(pattern=_HEX64)
    vocabulary_sha256: str = Field(pattern=_HEX64)
    request_sha256: str = Field(pattern=_HEX64)
    request_bytes_sha256: str = Field(pattern=_HEX64)
    attempt_budget: Literal[1] = 1
    registration_sha256: str = Field(pattern=_HEX64)

    @model_validator(mode="after")
    def self_hash(self) -> InitialRegistration:
        body = self.model_dump(mode="json", exclude={"registration_sha256"})
        if self.registration_sha256 != digest(body):
            raise ValueError("initial registration self hash changed")
        return self


class PreflightReport(Record):
    protocol: Literal["source-formula-frontend-v2"] = PROTOCOL
    status: Literal["ready"] = "ready"
    target_sha256: str = Field(pattern=_HEX64)
    source_request_sha256: str = Field(pattern=_HEX64)
    source_inventory_sha256: str = Field(pattern=_HEX64)
    source_review_request_sha256: str = Field(pattern=_HEX64)
    source_review_sha256: str = Field(pattern=_HEX64)
    source_admission_sha256: str = Field(pattern=_HEX64)
    vocabulary_sha256: str = Field(pattern=_HEX64)
    initial_request_sha256: str = Field(pattern=_HEX64)
    initial_request_bytes_sha256: str = Field(pattern=_HEX64)
    registration_sha256: str = Field(pattern=_HEX64)
    checks: tuple[str, ...] = Field(min_length=1)


class FrontendPreflightError(ValueError):
    def __init__(self, code: str, reason: str):
        self.code = code
        self.reason = reason
        super().__init__(f"{code}: {reason}")


def _strict_object(raw: bytes, label: str) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise FrontendPreflightError("duplicate_json_key", f"{label}: {key}")
            result[key] = value
        return result

    try:

        def invalid_constant(value: str) -> None:
            raise FrontendPreflightError("invalid_json", f"{label}: invalid constant {value}")

        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_constant
        )
    except FrontendPreflightError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FrontendPreflightError("invalid_json", f"{label}: {error}") from error
    if not isinstance(value, dict):
        raise FrontendPreflightError("invalid_json_shape", f"{label} must be an object")
    return value


def _parse[T: BaseModel](model: type[T], raw: bytes, label: str) -> T:
    value = _strict_object(raw, label)
    try:
        return model.model_validate(value)
    except ValueError as error:
        raise FrontendPreflightError("schema", f"{label}: {error}") from error


def _trusted_hash(raw: bytes, expected: str, label: str) -> None:
    if bytes_digest(raw) != expected:
        raise FrontendPreflightError("byte_binding", f"{label} byte hash changed")


def _citation_ids(source_request: SourceDiscoveryRequest) -> set[str]:
    return {entry.citation_id for entry in source_request.citation_catalog}


def _check_quote_ids(ids: tuple[str, ...], known: set[str], label: str) -> None:
    if len(ids) != len(set(ids)):
        raise FrontendPreflightError("source_citation", f"{label} repeats a source quote")
    missing = set(ids) - known
    if missing:
        raise FrontendPreflightError(
            "source_citation", f"{label} uses unknown source quotes: {', '.join(sorted(missing))}"
        )


def validate_neutral_formula_skeleton(raw: Mapping[str, Any]) -> FormulaReply:
    """Run the actual native parser before any provider can see a request."""

    try:
        parsed = FormulaReply.model_validate(raw)
    except ValueError as error:
        raise FrontendPreflightError("formula_skeleton", str(error)) from error
    ids = [symbol.symbol_id for symbol in parsed.declarations]
    if len(ids) != len(set(ids)):
        raise FrontendPreflightError("formula_skeleton", "duplicate formula declaration")
    declared = set(ids)
    used = refs(parsed.premise) | refs(parsed.query)
    for rule in parsed.rules:
        used |= refs(rule.assertion)
    missing = used - declared
    if missing:
        raise FrontendPreflightError(
            "formula_skeleton", "undeclared formula symbols: " + ", ".join(sorted(missing))
        )
    if not set(parsed.outputs) <= declared:
        raise FrontendPreflightError("formula_skeleton", "formula output is undeclared")
    try:
        _require_boolean(parsed.premise, parsed.declarations, "formula premise")
        _require_boolean(parsed.query, parsed.declarations, "formula query")
        for rule in parsed.rules:
            _require_boolean(rule.assertion, parsed.declarations, "formula rule " + rule.rule_id)
    except ValueError as error:
        raise FrontendPreflightError("formula_skeleton", str(error)) from error
    return parsed


def make_source_request(
    target: TargetOutputBinding,
    *,
    policy_text: str,
    citation_catalog: tuple[SourceCitation, ...] | list[SourceCitation] | list[dict[str, Any]],
) -> SourceDiscoveryRequest:
    catalog = tuple(
        item if isinstance(item, SourceCitation) else SourceCitation.model_validate(item)
        for item in citation_catalog
    )
    body = {
        "protocol": PROTOCOL,
        "phase": "source_discovery",
        "target_sha256": target.target_sha256,
        "target_description": target.output_description,
        "source_sha256": text_digest(policy_text),
        "citation_catalog_sha256": digest(catalog),
        "policy_text": policy_text,
        "citation_catalog": [item.model_dump(mode="json") for item in catalog],
        "inventory_schema": deepcopy(_source_inventory_schema()),
    }
    return SourceDiscoveryRequest.model_validate({**body, "request_sha256": digest(body)})


def make_source_review_request(
    source_request: SourceDiscoveryRequest, inventory: SourceInventoryDraft
) -> SourceReviewRequest:
    if inventory.source_request_sha256 != source_request.request_sha256:
        raise FrontendPreflightError(
            "source_binding", "source inventory belongs to another discovery request"
        )
    inventory_sha = digest(inventory)
    body = {
        "protocol": PROTOCOL,
        "phase": "source_review",
        "target_sha256": source_request.target_sha256,
        "source_request_sha256": source_request.request_sha256,
        "source_inventory_sha256": inventory_sha,
        "source_request": source_request.model_dump(mode="json"),
        "source_inventory": inventory.model_dump(mode="json"),
        "review_schema": SourceInventoryReview.model_json_schema(),
    }
    return SourceReviewRequest.model_validate({**body, "request_sha256": digest(body)})


def compile_guard(guard: FactualGuard, inventory: SourceInventoryDraft) -> Expr:
    """Compile explicit unconditional circumstances to true; recheck factual guards."""

    if isinstance(guard, UnconditionalGuard):
        return Expr.boolean(True)
    predicates = {p.predicate_id: p for p in inventory.predicates}
    symbol_to_predicate = {p.symbol_id: p.predicate_id for p in inventory.predicates}
    used = refs(guard.expression)
    if not used <= set(symbol_to_predicate):
        raise FrontendPreflightError("nonfactual_guard", "guard uses unbound symbols")
    used_ids = {symbol_to_predicate[s] for s in used}
    if len(guard.predicate_ids) != len(set(guard.predicate_ids)) or used_ids != set(
        guard.predicate_ids
    ):
        raise FrontendPreflightError("nonfactual_guard", "guard predicate inventory differs")
    if any(predicates[pid].role != "fact" for pid in guard.predicate_ids):
        raise FrontendPreflightError(
            "nonfactual_guard", "conditional applicability may reference factual predicates only"
        )
    try:
        _require_boolean(guard.expression, inventory.predicates, "conditional guard")
    except ValueError as error:
        raise FrontendPreflightError("nonfactual_guard", str(error)) from error
    return guard.expression


def derive_vocabulary(
    target: TargetOutputBinding, inventory: SourceInventoryDraft
) -> NeutralVocabulary:
    inventory_sha = digest(inventory)
    return NeutralVocabulary(
        target_sha256=target.target_sha256,
        source_inventory_sha256=inventory_sha,
        symbols=tuple(
            FormulaSymbol(
                symbol_id=predicate.symbol_id,
                sort=predicate.sort,
                description=predicate.description,
                role=predicate.role,
            )
            for predicate in inventory.predicates
        ),
    )


def admit_source(
    target: TargetOutputBinding,
    source_request: SourceDiscoveryRequest,
    inventory_raw: Mapping[str, Any] | SourceInventoryDraft,
    review_request: SourceReviewRequest,
    review_raw: Mapping[str, Any] | SourceInventoryReview,
) -> SourceAdmission:
    """Freeze source-driven vocabulary only after complete independent review."""

    try:
        inventory = (
            inventory_raw
            if isinstance(inventory_raw, SourceInventoryDraft)
            else SourceInventoryDraft.model_validate(inventory_raw)
        )
        review = (
            review_raw
            if isinstance(review_raw, SourceInventoryReview)
            else SourceInventoryReview.model_validate(review_raw)
        )
    except ValueError as error:
        raise FrontendPreflightError("source_admission_schema", str(error)) from error

    if source_request.target_sha256 != target.target_sha256:
        raise FrontendPreflightError("target_binding", "source request belongs to another target")
    if source_request.target_description != target.output_description:
        raise FrontendPreflightError("target_binding", "source request target description changed")
    if (
        inventory.source_request_sha256 != source_request.request_sha256
        or inventory.target_sha256 != target.target_sha256
        or inventory.citation_catalog_sha256 != source_request.citation_catalog_sha256
    ):
        raise FrontendPreflightError("source_binding", "source inventory request binding changed")

    expected_review_request = make_source_review_request(source_request, inventory)
    if review_request != expected_review_request:
        raise FrontendPreflightError(
            "source_review_request_binding", "source review request is not code-derived"
        )

    known_quotes = _citation_ids(source_request)
    for predicate in inventory.predicates:
        _check_quote_ids(
            predicate.source_quote_ids, known_quotes, "predicate " + predicate.predicate_id
        )
    for requirement in inventory.requirements:
        _check_quote_ids(
            requirement.source_quote_ids, known_quotes, "requirement " + requirement.requirement_id
        )
        compile_guard(requirement.applies_when, inventory)
    for gap in inventory.gaps:
        _check_quote_ids(gap.source_quote_ids, known_quotes, "source gap " + gap.gap_id)

    inventory_sha = digest(inventory)
    if (
        review.source_request_sha256 != source_request.request_sha256
        or review.review_request_sha256 != review_request.request_sha256
        or review.target_sha256 != target.target_sha256
        or review.inventory_sha256 != inventory_sha
    ):
        raise FrontendPreflightError(
            "source_review_binding", "source review parent binding changed"
        )

    predicate_ids = {p.predicate_id for p in inventory.predicates}
    requirement_ids = {r.requirement_id for r in inventory.requirements}
    if set(review.reviewed_predicate_ids) != predicate_ids:
        raise FrontendPreflightError(
            "source_review_coverage", "independent review did not cover every source predicate"
        )
    if set(review.reviewed_requirement_ids) != requirement_ids:
        raise FrontendPreflightError(
            "source_review_coverage", "independent review did not cover every source requirement"
        )
    for finding in review.findings:
        if not set(finding.predicate_ids) <= predicate_ids:
            raise FrontendPreflightError(
                "source_review_binding", "review names an unknown predicate"
            )
        if not set(finding.requirement_ids) <= requirement_ids:
            raise FrontendPreflightError(
                "source_review_binding", "review names an unknown requirement"
            )
        _check_quote_ids(
            finding.source_quote_ids, known_quotes, "review finding " + finding.finding_id
        )

    if inventory.gaps:
        raise FrontendPreflightError(
            "source_gap",
            "source inventory remains incomplete: "
            + ", ".join(gap.gap_id for gap in inventory.gaps),
        )
    if not review.complete:
        raise FrontendPreflightError(
            "source_review_incomplete", "independent source review is incomplete"
        )
    if review.findings:
        raise FrontendPreflightError(
            "source_review_finding",
            "independent review found unsupported or missing source semantics: "
            + ", ".join(f.finding_id for f in review.findings),
        )

    vocabulary = derive_vocabulary(target, inventory)
    review_sha = digest(review)
    body = {
        "protocol": PROTOCOL,
        "status": "admitted",
        "target_sha256": target.target_sha256,
        "source_request_sha256": source_request.request_sha256,
        "source_inventory_sha256": inventory_sha,
        "source_review_request_sha256": review_request.request_sha256,
        "source_review_sha256": review_sha,
        "vocabulary": vocabulary.model_dump(mode="json"),
        "requirement_ids": sorted(requirement_ids),
    }
    admission = SourceAdmission.model_validate({**body, "admission_sha256": digest(body)})
    compile_neutral_skeleton(target, admission)
    return admission


def compile_neutral_skeleton(
    target: TargetOutputBinding, admission: SourceAdmission
) -> FormulaReply:
    vocabulary = admission.vocabulary
    if vocabulary.target_sha256 != target.target_sha256:
        raise FrontendPreflightError("target_binding", "vocabulary belongs to a different target")
    if target.output_symbol_id in {symbol.symbol_id for symbol in vocabulary.symbols}:
        raise FrontendPreflightError(
            "role_binding", "target output collides with the source vocabulary"
        )
    raw = {
        "declarations": [
            *(symbol.model_dump(mode="json") for symbol in vocabulary.symbols),
            {
                "symbol_id": target.output_symbol_id,
                "sort": "Bool",
                "description": target.output_description,
                "role": "decision",
            },
        ],
        "rules": [],
        "premise": Expr.boolean(True).model_dump(mode="json"),
        "query": target.query.model_dump(mode="json"),
        "outputs": [target.output_symbol_id],
        "premise_evidence": [],
        "question_evidence": [],
        "interpretation": "Code-derived neutral skeleton over the admitted source vocabulary.",
        "uncertainties": [],
    }
    return validate_neutral_formula_skeleton(raw)


def make_initial_request(
    target: TargetOutputBinding,
    admission: SourceAdmission,
    source_request: SourceDiscoveryRequest,
    *,
    policy_text: str,
    question: str,
    scenario: str,
) -> InitialGenerationRequest:
    if source_request.target_sha256 != target.target_sha256:
        raise FrontendPreflightError("target_binding", "source request belongs to another target")
    if admission.target_sha256 != target.target_sha256:
        raise FrontendPreflightError("target_binding", "source admission belongs to another target")
    if admission.source_request_sha256 != source_request.request_sha256:
        raise FrontendPreflightError(
            "source_binding", "source admission belongs to another request"
        )
    if policy_text != source_request.policy_text:
        raise FrontendPreflightError(
            "source_binding", "initial policy text differs from source snapshot"
        )
    skeleton = compile_neutral_skeleton(target, admission)
    public = InitialPublicPayload(policy_text=policy_text, question=question, scenario=scenario)
    body = {
        "protocol": PROTOCOL,
        "phase": "initial_generation",
        "target_sha256": target.target_sha256,
        "source_request_sha256": source_request.request_sha256,
        "source_admission_sha256": admission.admission_sha256,
        "vocabulary_sha256": digest(admission.vocabulary),
        "fixed_query": target.query.model_dump(mode="json"),
        "declarations": [s.model_dump(mode="json") for s in skeleton.declarations],
        "formula_schema": FormulaReply.model_json_schema(),
        "public": public.model_dump(mode="json"),
    }
    return InitialGenerationRequest.model_validate({**body, "request_sha256": digest(body)})


def make_registration(
    initial_request: InitialGenerationRequest, request_bytes: bytes
) -> InitialRegistration:
    if request_bytes != canonical_bytes(initial_request):
        raise FrontendPreflightError(
            "request_encoding", "registration must be built from canonical initial-request bytes"
        )
    body = {
        "protocol": PROTOCOL,
        "phase": "initial_generation",
        "target_sha256": initial_request.target_sha256,
        "source_request_sha256": initial_request.source_request_sha256,
        "source_admission_sha256": initial_request.source_admission_sha256,
        "vocabulary_sha256": initial_request.vocabulary_sha256,
        "request_sha256": initial_request.request_sha256,
        "request_bytes_sha256": bytes_digest(request_bytes),
        "attempt_budget": 1,
    }
    return InitialRegistration.model_validate({**body, "registration_sha256": digest(body)})


def preflight_dispatch(
    *,
    target: TargetOutputBinding,
    source_request_bytes: bytes,
    source_inventory_bytes: bytes,
    source_review_request_bytes: bytes,
    source_review_bytes: bytes,
    initial_request_bytes: bytes,
    registration_bytes: bytes,
    expected_source_request_bytes_sha256: str,
    expected_source_inventory_bytes_sha256: str,
    expected_source_review_request_bytes_sha256: str,
    expected_source_review_bytes_sha256: str,
    expected_initial_request_bytes_sha256: str,
    expected_registration_bytes_sha256: str,
) -> PreflightReport:
    """Validate every parent, exact byte binding and native schema before dispatch."""

    for raw, expected, label in (
        (source_request_bytes, expected_source_request_bytes_sha256, "source discovery request"),
        (source_inventory_bytes, expected_source_inventory_bytes_sha256, "source inventory"),
        (
            source_review_request_bytes,
            expected_source_review_request_bytes_sha256,
            "source review request",
        ),
        (source_review_bytes, expected_source_review_bytes_sha256, "source review"),
        (
            initial_request_bytes,
            expected_initial_request_bytes_sha256,
            "initial generation request",
        ),
        (registration_bytes, expected_registration_bytes_sha256, "initial registration"),
    ):
        _trusted_hash(raw, expected, label)

    source_request = _parse(
        SourceDiscoveryRequest, source_request_bytes, "source discovery request"
    )
    inventory = _parse(SourceInventoryDraft, source_inventory_bytes, "source inventory")
    review_request = _parse(
        SourceReviewRequest, source_review_request_bytes, "source review request"
    )
    review = _parse(SourceInventoryReview, source_review_bytes, "source review")
    admission = admit_source(target, source_request, inventory, review_request, review)
    initial = _parse(InitialGenerationRequest, initial_request_bytes, "initial generation request")
    registration = _parse(InitialRegistration, registration_bytes, "initial registration")

    expected_initial = make_initial_request(
        target,
        admission,
        source_request,
        policy_text=initial.public.policy_text,
        question=initial.public.question,
        scenario=initial.public.scenario,
    )
    if initial != expected_initial:
        raise FrontendPreflightError("initial_binding", "initial request is not code-derived")
    if initial.fixed_query != target.query:
        raise FrontendPreflightError("query_binding", "initial query differs from frozen target")

    skeleton = compile_neutral_skeleton(target, admission)
    if tuple(initial.declarations) != tuple(skeleton.declarations):
        raise FrontendPreflightError(
            "vocabulary_binding", "generation declarations differ from admitted source vocabulary"
        )
    validate_neutral_formula_skeleton(skeleton.model_dump(mode="json"))

    expected_registration = make_registration(initial, initial_request_bytes)
    if registration != expected_registration:
        raise FrontendPreflightError(
            "registration_binding", "initial registration differs from exact request bytes"
        )

    return PreflightReport(
        target_sha256=target.target_sha256,
        source_request_sha256=source_request.request_sha256,
        source_inventory_sha256=digest(inventory),
        source_review_request_sha256=review_request.request_sha256,
        source_review_sha256=digest(review),
        source_admission_sha256=admission.admission_sha256,
        vocabulary_sha256=digest(admission.vocabulary),
        initial_request_sha256=initial.request_sha256,
        initial_request_bytes_sha256=bytes_digest(initial_request_bytes),
        registration_sha256=registration.registration_sha256,
        checks=(
            "trusted byte hashes",
            "source request self hash and citations",
            "source inventory typed requirement coverage",
            "factual-only applicability guards",
            "code-derived independent review request and schema",
            "independent source review coverage",
            "source-driven vocabulary freeze",
            "native FormulaReply skeleton parser",
            "code-derived target/query binding",
            "sanitized generation vocabulary binding",
            "registration/request byte binding",
        ),
    )


def dispatch_after_preflight[T](
    *,
    dispatcher: Callable[[InitialGenerationRequest], T],
    target: TargetOutputBinding,
    source_request_bytes: bytes,
    source_inventory_bytes: bytes,
    source_review_request_bytes: bytes,
    source_review_bytes: bytes,
    initial_request_bytes: bytes,
    registration_bytes: bytes,
    expected_source_request_bytes_sha256: str,
    expected_source_inventory_bytes_sha256: str,
    expected_source_review_request_bytes_sha256: str,
    expected_source_review_bytes_sha256: str,
    expected_initial_request_bytes_sha256: str,
    expected_registration_bytes_sha256: str,
) -> T:
    """Only call ``dispatcher`` after the complete local preflight succeeds."""

    preflight_dispatch(
        target=target,
        source_request_bytes=source_request_bytes,
        source_inventory_bytes=source_inventory_bytes,
        source_review_request_bytes=source_review_request_bytes,
        source_review_bytes=source_review_bytes,
        initial_request_bytes=initial_request_bytes,
        registration_bytes=registration_bytes,
        expected_source_request_bytes_sha256=expected_source_request_bytes_sha256,
        expected_source_inventory_bytes_sha256=expected_source_inventory_bytes_sha256,
        expected_source_review_request_bytes_sha256=expected_source_review_request_bytes_sha256,
        expected_source_review_bytes_sha256=expected_source_review_bytes_sha256,
        expected_initial_request_bytes_sha256=expected_initial_request_bytes_sha256,
        expected_registration_bytes_sha256=expected_registration_bytes_sha256,
    )
    initial = _parse(InitialGenerationRequest, initial_request_bytes, "initial generation request")
    return dispatcher(initial)
