"""Source-backed decision contracts; proposals, never certified English semantics."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.dsl.ast import Expr
from app.translation.decision import (
    Citation,
    DecisionIssue,
    DecisionSymbol,
    Goal,
    Record,
    SourceGap,
)

DecisionLevel = Literal[
    "application", "permission", "possible_route", "eligibility", "approval", "award", "obligation", "fact"
]


class TargetIdentity(Record):
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    actor: str = Field(min_length=1)
    action: str = Field(min_length=1)
    object: str = Field(min_length=1)
    level: DecisionLevel


class QuestionTarget(TargetIdentity):
    evidence: tuple[Citation, ...] = Field(min_length=1)


class DecisionContract(Record):
    answer_mode: Literal["determinate", "conditional"]
    targets: tuple[QuestionTarget, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class RouteGoal(Goal):
    contract: DecisionContract
    issues: tuple[()] = ()


class Guard(Record):
    condition_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    assertion: Expr
    evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class HeadingScope(Record):
    heading: Citation
    treatment: Literal["governing", "descriptive"]
    condition_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)


class DecisionRoute(Record):
    route_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target: TargetIdentity
    polarity: Literal["positive", "negative"]
    force: Literal["sufficient", "discretionary"]
    prerequisites: tuple[Guard, ...] = ()
    scope: tuple[Guard, ...] = ()
    exceptions: tuple[Guard, ...] = ()
    evidence: tuple[Citation, ...] = Field(min_length=1)
    heading_scope: tuple[HeadingScope, ...] = ()
    interpretation: str = Field(min_length=1)


class Requirement(Record):
    requirement_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target: TargetIdentity
    polarity: Literal["positive", "negative"] = "positive"
    condition: Guard
    applies_when: tuple[Guard, ...] = ()
    heading_scope: tuple[HeadingScope, ...] = ()
    interpretation: str = Field(min_length=1)


class ExhaustiveRoutes(Record):
    coverage_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target: TargetIdentity
    polarity: Literal["positive", "negative"] = "positive"
    route_ids: tuple[str, ...] = Field(min_length=1)
    evidence: tuple[Citation, ...] = Field(min_length=1)
    heading_scope: tuple[HeadingScope, ...] = ()
    interpretation: str = Field(min_length=1)


class RouteGap(SourceGap):
    affects_query: Literal[True] = True


class RouteTheory(Record):
    symbols: tuple[DecisionSymbol, ...] = ()
    targets: tuple[TargetIdentity, ...] = ()
    routes: tuple[DecisionRoute, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    exhaustive: tuple[ExhaustiveRoutes, ...] = ()
    gaps: tuple[RouteGap, ...] = ()
    diagnostics: tuple[DecisionIssue, ...] = ()
