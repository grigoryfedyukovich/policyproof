"""Document meaning and question binding are separate, immutable proposals."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.dsl.ast import Expr
from app.translation.clause_plan_models import (
    ClauseMeaning,
    DefinitionMeaning,
    PlanGoal,
    PrimitivePredicate,
    TemporalAnchor,
    UnsupportedMeaning,
)
from app.translation.decision import Citation, Record
from app.translation.obligation_models import SourceClauseKind, SourceSubject


class ProgramDecision(ClauseMeaning):
    kind: Literal["decision"]
    when: Expr


class ProgramCondition(ClauseMeaning):
    kind: Literal["condition"]
    assertion: Expr
    applies_when: Expr | None = None
    temporal_anchor: TemporalAnchor | None = None


class ProgramExhaustive(ClauseMeaning):
    kind: Literal["exhaustive"]


class ProgramContext(ClauseMeaning):
    kind: Literal["context"]


class ProgramUnsupported(UnsupportedMeaning):
    # A target scope is a completeness claim about the catalog's subject/edges,
    # not a license to choose convenient targets in a later question.
    scope: Literal["catalog_targets", "unknown"] = "unknown"


ProgramMeaning = (
    ProgramDecision
    | ProgramCondition
    | DefinitionMeaning
    | ProgramExhaustive
    | ProgramContext
    | ProgramUnsupported
)


class CatalogRevision(Record):
    clause_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: SourceClauseKind
    subject: SourceSubject | None
    governs: tuple[str, ...]
    evidence_unit_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=20)


class SourceProgram(Record):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog_revisions: tuple[CatalogRevision, ...] = ()
    predicates: tuple[PrimitivePredicate, ...] = ()
    clauses: tuple[ProgramMeaning, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=12)


class TargetLink(Record):
    source_target_id: str = Field(pattern=r"^t_[0-9a-f]{20}$")
    disposition: Literal["mapped", "excluded", "unresolved"]
    question_symbol_id: str | None = None
    exclusion_basis: Literal["actor", "action", "object", "decision_facet"] | None = None
    question_evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=12)


class QuestionBinding(Record):
    program_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal: PlanGoal
    links: tuple[TargetLink, ...] = ()
    interpretation: str = Field(min_length=12)
