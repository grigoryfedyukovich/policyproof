from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import AliasDecl, EnumDecl, PolicyModule, SymbolDecl


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReviewTargetKind(StrEnum):
    POLICY_VERSION = "POLICY_VERSION"
    RULE = "RULE"
    SYMBOL = "SYMBOL"
    ENUM = "ENUM"
    ALIAS = "ALIAS"


class ReviewDecisionKind(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


class ReviewDecision(FrozenModel):
    decision_id: str
    version_id: str
    target_kind: ReviewTargetKind
    target_id: str
    decision: ReviewDecisionKind
    reviewer: str = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=10_000)
    created_at: str


class ReviewTargetState(FrozenModel):
    target_kind: ReviewTargetKind
    target_id: str
    latest_decision: ReviewDecisionKind | None = None
    reviewer: str | None = None
    rationale: str | None = None
    decided_at: str | None = None


class ReviewSummary(FrozenModel):
    version_id: str
    targets: tuple[ReviewTargetState, ...]
    approved_count: int = Field(ge=0)
    pending_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    changes_requested_count: int = Field(ge=0)
    publishable: bool


def module_review_targets(module: PolicyModule) -> tuple[tuple[ReviewTargetKind, str], ...]:
    targets: list[tuple[ReviewTargetKind, str]] = []
    for declaration in module.declarations:
        if isinstance(declaration, SymbolDecl):
            targets.append((ReviewTargetKind.SYMBOL, declaration.symbol_id))
        elif isinstance(declaration, EnumDecl):
            targets.append((ReviewTargetKind.ENUM, declaration.enum_id))
        elif isinstance(declaration, AliasDecl):
            targets.append((ReviewTargetKind.ALIAS, declaration.alias_id))
    targets.extend((ReviewTargetKind.RULE, rule.rule_id) for rule in module.rules)
    return tuple(targets)


def summarize_reviews(
    *,
    version_id: str,
    module: PolicyModule,
    decisions: Iterable[ReviewDecision],
) -> ReviewSummary:
    latest: dict[tuple[ReviewTargetKind, str], ReviewDecision] = {}
    for decision in decisions:
        if decision.version_id != version_id:
            continue
        key = (decision.target_kind, decision.target_id)
        previous = latest.get(key)
        if previous is None or (decision.created_at, decision.decision_id) > (
            previous.created_at,
            previous.decision_id,
        ):
            latest[key] = decision
    states: list[ReviewTargetState] = []
    counts = {
        ReviewDecisionKind.APPROVE: 0,
        ReviewDecisionKind.REJECT: 0,
        ReviewDecisionKind.REQUEST_CHANGES: 0,
    }
    pending = 0
    for kind, target_id in module_review_targets(module):
        latest_decision = latest.get((kind, target_id))
        if latest_decision is None:
            pending += 1
            states.append(ReviewTargetState(target_kind=kind, target_id=target_id))
            continue
        counts[latest_decision.decision] += 1
        states.append(
            ReviewTargetState(
                target_kind=kind,
                target_id=target_id,
                latest_decision=latest_decision.decision,
                reviewer=latest_decision.reviewer,
                rationale=latest_decision.rationale,
                decided_at=latest_decision.created_at,
            )
        )
    return ReviewSummary(
        version_id=version_id,
        targets=tuple(states),
        approved_count=counts[ReviewDecisionKind.APPROVE],
        pending_count=pending,
        rejected_count=counts[ReviewDecisionKind.REJECT],
        changes_requested_count=counts[ReviewDecisionKind.REQUEST_CHANGES],
        publishable=(
            pending == 0
            and counts[ReviewDecisionKind.REJECT] == 0
            and counts[ReviewDecisionKind.REQUEST_CHANGES] == 0
        ),
    )
