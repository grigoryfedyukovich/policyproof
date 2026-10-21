"""Independent truth-table reference for the extracted routing precedence."""

from itertools import product

import pytest
from app.refinement.planner import (
    EmissionState,
    Fallback,
    Owner,
    PolicyRoute,
    RoutingEvidence,
    StopReason,
    plan_refinement,
)
from pydantic import ValidationError


def test_all_routing_combinations_match_previous_precedence():
    for (
        bad,
        identity,
        fragmentation,
        sat,
        core_enabled,
        unsupported,
        car,
        core,
        scenario,
        question,
    ) in product((False, True), repeat=10):
        owners = tuple(
            o for o, enabled in ((Owner.SCENARIO, scenario), (Owner.QUESTION, question)) if enabled
        )
        result = plan_refinement(
            RoutingEvidence(
                question_shape_invalid=bad,
                identity_targets=identity,
                fragmentation_targets=fragmentation,
                sat_policy_targets=sat,
                core_check_enabled=core_enabled,
                unsupported_policy_targets=unsupported,
                phase2_owners=owners,
            ),
            EmissionState(car_written=car, core_written=core),
        )
        expected = (
            PolicyRoute.NONE
            if bad
            else PolicyRoute.IDENTITY
            if identity
            else PolicyRoute.FRAGMENTATION
            if fragmentation
            else PolicyRoute.SAT
            if sat
            else PolicyRoute.NONE
        )
        assert result.primary_policy == expected
        assert result.allow_core_check == (not bad and core_enabled)
        assert result.policy_fallback == (
            Fallback.NONE
            if bad or not unsupported
            else Fallback.DEFER
            if car or core
            else Fallback.EMIT
        )
        assert result.phase2_owners == (
            () if car or core else tuple(o for o in owners if not bad or o == Owner.QUESTION)
        )


def test_failed_primary_writer_leaves_phase2_fallback_available():
    evidence = RoutingEvidence(sat_policy_targets=True, phase2_owners=(Owner.QUESTION,))
    assert plan_refinement(evidence, EmissionState()).phase2_owners == (Owner.QUESTION,)
    assert not plan_refinement(evidence, EmissionState(car_written=True)).phase2_owners


@pytest.mark.parametrize("field", ["gold", "item_id", "desired_answer", "score"])
def test_planner_rejects_evaluation_inputs(field):
    with pytest.raises(ValidationError):
        RoutingEvidence.model_validate({field: "yes"})


@pytest.mark.parametrize("reason", list(StopReason))
def test_explicit_terminal_reason_is_preserved(reason):
    assert plan_refinement(RoutingEvidence(terminal_reason=reason)).terminal_reason == reason
