"""Typed source meanings; executable owners and inventories belong to the compiler."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.dsl.ast import Expr
from app.translation.decision import DecisionIssue, DecisionSymbol, Record, Situation
from app.translation.route_models import RouteGoal


class GoalIssue(DecisionIssue):
    owner: Literal["goal"] = "goal"
    kind: Literal["missing_fact", "unresolved_reference", "unsupported_semantics"]


class PlanGoal(RouteGoal):
    diagnostics: tuple[GoalIssue, ...] = ()


class ScenarioIssue(DecisionIssue):
    owner: Literal["scenario"] = "scenario"
    kind: Literal["missing_fact", "ambiguous_observation", "unsupported_semantics"]


class PlanSituation(Situation):
    issues: tuple[()] = ()
    diagnostics: tuple[ScenarioIssue, ...] = ()


class TemporalAnchor(Record):
    event: str = Field(min_length=3)
    reference: str = Field(min_length=3)


class FactualSymbol(DecisionSymbol):
    kind: Literal["fact"] = "fact"


class DefinedSymbol(FactualSymbol):
    sort: Literal["Bool"] = "Bool"


class PrimitivePredicate(Record):
    symbol: FactualSymbol
    unit_ids: tuple[str, ...] = Field(min_length=1)
    observation_question: str = Field(min_length=8)
    subject: str = Field(min_length=1)
    property: str = Field(min_length=3)
    temporal_anchor: TemporalAnchor | None = None


class ClauseMeaning(Record):
    clause_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    interpretation: str = Field(min_length=12)


class DecisionMeaning(ClauseMeaning):
    kind: Literal["decision"]
    target_symbol_id: str = Field(min_length=1)
    when: Expr


class ConditionMeaning(ClauseMeaning):
    kind: Literal["condition"]
    assertion: Expr
    applies_when: Expr | None = None
    target_symbol_id: str | None = None
    temporal_anchor: TemporalAnchor | None = None


class DefinitionMeaning(ClauseMeaning):
    kind: Literal["definition"]
    symbol: DefinedSymbol
    expression: Expr


class ExhaustiveMeaning(ClauseMeaning):
    kind: Literal["exhaustive"]
    target_symbol_id: str = Field(min_length=1)


class ExcludedMeaning(ClauseMeaning):
    kind: Literal["excluded"]
    basis: Literal[
        "actor", "action", "object", "decision_facet", "scope", "background", "structural"
    ]


class UnsupportedMeaning(ClauseMeaning):
    kind: Literal["unsupported"]
    cause: Literal[
        "unsupported_operator",
        "ambiguous_scope",
        "missing_definition",
        "unsupported_effect",
        "incomplete_catalog",
        "unresolved_target",
        "ambiguous_force",
    ]
    applies_when: Expr | None = None


Meaning = (
    DecisionMeaning
    | ConditionMeaning
    | DefinitionMeaning
    | ExhaustiveMeaning
    | ExcludedMeaning
    | UnsupportedMeaning
)


class SourceAbsence(Record):
    reviewed_clause_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=20)


class ClausePlan(Record):
    catalog_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal: PlanGoal
    predicates: tuple[PrimitivePredicate, ...] = ()
    clauses: tuple[Meaning, ...] = Field(min_length=1)
    source_absence: SourceAbsence | None = None
    alignment: str = Field(min_length=12)
