"""Source-wide clauses followed by question-bound assembly, without inventory duplication."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.translation.construct_models import FactCard, FactDefinition, NamedGap
from app.translation.decision import Record
from app.translation.route_models import DecisionLevel, RouteGoal, RouteTheory


class SourceSubject(Record):
    actor: str = Field(min_length=1)
    action: str = Field(min_length=1)
    object: str = Field(min_length=1)
    level: DecisionLevel


class SourceClause(Record):
    clause_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: Literal[
        "grant",
        "negative",
        "discretion",
        "necessary",
        "condition",
        "scope",
        "exception",
        "temporal",
        "definition",
        "fact",
        "procedure",
        "exhaustive",
        "context",
        "structural",
        "unsupported",
    ]
    unit_ids: tuple[str, ...] = Field(min_length=1)
    statement: str = Field(min_length=8)
    subject: SourceSubject | None = None
    # Edges point from a qualifier to the clauses it governs, not to a question.
    governs: tuple[str, ...] = ()


class SourceCatalog(Record):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    clauses: tuple[SourceClause, ...] = Field(min_length=1, max_length=4096)


class ConstructReference(Record):
    owner_id: str = Field(
        pattern=r"^(route|requirement|coverage|definition|fact|gap|diagnostic):[a-z][a-z0-9_]*$"
    )
    condition_id: str | None = None


class ClauseUse(Record):
    clause_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    relevance: Literal["applies", "excluded"]
    bindings: tuple[ConstructReference, ...] = ()
    exclusion_basis: (
        Literal["actor", "action", "object", "decision_facet", "scope", "background", "structural"]
        | None
    ) = None
    rationale: str = Field(min_length=12)


class AssemblyPolicy(RouteTheory):
    """Constructs and primitive cards; exact unit inventories are derived in code."""

    facts: tuple[FactCard, ...] = ()
    definitions: tuple[FactDefinition, ...] = ()
    gaps: tuple[NamedGap, ...] = ()


class SourceAssembly(Record):
    catalog_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal: RouteGoal
    policy: AssemblyPolicy
    uses: tuple[ClauseUse, ...]
    alignment: str = Field(min_length=12)
