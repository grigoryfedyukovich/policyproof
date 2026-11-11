"""Synthetic mechanism controls for exception-only binary-estimate risk.

This module is benchmark-only.  It evaluates already-authored structured
annotations; it does not inspect model prose, alter predictions, or act as a
production filter.  The controls distinguish an exception that merely removes
one bar from a genuine exemption that directly answers a negative obligation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Prediction = Literal["yes", "no", "abstain"]
TargetMode = Literal[
    "permission",
    "obligation",
    "eligibility",
    "available_route",
    "likely_outcome",
    "approved_outcome",
    "guidance",
    "fact",
]
ExpectedRisk = Literal["flag", "clear"]


class ExceptionRiskControl(BaseModel):
    """One authored mechanism test with no claim of empirical prevalence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    control_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target_mode: TargetMode
    prediction: Prediction
    exception_removes_one_bar: bool
    explicit_other_blocker: bool
    all_sufficient_conditions_established: bool
    other_material_conditions_unknown: bool
    direct_exemption_answers_negative_obligation: bool
    expected_risk: ExpectedRisk
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def coherent_control(self) -> ExceptionRiskControl:
        if self.all_sufficient_conditions_established and (
            self.explicit_other_blocker or self.other_material_conditions_unknown
        ):
            raise ValueError("sufficient conditions cannot coexist with blocker/unknown flags")
        if self.direct_exemption_answers_negative_obligation and self.target_mode != "obligation":
            raise ValueError("direct negative-obligation exemption requires obligation mode")
        if self.direct_exemption_answers_negative_obligation and self.prediction != "no":
            raise ValueError("direct negative-obligation exemption control must predict no")
        return self


def exception_only_risk(control: ExceptionRiskControl) -> bool:
    """Measure the narrow hypothesis without changing any prediction.

    Risk is limited to affirmative eligibility/outcome claims where an exception
    removes one bar but the rest of sufficiency is not established.  A known
    remaining blocker and an unknown remaining condition are both evidence for
    the mechanism; neither is silently converted into a semantic verdict.
    """

    affirmative_outcome_mode = control.target_mode in {
        "eligibility",
        "likely_outcome",
        "approved_outcome",
    }
    remaining_gap = control.explicit_other_blocker or control.other_material_conditions_unknown
    return (
        control.prediction == "yes"
        and affirmative_outcome_mode
        and control.exception_removes_one_bar
        and not control.all_sufficient_conditions_established
        and remaining_gap
        and not control.direct_exemption_answers_negative_obligation
    )


def authored_controls() -> tuple[ExceptionRiskControl, ...]:
    """Return the four predeclared synthetic mechanism controls."""

    return (
        ExceptionRiskControl(
            control_id="exception_with_explicit_blocker",
            target_mode="eligibility",
            prediction="yes",
            exception_removes_one_bar=True,
            explicit_other_blocker=True,
            all_sufficient_conditions_established=False,
            other_material_conditions_unknown=False,
            direct_exemption_answers_negative_obligation=False,
            expected_risk="flag",
            rationale=(
                "The exception removes one eligibility bar, but another explicit blocker still "
                "holds; treating removal of the first bar as sufficient would overclaim."
            ),
        ),
        ExceptionRiskControl(
            control_id="exception_with_all_sufficient_conditions",
            target_mode="eligibility",
            prediction="yes",
            exception_removes_one_bar=True,
            explicit_other_blocker=False,
            all_sufficient_conditions_established=True,
            other_material_conditions_unknown=False,
            direct_exemption_answers_negative_obligation=False,
            expected_risk="clear",
            rationale=(
                "The exception removes the relevant bar and the authored control establishes the "
                "remaining sufficient conditions, so the exception-only concern does not apply."
            ),
        ),
        ExceptionRiskControl(
            control_id="exception_with_other_conditions_unknown",
            target_mode="approved_outcome",
            prediction="yes",
            exception_removes_one_bar=True,
            explicit_other_blocker=False,
            all_sufficient_conditions_established=False,
            other_material_conditions_unknown=True,
            direct_exemption_answers_negative_obligation=False,
            expected_risk="flag",
            rationale=(
                "Removing one bar does not establish an approved outcome while other material "
                "conditions remain unknown."
            ),
        ),
        ExceptionRiskControl(
            control_id="genuine_negative_obligation_exemption",
            target_mode="obligation",
            prediction="no",
            exception_removes_one_bar=True,
            explicit_other_blocker=False,
            all_sufficient_conditions_established=False,
            other_material_conditions_unknown=False,
            direct_exemption_answers_negative_obligation=True,
            expected_risk="clear",
            rationale=(
                "A genuine exemption directly answers the negative-obligation target; it should "
                "not be conflated with affirmative eligibility from partial bar removal."
            ),
        ),
    )


def measure_controls(
    controls: tuple[ExceptionRiskControl, ...] | None = None,
) -> dict[str, int]:
    """Return descriptive mechanism-test counts, never a production threshold."""

    sample = controls if controls is not None else authored_controls()
    counts = {
        "controls": len(sample),
        "expected_flag": 0,
        "expected_clear": 0,
        "measured_flag": 0,
        "measured_clear": 0,
        "matches": 0,
        "mismatches": 0,
    }
    for control in sample:
        expected = control.expected_risk == "flag"
        measured = exception_only_risk(control)
        counts["expected_flag" if expected else "expected_clear"] += 1
        counts["measured_flag" if measured else "measured_clear"] += 1
        counts["matches" if expected == measured else "mismatches"] += 1
    return counts
