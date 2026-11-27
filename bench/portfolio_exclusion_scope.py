"""Shadow checks for what a reviewed policy blocker actually excludes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from bench.portfolio_contract_formation import (
    ContractProposal,
    CriteriaProposal,
    ExclusionProposal,
    Fact,
    Target,
    _exact,
    binding_errors,
)
from bench.portfolio_numeric_exclusion import (
    ReviewedNumericExclusion,
    ReviewedThreshold,
    ThresholdCheck,
    check_numeric_exclusion,
)

TargetKind = Literal[
    "criteria",
    "route_availability",
    "possible_qualification",
    "individual_eligibility",
    "overall_outcome",
]


@dataclass(frozen=True)
class ReviewedTarget:
    question: str
    scenario: str
    target: Target
    kind: TargetKind
    policy_sha256: str


@dataclass(frozen=True)
class Applicability:
    """The reviewed policy branch and, when needed, its selecting case fact."""

    policy_quote: str
    fact: Fact | None
    reason: str


@dataclass(frozen=True)
class Measurement:
    entity: str
    quantity: str
    unit: str
    time_basis: str


@dataclass(frozen=True)
class ScopedThreshold:
    threshold: ReviewedThreshold
    rule_measurement: Measurement
    case_measurement: Measurement
    applies: Applicability | None
    necessity: str | None
    fact_field: Literal["question", "scenario"]
    route: str | None = None  # None denotes a requirement of the entire target.


@dataclass(frozen=True)
class ExclusionScope:
    reviewed: ReviewedTarget
    thresholds: tuple[ScopedThreshold, ...]
    routes: tuple[str, ...] = ()
    # A reviewer has established that these routes exhaust this target.
    exhaustive_policy_quote: str | None = None


@dataclass(frozen=True)
class BlockerCheck:
    condition: ScopedThreshold | None
    status: Literal["supported_blocker", "refuted_blocker", "semantic_review_needed"]
    reason: str
    comparison: ThresholdCheck | None = None


@dataclass(frozen=True)
class ExclusionScopeCheck:
    status: Literal[
        "supported_blocker",
        "refuted_blocker",
        "semantic_review_needed",
        "out_of_scope",
    ]
    reason: str
    overall_exclusion: bool = False
    blocked_routes: tuple[str, ...] = ()
    open_routes: tuple[str, ...] = ()
    blockers: tuple[BlockerCheck, ...] = ()


def _case_error(reviewed: ReviewedTarget, target: Target, packet: Mapping[str, str]) -> str | None:
    if target != reviewed.target:
        return "reviewed_target_mismatch"
    if sha256(packet["policy"].encode()).hexdigest() != reviewed.policy_sha256:
        return "reviewed_policy_mismatch"
    if (packet["question"], packet["scenario"]) != (reviewed.question, reviewed.scenario):
        return "reviewed_case_mismatch"
    return None


def _applicable(review: Applicability | None, packet: Mapping[str, str]) -> bool:
    return (
        review is not None
        and bool(review.reason.strip())
        and _exact(packet["policy"], review.policy_quote)
        and (review.fact is None or _exact(packet[review.fact.field], review.fact.quote))
    )


def _check_blocker(
    condition: ScopedThreshold,
    proposal: ExclusionProposal,
    packet: Mapping[str, str],
    reviewed: ReviewedTarget,
) -> BlockerCheck:
    if not _applicable(condition.applies, packet):
        return BlockerCheck(condition, "semantic_review_needed", "branch_not_established")
    if condition.rule_measurement != condition.case_measurement or (
        condition.threshold.unit and condition.threshold.unit != condition.rule_measurement.unit
    ):
        return BlockerCheck(condition, "semantic_review_needed", "wrong_measurement")
    if not condition.necessity or not condition.necessity.strip():
        return BlockerCheck(
            condition, "semantic_review_needed", "necessity_or_exception_unresolved"
        )
    numeric = check_numeric_exclusion(
        proposal,
        packet,
        ReviewedNumericExclusion(
            reviewed.question,
            reviewed.scenario,
            reviewed.target,
            reviewed.policy_sha256,
            condition.fact_field,
            (condition.threshold,),
        ),
    )
    if not numeric.errors:
        return BlockerCheck(
            condition,
            "supported_blocker",
            "mandatory_condition_failed",
            numeric.comparisons[0],
        )
    if numeric.errors == ("numeric_requirements_met",):
        return BlockerCheck(
            condition, "refuted_blocker", "condition_satisfied", numeric.comparisons[0]
        )
    return BlockerCheck(condition, "semantic_review_needed", numeric.errors[0])


def check_exclusion_scope(
    proposals: Sequence[ContractProposal | CriteriaProposal | ExclusionProposal],
    packet: Mapping[str, str],
    scope: ExclusionScope | None,
) -> ExclusionScopeCheck:
    """Check reviewed numeric blockers and compose only their declared consequences."""
    if scope is None:
        return ExclusionScopeCheck("out_of_scope", "no_reviewed_scope")
    if scope.reviewed.kind == "criteria":
        return ExclusionScopeCheck("out_of_scope", "criteria_target")
    if len(set(scope.routes)) != len(scope.routes):
        raise ValueError("reviewed route names must be distinct")
    if any(
        condition.route is not None and condition.route not in scope.routes
        for condition in scope.thresholds
    ):
        raise ValueError("a threshold refers to an unreviewed route")
    if scope.exhaustive_policy_quote is not None and not scope.routes:
        raise ValueError("an exhaustive inventory needs at least one reviewed route")
    blockers = []
    for proposal in proposals:
        if not isinstance(proposal, ExclusionProposal):
            if isinstance(proposal, ContractProposal) and proposal.disposition == "excluded":
                blockers.append(
                    BlockerCheck(None, "semantic_review_needed", "missing_bound_exclusion")
                )
            continue
        error = _case_error(scope.reviewed, proposal.target, packet)
        if error or binding_errors(proposal, packet, require_exclusion_fact=True):
            blockers.append(
                BlockerCheck(None, "semantic_review_needed", error or "invalid_exclusion_binding")
            )
            continue
        blockers.extend(
            _check_blocker(condition, proposal, packet, scope.reviewed)
            for condition in scope.thresholds
            if condition.threshold.rule in proposal.blocker.policy_quote
        )

    checks = tuple(blockers)
    if not checks:
        return ExclusionScopeCheck("out_of_scope", "no_reviewed_blocker", open_routes=scope.routes)
    supported = {
        check.condition.route
        for check in checks
        if check.status == "supported_blocker" and check.condition is not None
    }
    blocked = tuple(route for route in scope.routes if route in supported)
    open_routes = tuple(route for route in scope.routes if route not in blocked)
    if None in supported:
        return ExclusionScopeCheck(
            "supported_blocker", "necessary_for_target", True, blocked, (), checks
        )
    if supported:
        exhaustive = scope.exhaustive_policy_quote is not None and _exact(
            packet["policy"], scope.exhaustive_policy_quote
        )
        if not open_routes and exhaustive:
            return ExclusionScopeCheck(
                "supported_blocker", "all_reviewed_routes_blocked", True, blocked, (), checks
            )
        reason = "alternative_routes_open" if open_routes else "route_inventory_not_exhaustive"
        return ExclusionScopeCheck("supported_blocker", reason, False, blocked, open_routes, checks)
    if issue := next((check for check in checks if check.status == "semantic_review_needed"), None):
        return ExclusionScopeCheck(
            "semantic_review_needed", issue.reason, open_routes=open_routes, blockers=checks
        )
    return ExclusionScopeCheck(
        "refuted_blocker", "checked_conditions_satisfied", open_routes=open_routes, blockers=checks
    )


@dataclass(frozen=True)
class CriteriaScopeCheck:
    status: Literal["criteria_scope_established", "semantic_review_needed", "out_of_scope"]
    reason: str


def check_criteria_scope(
    proposal: CriteriaProposal,
    packet: Mapping[str, str],
    reviewed: ReviewedTarget,
    applies: Applicability,
    required_spans: tuple[str, ...],
) -> CriteriaScopeCheck:
    """Check the selecting premise for a criteria answer."""
    if reviewed.kind != "criteria":
        return CriteriaScopeCheck("out_of_scope", "individual_compliance_target")
    if not _applicable(applies, packet):
        return CriteriaScopeCheck("semantic_review_needed", "branch_not_established")
    if error := _case_error(reviewed, proposal.target, packet):
        return CriteriaScopeCheck("semantic_review_needed", error)
    if binding_errors(proposal, packet):
        return CriteriaScopeCheck("semantic_review_needed", "invalid_criteria_binding")
    if applies.fact is not None and not any(
        fact.fact == applies.fact and applies.policy_quote in fact.policy_quote
        for fact in proposal.scope_facts
    ):
        return CriteriaScopeCheck("semantic_review_needed", "branch_not_established")
    # Larger exact quotes can cross into a different branch. Check the quote set
    # approved for this branch, including each required criterion.
    if not required_spans or {item.policy_quote for item in proposal.criteria} != set(
        required_spans
    ):
        return CriteriaScopeCheck("semantic_review_needed", "criteria_rule_unbound")
    return CriteriaScopeCheck("criteria_scope_established", "reviewed_branch_applies")
