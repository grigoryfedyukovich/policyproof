from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import Ambiguity, Claim, Declaration, Rule, UnsupportedFragment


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
