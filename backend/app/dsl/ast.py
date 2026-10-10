from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from fractions import Fraction
from math import gcd
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    field_serializer,
    field_validator,
    model_validator,
)


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rational(FrozenModel):
    numerator: int
    denominator: int = 1

    @model_validator(mode="after")
    def normalized(self) -> Rational:
        if self.denominator == 0:
            raise ValueError("rational denominator cannot be zero")
        sign = -1 if self.denominator < 0 else 1
        divisor = gcd(abs(self.numerator), abs(self.denominator))
        numerator = sign * self.numerator // divisor
        denominator = abs(self.denominator) // divisor
        object.__setattr__(self, "numerator", numerator)
        object.__setattr__(self, "denominator", denominator)
        return self

    def as_fraction(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)

    @classmethod
    def from_value(cls, value: int | str | Fraction) -> Rational:
        fraction = value if isinstance(value, Fraction) else Fraction(value)
        return cls(numerator=fraction.numerator, denominator=fraction.denominator)


class SortKind(StrEnum):
    BOOL = "Bool"
    INT = "Int"
    REAL = "Real"
    ENUM = "Enum"


class Sort(FrozenModel):
    kind: SortKind
    enum_id: str | None = None

    @model_validator(mode="after")
    def validate_enum(self) -> Sort:
        if self.kind == SortKind.ENUM and not self.enum_id:
            raise ValueError("Enum sort requires enum_id")
        if self.kind != SortKind.ENUM and self.enum_id is not None:
            raise ValueError("enum_id is only valid for Enum sort")
        return self


BOOL = Sort(kind=SortKind.BOOL)
INT = Sort(kind=SortKind.INT)
REAL = Sort(kind=SortKind.REAL)


class SourceRef(FrozenModel):
    span_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def ordered(self) -> SourceRef:
        if self.end < self.start:
            raise ValueError("source end must be >= start")
        return self


class SymbolBounds(FrozenModel):
    minimum: str | None = None
    maximum: str | None = None

    @model_validator(mode="after")
    def ordered(self) -> SymbolBounds:
        if self.minimum is not None and self.maximum is not None:
            if Fraction(self.minimum) > Fraction(self.maximum):
                raise ValueError("minimum cannot exceed maximum")
        return self


class DeclarationStatus(StrEnum):
    DRAFT = "DRAFT"
    REVIEWED = "REVIEWED"
    PUBLISHED = "PUBLISHED"


class EnumDecl(FrozenModel):
    kind: Literal["enum"] = "enum"
    enum_id: str
    name: str
    members: tuple[str, ...]
    provenance: tuple[SourceRef, ...] = ()

    @model_validator(mode="after")
    def members_valid(self) -> EnumDecl:
        if not self.members:
            raise ValueError("enum must have at least one member")
        if len(set(self.members)) != len(self.members):
            raise ValueError("enum members must be unique")
        return self


class SymbolDecl(FrozenModel):
    kind: Literal["symbol"] = "symbol"
    symbol_id: str
    name: str
    sort: Sort
    description: str
    action_id: str | None = None
    modality: Literal["may", "must", "must_not"] | None = None
    # B0+ typed actor. None == applicant. Effective actor identity is included
    # in the semantic hash because it can change deterministic answer matching;
    # redundant metadata already encoded by a non-applicant symbol id is normalized.
    actor: Literal["applicant", "employer", "agency", "court", "authority", "other"] | None = None
    actor_label: str | None = None
    exclusive: bool | None = None
    patient_label: str | None = None
    beneficiary_label: str | None = None

    @model_validator(mode="after")
    def action_identity_valid(self) -> SymbolDecl:
        if (self.action_id is None) != (self.modality is None):
            raise ValueError("action_id and modality must be declared together")
        if self.action_id is not None:
            if not self.action_id.strip() or self.sort.kind != SortKind.BOOL:
                raise ValueError("deontic action identity requires a nonempty id and Bool sort")
        return self

    bounds: SymbolBounds | None = None
    aliases: tuple[str, ...] = ()
    provenance: tuple[SourceRef, ...] = ()
    status: DeclarationStatus = DeclarationStatus.DRAFT


class AliasDecl(FrozenModel):
    """A reviewed vocabulary alias that resolves to one canonical symbol.

    Alias declarations never create solver variables. Expressions continue to
    reference the stable ``target_symbol_id``; the alias is used only by
    natural-language retrieval, review, and audit surfaces.
    """

    kind: Literal["alias"] = "alias"
    alias_id: str
    name: str
    target_symbol_id: str
    description: str = ""
    provenance: tuple[SourceRef, ...] = ()
    status: DeclarationStatus = DeclarationStatus.DRAFT


class GroupDecl(FrozenModel):
    """A scenario-bounded collection of individuals sharing boolean attributes.

    Formalization declares *that* a policy quantifies over some role (e.g.
    "all licensed operators") without knowing how many such
    people exist in any given scenario -- that count, and each member's
    attribute values, are supplied later and separately, per scenario, via
    GroupInstantiation (see Claim.group_instantiations). This keeps forall/
    exists fully decidable by construction: at solve time each expands to a
    finite conjunction/disjunction over however many members that scenario's
    instantiation actually supplies, never an unbounded SMT quantifier.
    """

    kind: Literal["group"] = "group"
    group_id: str
    name: str
    attributes: tuple[str, ...]
    description: str = ""
    provenance: tuple[SourceRef, ...] = ()
    status: DeclarationStatus = DeclarationStatus.DRAFT

    @model_validator(mode="after")
    def attributes_valid(self) -> GroupDecl:
        if not self.attributes:
            raise ValueError("group must declare at least one attribute")
        if len(set(self.attributes)) != len(self.attributes):
            raise ValueError("group attributes must be unique")
        return self


Declaration = EnumDecl | SymbolDecl | AliasDecl | GroupDecl


class ExprOp(StrEnum):
    REF = "ref"
    BOOL = "bool"
    INT = "int"
    REAL = "real"
    ENUM = "enum"
    NOT = "not"
    AND = "and"
    OR = "or"
    IMPLIES = "implies"
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    ADD = "add"
    SUB = "sub"
    MUL = "mul"
    DIV = "div"
    FORALL = "forall"
    EXISTS = "exists"


class Expr(FrozenModel):
    """Closed expression AST.

    A single model is used rather than executable code or free-form solver syntax.
    The post-validator enforces the exact fields permitted for each operation.
    """

    op: ExprOp
    symbol_id: str | None = None
    bool_value: bool | None = None
    int_value: int | None = None
    real_value: Rational | None = None
    enum_id: str | None = None
    enum_member: str | None = None
    group_id: str | None = None
    attribute: str | None = None
    arg: Expr | None = None
    args: tuple[Expr, ...] = ()
    left: Expr | None = None
    right: Expr | None = None
    antecedent: Expr | None = None
    consequent: Expr | None = None

    @model_validator(mode="after")
    def operation_shape(self) -> Expr:
        unary = {ExprOp.NOT}
        variadic = {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}
        binary = {
            ExprOp.EQ,
            ExprOp.NE,
            ExprOp.LT,
            ExprOp.LE,
            ExprOp.GT,
            ExprOp.GE,
            ExprOp.SUB,
            ExprOp.DIV,
        }
        scalar_fields = {
            "symbol_id": self.symbol_id,
            "bool_value": self.bool_value,
            "int_value": self.int_value,
            "real_value": self.real_value,
            "enum_id": self.enum_id,
            "enum_member": self.enum_member,
            "group_id": self.group_id,
            "attribute": self.attribute,
        }
        if self.op == ExprOp.REF:
            self._require(self.symbol_id is not None, "ref requires symbol_id")
        elif self.op == ExprOp.BOOL:
            self._require(self.bool_value is not None, "bool requires bool_value")
        elif self.op == ExprOp.INT:
            self._require(self.int_value is not None, "int requires int_value")
        elif self.op == ExprOp.REAL:
            self._require(self.real_value is not None, "real requires real_value")
        elif self.op == ExprOp.ENUM:
            self._require(
                bool(self.enum_id and self.enum_member), "enum requires enum_id and enum_member"
            )
        elif self.op in unary:
            self._require(self.arg is not None, f"{self.op} requires arg")
        elif self.op in variadic:
            if self.op not in (ExprOp.AND, ExprOp.OR):
                self._require(len(self.args) > 0, f"{self.op} requires non-empty args")
        elif self.op in binary:
            self._require(
                self.left is not None and self.right is not None,
                f"{self.op} requires left and right",
            )
        elif self.op == ExprOp.IMPLIES:
            self._require(
                self.antecedent is not None and self.consequent is not None,
                "implies requires antecedent and consequent",
            )
        elif self.op in (ExprOp.FORALL, ExprOp.EXISTS):
            self._require(
                bool(self.group_id and self.attribute),
                f"{self.op} requires group_id and attribute",
            )

        allowed: dict[ExprOp, set[str]] = {
            ExprOp.REF: {"symbol_id"},
            ExprOp.BOOL: {"bool_value"},
            ExprOp.INT: {"int_value"},
            ExprOp.REAL: {"real_value"},
            ExprOp.ENUM: {"enum_id", "enum_member"},
            ExprOp.NOT: {"arg"},
            ExprOp.AND: {"args"},
            ExprOp.OR: {"args"},
            ExprOp.ADD: {"args"},
            ExprOp.MUL: {"args"},
            ExprOp.IMPLIES: {"antecedent", "consequent"},
            ExprOp.FORALL: {"group_id", "attribute"},
            ExprOp.EXISTS: {"group_id", "attribute"},
            **{op: {"left", "right"} for op in binary},
        }
        populated = {name for name, value in scalar_fields.items() if value is not None}
        populated |= {
            name
            for name in ("arg", "left", "right", "antecedent", "consequent")
            if getattr(self, name) is not None
        }
        if self.args:
            populated.add("args")
        extras = populated - allowed[self.op]
        self._require(not extras, f"fields not permitted for {self.op}: {sorted(extras)}")
        return self

    @staticmethod
    def _require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    @classmethod
    def ref(cls, symbol_id: str) -> Expr:
        return cls(op=ExprOp.REF, symbol_id=symbol_id)

    @classmethod
    def boolean(cls, value: bool) -> Expr:
        return cls(op=ExprOp.BOOL, bool_value=value)

    @classmethod
    def integer(cls, value: int) -> Expr:
        return cls(op=ExprOp.INT, int_value=value)

    @classmethod
    def rational(cls, numerator: int, denominator: int = 1) -> Expr:
        return cls(
            op=ExprOp.REAL, real_value=Rational(numerator=numerator, denominator=denominator)
        )

    @classmethod
    def enum_value(cls, enum_id: str, member: str) -> Expr:
        return cls(op=ExprOp.ENUM, enum_id=enum_id, enum_member=member)

    @classmethod
    def forall(cls, group_id: str, attribute: str) -> Expr:
        return cls(op=ExprOp.FORALL, group_id=group_id, attribute=attribute)

    @classmethod
    def exists(cls, group_id: str, attribute: str) -> Expr:
        return cls(op=ExprOp.EXISTS, group_id=group_id, attribute=attribute)


class ReviewStatus(StrEnum):
    DRAFT = "DRAFT"
    REVIEWED = "REVIEWED"
    PUBLISHED = "PUBLISHED"


class Rule(FrozenModel):
    source_relation: Literal["enables", "necessary"] | None = None
    source_condition: Expr | None = None
    source_outcome: Expr | None = None
    # Compiler-native lineage. These fields are diagnostic/provenance metadata,
    # not logical semantics: they identify the exact CAR record and source text
    # from which this emitted rule was deterministically produced.
    source_atom_index: int | None = Field(default=None, ge=0)
    source_quote: str | None = None
    source_transform: str | None = None
    rule_id: str
    name: str
    guard: Expr = Field(default_factory=lambda: Expr.boolean(True))
    exceptions: tuple[Expr, ...] = ()
    assertion: Expr
    provenance: tuple[SourceRef, ...] = ()
    review_status: ReviewStatus = ReviewStatus.DRAFT
    author: str = "UNKNOWN"


class Ambiguity(FrozenModel):
    ambiguity_id: str
    message: str
    blocking: bool = True
    provenance: tuple[SourceRef, ...] = ()


class UnsupportedFragment(FrozenModel):
    text: str
    reason: str
    provenance: tuple[SourceRef, ...] = ()


type JsonScalar = str | int | float | bool | None
type BuildMetadataItems = Annotated[
    tuple[tuple[str, JsonScalar], ...],
    WithJsonSchema({"type": "object", "additionalProperties": True}),
]


def freeze_build_metadata(
    value: Mapping[str, JsonScalar],
) -> tuple[tuple[str, JsonScalar], ...]:
    return tuple(sorted(value.items()))


class PolicyModule(FrozenModel):
    dsl_version: Literal["0.1"] = "0.1"
    module_id: str
    source_document_ids: tuple[str, ...] = ()
    declarations: tuple[Declaration, ...]
    rules: tuple[Rule, ...]
    ambiguities: tuple[Ambiguity, ...] = ()
    unsupported_fragments: tuple[UnsupportedFragment, ...] = ()
    # Stored internally as a sorted tuple so the frozen module is deeply
    # immutable and hash-safe. The JSON wire format remains an object.
    build_metadata: BuildMetadataItems = Field(
        default_factory=tuple, json_schema_extra={"default": {}}
    )

    @field_validator("build_metadata", mode="before")
    @classmethod
    def normalize_build_metadata(
        cls,
        value: object,
    ) -> tuple[tuple[str, JsonScalar], ...]:
        if value is None:
            return ()
        if isinstance(value, Mapping):
            raw_items = tuple(value.items())
        elif isinstance(value, (tuple, list)):
            raw_items = tuple(value)
        else:
            raise TypeError("build_metadata must be an object or key/value sequence")

        normalized: list[tuple[str, JsonScalar]] = []
        for item in raw_items:
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                raise TypeError("build_metadata entries must be key/value pairs")
            key, scalar = item
            if not isinstance(key, str):
                raise TypeError("build_metadata keys must be strings")
            if scalar is not None and not isinstance(scalar, (str, int, float, bool)):
                raise TypeError("build_metadata values must be JSON scalars")
            normalized.append((key, scalar))
        return tuple(sorted(normalized))

    @field_validator("build_metadata")
    @classmethod
    def validate_build_metadata(
        cls, value: tuple[tuple[str, JsonScalar], ...]
    ) -> tuple[tuple[str, JsonScalar], ...]:
        keys = [key for key, _ in value]
        if len(keys) != len(set(keys)):
            raise ValueError("build_metadata keys must be unique")
        return tuple(sorted(value))

    @field_serializer("build_metadata")
    def serialize_build_metadata(
        self, value: tuple[tuple[str, JsonScalar], ...]
    ) -> dict[str, JsonScalar]:
        return dict(value)


class GroupMember(FrozenModel):
    """One scenario-specific member of a declared group.

    ``values`` gives known attribute truth values for this member as
    (attribute_name, value) pairs; an attribute the group declares but this
    member's values omit is unknown for this member -- it compiles to an
    unconstrained (free) boolean, exactly like an ordinary symbol the premise
    never mentions. This mirrors the existing "silence means free variable,
    not false" semantics rather than introducing a new one.
    """

    member_id: str
    values: tuple[tuple[str, bool], ...] = ()
    # Optional free-text note the scenario compiler sometimes attaches when
    # documenting an inferred/synthetic member. Harmless; ignored by the
    # solver. Added so extra="forbid" does not reject otherwise-valid
    # group_instantiations that include a brief explanation.
    text: str | None = None

    @model_validator(mode="after")
    def values_valid(self) -> GroupMember:
        attrs = [name for name, _ in self.values]
        if len(set(attrs)) != len(attrs):
            raise ValueError(f"member {self.member_id} has duplicate attribute values")
        return self


class GroupInstantiation(FrozenModel):
    """Scenario-specific membership for one declared GroupDecl.

    Established by scenario/claim translation, never by policy formalization
    -- the same is-a-fact-about-*this*-scenario boundary that already
    separates Claim.premise from PolicyModule. An empty ``members`` tuple is
    a deliberate, meaningful claim ("this scenario has zero such people"),
    distinct from omitting a GroupInstantiation for a group entirely (which
    means cardinality is simply unknown, and is a validation error at solve
    time if that group is actually referenced by the claim).
    """

    group_id: str
    members: tuple[GroupMember, ...] = ()

    @model_validator(mode="after")
    def members_valid(self) -> GroupInstantiation:
        ids = [m.member_id for m in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError(f"group {self.group_id} has duplicate member_id values")
        return self


class Claim(FrozenModel):
    claim_id: str
    premise: Expr
    conclusion: Expr
    source_text: str
    source_spans: tuple[SourceRef, ...] = ()
    unsupported_fragments: tuple[UnsupportedFragment, ...] = ()
    group_instantiations: tuple[GroupInstantiation, ...] = ()

    @model_validator(mode="after")
    def group_instantiations_valid(self) -> Claim:
        gids = [gi.group_id for gi in self.group_instantiations]
        if len(set(gids)) != len(gids):
            raise ValueError("duplicate group_id in group_instantiations")
        return self


class ClaimBatch(FrozenModel):
    claims: tuple[Claim, ...] = ()
    ambiguities: tuple[Ambiguity, ...] = ()
    unsupported_fragments: tuple[UnsupportedFragment, ...] = ()
