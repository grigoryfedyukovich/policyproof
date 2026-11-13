"""V3.5.3 source-exposure metadata is registration-owned."""

import pytest

from bench import answer_specific_experiment_registration_v353 as R


def registration(exposure):
    return {
        "protocol": R.PROTOCOL,
        "run_id": "v353-six-review-development",
        "requested_model": "gpt-6-sol",
        "source_snapshot_identity": "frozen-public-inputs-v352-pilot",
        "source_exposure": exposure,
        "attempt_budget_per_job": 1,
        "maximum_review_calls": 6,
    }


def test_exposed_development_metadata_is_derived_false_from_registration():
    assert R.source_exposure_metadata(registration("exposed_development")) == {
        "source_exposure": "exposed_development",
        "locally_unused_issuer_policy_families": False,
    }


def test_locally_unused_source_metadata_is_derived_true_from_registration():
    assert R.source_exposure_metadata(registration("locally_unused_source")) == {
        "source_exposure": "locally_unused_source",
        "locally_unused_issuer_policy_families": True,
    }


def test_unregistered_exposure_cannot_be_smuggled_into_metadata():
    bad = registration("exposed_development")
    bad["locally_unused_issuer_policy_families"] = True
    with pytest.raises(ValueError):
        R.source_exposure_metadata(bad)
