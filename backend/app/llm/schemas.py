from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import Ambiguity, Claim, Rule, SymbolDecl, UnsupportedFragment


class PolicyUnitProposal(BaseModel):
    """The only accepted shape for a future policy autoformalizer response."""
    model_config = ConfigDict(extra="forbid")
    declarations: list[SymbolDecl] = []
    rules: list[Rule] = []
    ambiguities: list[Ambiguity] = []
    unsupported_fragments: list[UnsupportedFragment] = []


class TranslationEnvelope(BaseModel):
    """The only accepted shape for a future claim translator response."""
    model_config = ConfigDict(extra="forbid")
    claims: list[Claim] = []
    ambiguities: list[Ambiguity] = []
    unsupported_fragments: list[UnsupportedFragment] = []
    translator_id: str
    policy_model_id: str
    policy_semantic_hash: str

    @model_validator(mode="after")
    def no_silent_empty_output(self) -> "TranslationEnvelope":
        if not self.claims and not self.ambiguities and not self.unsupported_fragments:
            raise ValueError("empty translation must explicitly report ambiguity or unsupported content")
        return self
