"""Pure extraction of the established policy-first routing precedence.

Emission outcomes are explicit inputs because failed writers must not suppress
fallbacks. This module neither reads files nor decides natural-language truth.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Owner(StrEnum):
    CAR = "car"
    SCENARIO = "scenario"
    QUESTION = "question"


class PolicyRoute(StrEnum):
    NONE = "none"
    IDENTITY = "identity_constraints"
    FRAGMENTATION = "fragmentation"
    SAT = "sat_policy_defect"


class Fallback(StrEnum):
    NONE = "none"
    EMIT = "emit"
    DEFER = "defer"


class StopReason(StrEnum):
    VERIFIED = "verified"
    UNKNOWN_INFORMATION = "unknown_information"
    UNSUPPORTED = "unsupported_fragment"
    NO_TARGET = "no_target"
    INCONSISTENT = "inconsistent_premises"
    SOURCE_REVIEW = "source_review_required"


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RoutingEvidence(Frozen):
    question_shape_invalid: bool = False
    identity_targets: bool = False
    fragmentation_targets: bool = False
    sat_policy_targets: bool = False
    core_check_enabled: bool = True
    unsupported_policy_targets: bool = False
    phase2_owners: tuple[Owner, ...] = ()
    terminal_reason: StopReason = StopReason.UNKNOWN_INFORMATION


class EmissionState(Frozen):
    car_written: bool = False
    core_written: bool = False


class RefinementPlan(Frozen):
    primary_policy: PolicyRoute
    allow_core_check: bool
    policy_fallback: Fallback
    phase2_owners: tuple[Owner, ...]
    terminal_reason: StopReason | None


def plan_refinement(
    evidence: RoutingEvidence, emitted: EmissionState | None = None
) -> RefinementPlan:
    emitted = emitted or EmissionState()
    bad_question = evidence.question_shape_invalid
    primary = PolicyRoute.NONE
    if not bad_question:
        if evidence.identity_targets:
            primary = PolicyRoute.IDENTITY
        elif evidence.fragmentation_targets:
            primary = PolicyRoute.FRAGMENTATION
        elif evidence.sat_policy_targets:
            primary = PolicyRoute.SAT
    fallback = Fallback.NONE
    if evidence.unsupported_policy_targets and not bad_question:
        fallback = Fallback.DEFER if emitted.car_written or emitted.core_written else Fallback.EMIT
    owners = ()
    if not emitted.car_written and not emitted.core_written:
        owners = tuple(
            owner
            for owner in evidence.phase2_owners
            if owner != Owner.CAR and (not bad_question or owner == Owner.QUESTION)
        )
    has_work = (
        emitted.car_written or emitted.core_written or fallback != Fallback.NONE or bool(owners)
    )
    return RefinementPlan(
        primary_policy=primary,
        allow_core_check=not bad_question and evidence.core_check_enabled,
        policy_fallback=fallback,
        phase2_owners=owners,
        terminal_reason=None if has_work else evidence.terminal_reason,
    )
