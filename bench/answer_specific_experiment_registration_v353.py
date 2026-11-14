"""Registration-owned source exposure for V3.5.3 review development checks.

The closed V3.5.2 pilot accidentally copied a literal novelty flag into result
metadata.  This successor keeps source exposure evaluator-side and derives the
reported boolean from the frozen registration.  No review decision or score is
changed by this metadata.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import Field

from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-review-development-registration-v3.5.3"
SourceExposure = Literal["exposed_development", "locally_unused_source"]


class ReviewDevelopmentRegistration(Record):
    protocol: Literal["answer-specific-review-development-registration-v3.5.3"] = PROTOCOL
    run_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    requested_model: str = Field(min_length=1)
    source_snapshot_identity: str = Field(min_length=1)
    source_exposure: SourceExposure
    attempt_budget_per_job: Literal[1] = 1
    maximum_review_calls: Literal[6] = 6


def validate_registration(value: dict[str, Any] | ReviewDevelopmentRegistration) -> dict[str, Any]:
    """Return one canonical frozen registration representation."""

    return ReviewDevelopmentRegistration.model_validate(value).model_dump(mode="json")


def source_exposure_metadata(
    value: dict[str, Any] | ReviewDevelopmentRegistration,
) -> dict[str, Any]:
    """Derive report metadata only from the frozen registration."""

    registration = validate_registration(value)
    exposure = registration["source_exposure"]
    return {
        "source_exposure": exposure,
        "locally_unused_issuer_policy_families": exposure == "locally_unused_source",
    }
