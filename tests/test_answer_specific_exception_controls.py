"""Provider-free mechanism checks for the exception-only risk hypothesis."""

from typing import get_args

import pytest

from bench import answer_specific_exception_controls as C
from bench.answer_specific_reference_v3 import AnswerMode


def test_predeclared_controls_cover_the_four_requested_mechanisms():
    controls = {control.control_id: control for control in C.authored_controls()}
    assert set(controls) == {
        "exception_with_explicit_blocker",
        "exception_with_all_sufficient_conditions",
        "exception_with_other_conditions_unknown",
        "genuine_negative_obligation_exemption",
    }
    assert C.exception_only_risk(controls["exception_with_explicit_blocker"])
    assert not C.exception_only_risk(controls["exception_with_all_sufficient_conditions"])
    assert C.exception_only_risk(controls["exception_with_other_conditions_unknown"])
    assert not C.exception_only_risk(controls["genuine_negative_obligation_exemption"])


def test_measurement_is_descriptive_and_matches_authored_expectations():
    assert C.measure_controls() == {
        "controls": 4,
        "expected_flag": 2,
        "expected_clear": 2,
        "measured_flag": 2,
        "measured_clear": 2,
        "matches": 4,
        "mismatches": 0,
    }


def test_negative_obligation_exemption_cannot_be_relabelled_as_affirmative_risk():
    with pytest.raises(ValueError, match="must predict no"):
        C.ExceptionRiskControl(
            control_id="bad_negative_exemption",
            target_mode="obligation",
            prediction="yes",
            exception_removes_one_bar=True,
            explicit_other_blocker=False,
            all_sufficient_conditions_established=False,
            other_material_conditions_unknown=False,
            direct_exemption_answers_negative_obligation=True,
            expected_risk="clear",
            rationale="Invalid synthetic control.",
        )


def test_sufficient_conditions_cannot_hide_a_blocker_or_unknown_condition():
    with pytest.raises(ValueError, match="sufficient conditions"):
        C.ExceptionRiskControl(
            control_id="contradictory_sufficiency",
            target_mode="eligibility",
            prediction="yes",
            exception_removes_one_bar=True,
            explicit_other_blocker=True,
            all_sufficient_conditions_established=True,
            other_material_conditions_unknown=False,
            direct_exemption_answers_negative_obligation=False,
            expected_risk="clear",
            rationale="Invalid synthetic control.",
        )


@pytest.mark.parametrize("mode", get_args(AnswerMode))
def test_control_modes_match_sealed_literal_targets(mode):
    base = C.authored_controls()[0].model_dump()
    control = C.ExceptionRiskControl.model_validate({**base, "target_mode": mode})
    assert C.exception_only_risk(control) == (
        mode in {"eligibility", "likely_outcome", "approved_outcome"}
    )


def test_legacy_proposal_mode_is_not_a_literal_target_mode():
    base = C.authored_controls()[0].model_dump()
    with pytest.raises(ValueError):
        C.ExceptionRiskControl.model_validate({**base, "target_mode": "available_route"})
