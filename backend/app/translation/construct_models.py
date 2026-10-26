"""Versioned source inventory and observable fact declarations."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr
from app.translation.decision import Citation, Record
from app.translation.route_models import HeadingScope, RouteGap, RouteTheory


class SourceBinding(Record):
    kind: Literal["sufficient", "negative", "discretionary", "necessary", "exhaustive",
                  "prerequisite", "scope", "exception", "definition", "fact", "gap", "diagnostic"]
    owner_id: str = Field(pattern=r"^(route|requirement|coverage|definition|fact|gap|diagnostic):[a-z][a-z0-9_]*$")
    condition_id: str | None = None


class UnitDisposition(Record):
    unit_ids: tuple[str, ...] = Field(min_length=1)
    disposition: Literal["structured", "irrelevant", "unsupported"]
    bindings: tuple[SourceBinding, ...]
    reason: str = Field(min_length=1)


class FactCard(Record):
    symbol_id: str = Field(min_length=1)
    role: Literal["primitive", "derived"]
    observation_question: str | None
    evidence: tuple[Citation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def observable_role(self):
        if self.role == "primitive" and not (self.observation_question or "").strip():
            raise ValueError("primitive facts need an observation question")
        if self.role == "derived" and self.observation_question is not None:
            raise ValueError("derived facts are computed, not observed")
        return self


class FactDefinition(Record):
    definition_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    symbol_id: str = Field(min_length=1)
    relation: Literal["equivalent"]
    expression: Expr
    evidence: tuple[Citation, ...] = Field(min_length=1)
    heading_scope: tuple[HeadingScope, ...] = ()
    interpretation: str = Field(min_length=1)


class NamedGap(RouteGap):
    gap_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")


class ConstructTheory(RouteTheory):
    units: tuple[UnitDisposition, ...] = Field(min_length=1)
    facts: tuple[FactCard, ...]
    definitions: tuple[FactDefinition, ...]
    gaps: tuple[NamedGap, ...] = ()
