from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import Ambiguity, Claim, Declaration, Rule, UnsupportedFragment

Actor = Literal["applicant", "employer", "agency", "court", "authority", "other"]


class AtomGroup(BaseModel):
    """A quantified role a condition/action attribute is being asserted over.

    Only set when the fact concerns an unfixed number of people by role
    ("all licensed operators", "every committee member"), not a single
    fixed party ("the requester") — see ATOM_PROMPT in app.llm.services.
    """

    model_config = ConfigDict(extra="forbid")
    role_label: str = Field(min_length=1, max_length=200)
    attribute_label: str = Field(min_length=1, max_length=200)


class ConditionExpression(BaseModel):
    """Boolean CAR condition; fact labels are interned by the policy compiler."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["fact", "bool", "not", "and", "or", "implies"]
    label: str | None = None
    bool_value: bool | None = None
    arg: ConditionExpression | None = None
    args: list[ConditionExpression] = Field(default_factory=list)
    antecedent: ConditionExpression | None = None
    consequent: ConditionExpression | None = None

    @model_validator(mode="after")
    def shape(self) -> ConditionExpression:
        fields = {
            "fact": {"label"}, "bool": {"bool_value"}, "not": {"arg"},
            "and": {"args"}, "or": {"args"},
            "implies": {"antecedent", "consequent"},
        }[self.op]
        for name in ("label", "bool_value", "arg", "args", "antecedent", "consequent"):
            value = getattr(self, name)
            if name not in fields and value is not None and value != []:
                raise ValueError(f"{self.op} does not accept {name}")
        if self.op == "fact" and (not self.label or not self.label.strip()):
            raise ValueError("fact requires a label")
        if self.op == "bool" and self.bool_value is None:
            raise ValueError("bool requires bool_value")
        if self.op == "not" and self.arg is None:
            raise ValueError("not requires arg")
        if self.op in ("and", "or") and not self.args:
            raise ValueError(f"{self.op} requires at least one arg; use an explicit bool node for constants")
        if self.op == "implies" and (self.antecedent is None or self.consequent is None):
            raise ValueError("implies requires both operands")
        return self


class AtomCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, min_length=1, max_length=200)
    polarity: Literal["positive", "negative"] = "positive"
    group: AtomGroup | None = None
    expression: ConditionExpression | None = None
    actor: Actor = "applicant"
    actor_label: str | None = None

    @model_validator(mode="after")
    def content(self) -> AtomCondition:
        if self.label is None and self.expression is None:
            raise ValueError("condition requires a fact label or Boolean expression")
        if self.group is not None and self.expression is not None:
            raise ValueError("group metadata belongs to an atomic condition")
        if self.actor == "other" and not (self.actor_label and self.actor_label.strip()):
            raise ValueError("actor_label is required when actor is other")
        return self


class AtomAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=200)
    modality: Literal["may", "must", "must_not"]
    group: AtomGroup | None = None
    actor: Actor = "applicant"
    actor_label: str | None = None
    exclusive: bool = False
    patient_label: str | None = Field(default=None, min_length=1, max_length=200)
    beneficiary_label: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def actor_other_needs_label(self) -> AtomAction:
        if self.actor == "other" and not (self.actor_label and self.actor_label.strip()):
            raise ValueError("actor_label is required when actor is other")
        return self


class AtomUnsupported(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=500)


class SourceExcerpt(BaseModel):
    """Exact Unicode code-point offsets into the supplied policy span."""

    model_config = ConfigDict(extra="forbid")
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)

    @model_validator(mode="after")
    def nonempty_range(self) -> SourceExcerpt:
        if self.end <= self.start or self.end - self.start != len(self.quote):
            raise ValueError("source excerpt requires an exact nonempty half-open range")
        return self


class ConditionScope(BaseModel):
    """Reuse of a source condition, never a new factual assertion/definition."""

    model_config = ConfigDict(extra="forbid")
    scope_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    direction: Literal["enables", "necessary"]
    condition: AtomCondition
    parents: list[str] = Field(default_factory=list)
    evidence: SourceExcerpt
    members: list[SourceExcerpt] = Field(min_length=1)


class AtomEnvelope(BaseModel):
    """Closed structured-output contract for one CAR (condition/action/relation)
    atom — one discourse-tree leaf's worth of English, per app.llm.services.ATOM_PROMPT.

    Deliberately does NOT carry symbol_id, declarations, or Expr/Rule content:
    those are assembled deterministically downstream by
    app.policy_builder.relation_rules.compose_envelope_from_trees, which is
    also what enforces necessity-vs-sufficiency for the "relation" field
    rather than trusting the model to author the implication directly.
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal["condition", "action", "procedure", "mixed"] = "mixed"
    condition: AtomCondition | None = None
    conditions: list[AtomCondition] = Field(default_factory=list)
    condition_logic: Literal["all", "any"] = "all"
    action: AtomAction | None = None
    relation: (
        Literal["necessary", "enables", "prohibits", "alternative", "exception", "obligation"] | None
    ) = None
    unsupported: AtomUnsupported | None = None
    guard: AtomCondition | None = None
    exceptions: list[AtomCondition] = Field(default_factory=list)
    overrides: int | None = Field(default=None, ge=0)
    source_quote: str | None = None
    # Inherited heading/list-introduction constraints must be represented as
    # source-backed scope, never inferred from a nearby unrelated paragraph.
    scope_conditions: list[AtomCondition] = Field(default_factory=list)
    scope_logic: Literal["all", "any"] = "all"
    scope_quote: str | None = None
    scope_id: str | None = None
    scope_refs: list[str] = Field(default_factory=list)
    source_evidence: SourceExcerpt | None = None

    @model_validator(mode="after")
    def supported_relation(self) -> AtomEnvelope:
        if self.scope_refs:
            if len(set(self.scope_refs)) != len(self.scope_refs):
                raise ValueError("duplicate condition scope reference")
            if self.source_evidence is None or self.source_evidence.quote != self.source_quote:
                raise ValueError("scope references require exact child source_evidence matching source_quote")
            if self.scope_conditions or self.scope_quote:
                raise ValueError("use either scope references or legacy inherited scope metadata")
            if self.unsupported or self.relation not in ("enables", "necessary") or not self.action:
                raise ValueError("condition scope references require an enables/necessary action rule")
        if self.scope_conditions and (not self.scope_quote or not self.scope_quote.strip()):
            raise ValueError("inherited scope requires a verbatim scope_quote")
        if self.scope_quote and not self.scope_conditions:
            raise ValueError("scope_quote without represented scope conditions")
        if self.unsupported is not None:
            return self  # Diagnostic content is retained, never compiled.
        # ``kind`` is descriptive provenance, not a semantic veto. A procedural
        # source unit may still express a fully representable norm (for example,
        # "after you apply, send form C1"). Only records carrying ``unsupported``
        # are diagnostic-only; otherwise the ordinary condition/action/relation
        # invariants below decide whether the record is compilable.
        has_condition = self.condition is not None or bool(self.conditions)
        if self.kind == "procedure" and not has_condition and self.action is None:
            raise ValueError("procedure without logical content must report unsupported content")
        if has_condition and self.action is not None and self.relation is None:
            raise ValueError("a condition/action record requires an explicit relation")
        if self.relation == "exception":
            # An exception clause may attach via ``overrides`` or by sharing an
            # action with a previously emitted rule; it must still name the
            # defeating condition.
            if not has_condition and not self.exceptions:
                raise ValueError("an exception record requires a condition")
            return self
        if self.overrides is not None and (has_condition or self.exceptions):
            # Separate exception clause pointing at another atom: no relation
            # of its own is required.
            return self
        if self.relation is not None and (not has_condition or self.action is None):
            raise ValueError("a relation requires both condition and action; use bool true for an unconditional norm")
        if (self.guard is not None or self.exceptions) and self.relation is None and self.overrides is None:
            raise ValueError("guard and exceptions require a relation-bearing record")
        return self


class AtomListEnvelope(BaseModel):
    """Closed structured-output contract for monolithic CAR extraction: a
    LIST of self-contained atoms covering an entire evidence block in one
    call, per app.llm.services.CAR_LIST_PROMPT. Each atom is independently
    self-contained (see AtomEnvelope) — there's no discourse tree here to
    supply a relation from context, so an atom stating a full conditional
    must carry its own "relation". Composed via
    app.policy_builder.relation_rules.compose_envelope_from_atoms.
    """

    model_config = ConfigDict(extra="forbid")
    atoms: list[AtomEnvelope] = Field(default_factory=list)
    scope_definitions: list[ConditionScope] = Field(default_factory=list, max_length=256)


class PolicyUnitEnvelope(BaseModel):
    """Closed structured-output contract for one source-bound policy unit."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["0.2"] = "0.2"
    proposal_id: str
    proposer_id: str
    document_id: str
    span_ids: list[str] = Field(min_length=1)
    base_module_id: str | None = None
    base_policy_semantic_hash: str | None = None
    declarations: list[Declaration] = Field(default_factory=list)
    rules: list[Rule] = Field(default_factory=list)
    ambiguities: list[Ambiguity] = Field(default_factory=list)
    unsupported_fragments: list[UnsupportedFragment] = Field(default_factory=list)

    @model_validator(mode="after")
    def no_silent_empty_output(self) -> PolicyUnitEnvelope:
        if (
            not self.declarations
            and not self.rules
            and not self.ambiguities
            and not self.unsupported_fragments
        ):
            raise ValueError(
                "empty policy unit must explicitly report ambiguity or unsupported content"
            )
        if len(set(self.span_ids)) != len(self.span_ids):
            raise ValueError("span_ids must be unique")
        if (self.base_module_id is None) != (self.base_policy_semantic_hash is None):
            raise ValueError(
                "base_module_id and base_policy_semantic_hash must be supplied together"
            )
        return self


# Backward-compatible alias retained for callers from seed 0.1.
PolicyUnitProposal = PolicyUnitEnvelope


class TranslationEnvelope(BaseModel):
    """Closed structured-output contract for a claim translator response."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["0.2"] = "0.2"
    claims: list[Claim] = Field(default_factory=list)
    ambiguities: list[Ambiguity] = Field(default_factory=list)
    unsupported_fragments: list[UnsupportedFragment] = Field(default_factory=list)
    translator_id: str
    policy_model_id: str
    policy_semantic_hash: str

    @model_validator(mode="after")
    def no_silent_empty_output(self) -> TranslationEnvelope:
        if not self.claims and not self.ambiguities and not self.unsupported_fragments:
            raise ValueError(
                "empty translation must explicitly report ambiguity or unsupported content"
            )
        claim_ids = [claim.claim_id for claim in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("claim ids must be unique within one translator output")
        return self


class AnswerRevisionEnvelope(BaseModel):
    """Closed structured-output contract for one answer-revision proposal."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["0.4"] = "0.4"
    revision_id: str
    reviser_id: str
    revised_answer: str = Field(min_length=1, max_length=20_000)
    change_summary: list[str] = Field(default_factory=list, max_length=20)
    unsupported_additions: list[str] = Field(default_factory=list, max_length=20)
    no_change_reason: str | None = None

    @model_validator(mode="after")
    def consistent_no_change(self) -> AnswerRevisionEnvelope:
        if self.no_change_reason is not None and self.change_summary:
            raise ValueError("no_change_reason cannot be combined with change_summary")
        return self
