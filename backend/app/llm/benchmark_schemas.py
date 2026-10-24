"""Shared wire contracts for legacy scenario/question translation.

These are the existing benchmark envelopes, lifted without changing their
fields so live comparison and ordinary consumption use one schema definition.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Expr


class _BenchPremiseEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    translator_id: str
    policy_model_id: str
    policy_semantic_hash: str
    premise: Expr
    group_instantiations: list[dict[str, Any]] = Field(default_factory=list)
    ambiguities: list[dict[str, Any]] = Field(default_factory=list)
    unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)
    unwarranted_sink_symbols: list[str] = Field(default_factory=list)


class _BenchQuestionEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    translator_id: str
    policy_model_id: str
    policy_semantic_hash: str
    question_kind: str = "OTHER"
    matched: bool = True
    conclusion: Expr
    ambiguities: list[dict[str, Any]] = Field(default_factory=list)
    unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)
