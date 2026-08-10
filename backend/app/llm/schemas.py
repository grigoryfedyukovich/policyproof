from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import Ambiguity, Claim, Declaration, Rule, UnsupportedFragment


class AtomGroup(BaseModel):
    """A quantified role a condition/action attribute is being asserted over.

    Only set when the fact concerns an unfixed number of people by role
    ("everyone with parental responsibility", "all directors"), not a single
    fixed party ("the applicant") — see ATOM_PROMPT in app.llm.services.
    """

    model_config = ConfigDict(extra="forbid")
    role_label: str = Field(min_length=1, max_length=200)
    attribute_label: str = Field(min_length=1, max_length=200)


class AtomCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=200)
    polarity: Literal["positive", "negative"] = "positive"
    group: AtomGroup | None = None


class AtomAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=200)
    modality: Literal["may", "must", "must_not"] = "may"
    group: AtomGroup | None = None


class AtomUnsupported(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=500)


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
    action: AtomAction | None = None
    relation: (
        Literal["necessary", "enables", "prohibits", "alternative", "exception", "obligation"] | None
    ) = None
    unsupported: AtomUnsupported | None = None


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
