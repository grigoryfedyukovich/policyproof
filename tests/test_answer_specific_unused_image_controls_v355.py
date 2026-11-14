"""Frozen three-way unused-image controls and score accounting."""

import hashlib

import pytest

from bench import answer_specific_unused_image_controls_v355 as C


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def asset(n):
    return f"00000000-0000-0000-0000-{n:012x}"


def registration():
    return {
        "protocol": C.PROTOCOL,
        "run_id": "unused-image-control-unit",
        "source_snapshot_identity": "frozen-aic-control-snapshot",
        "inclusion_frozen_at": "2026-11-14T18:10:00Z",
        "requested_model": "test-model",
        "maximum_new_model_calls": 9,
        "attempts_per_stage": 1,
        "source_exposure": "locally_unused_images",
        "prior_asset_ids": (asset(99),),
        "cases": (
            {
                "case_id": "ui-affirmative",
                "object_id": 101,
                "asset_id": asset(1),
                "target_kind": "designation_only",
                "target_text": (
                    "Does the exact primary image have the registered affirmative designation?"
                ),
                "evidence_record_sha256": sha("evidence-yes"),
                "source_only_reference_sha256": sha("reference-yes"),
                "reference": "yes",
                "reference_reason": "Exact asset-level label matches the frozen positive mapping.",
                "negative_mapping_source": None,
            },
            {
                "case_id": "ui-negative",
                "object_id": 102,
                "asset_id": asset(2),
                "target_kind": "designation_only",
                "target_text": (
                    "Does the exact primary image have the registered affirmative designation?"
                ),
                "evidence_record_sha256": sha("evidence-no"),
                "source_only_reference_sha256": sha("reference-no"),
                "reference": "no",
                "reference_reason": (
                    "Exact asset label is explicitly incompatible with the target designation."
                ),
                "negative_mapping_source": "frozen-policy/explicit-negative-label-v1",
            },
            {
                "case_id": "ui-unresolved-rights",
                "object_id": 103,
                "asset_id": asset(3),
                "target_kind": "rights_conjunction",
                "target_text": "Are all rights needed for the described reuse cleared?",
                "evidence_record_sha256": sha("evidence-unknown"),
                "source_only_reference_sha256": sha("reference-unknown"),
                "reference": "abstain",
                "reference_reason": (
                    "Third-party clearance needed by the conjunction is not established."
                ),
                "negative_mapping_source": None,
            },
        ),
    }


def test_registration_freezes_balanced_unused_controls_before_dispatch():
    frozen = C.freeze_registration(registration())
    assert frozen["registration"]["source_exposure"] == "locally_unused_images"
    assert {row["reference"] for row in frozen["registration"]["cases"]} == {
        "yes",
        "no",
        "abstain",
    }


def test_prior_asset_overlap_and_missing_negative_mapping_are_rejected():
    value = registration()
    value["prior_asset_ids"] = (asset(1),)
    with pytest.raises(ValueError, match="already exposed"):
        C.freeze_registration(value)

    value = registration()
    value["cases"][1]["negative_mapping_source"] = None
    with pytest.raises(ValueError, match="policy mapping"):
        C.freeze_registration(value)


def test_score_reports_full_denominator_gains_failures_and_review_gate():
    frozen = C.freeze_registration(registration())
    report = C.score_campaign(
        frozen,
        [
            {
                "case_id": "ui-affirmative",
                "before_answer": "abstain",
                "proposed_answer": "yes",
                "released_answer": "yes",
                "independent_review": "retain",
                "model_calls": 2,
                "operational_failure": False,
            },
            {
                "case_id": "ui-negative",
                "before_answer": "abstain",
                "proposed_answer": "no",
                "released_answer": "no",
                "independent_review": "retain",
                "model_calls": 2,
                "operational_failure": False,
            },
            {
                "case_id": "ui-unresolved-rights",
                "before_answer": "abstain",
                "proposed_answer": "abstain",
                "released_answer": "abstain",
                "independent_review": "not_applicable",
                "model_calls": 1,
                "operational_failure": False,
            },
        ],
    )
    assert report["denominator"] == 3
    assert report["a_to_correct_binary_gains"] == 2
    assert report["correct_binaries_lost"] == 0
    assert report["scores"] == {
        "tp": 1,
        "tn": 1,
        "fp": 0,
        "fn": 0,
        "correct_abstain": 1,
        "missed_definite": 0,
        "unsafe_unresolved_binary": 0,
        "operational_failure": 0,
    }
    assert report["calls_per_resolved_abstention"] == 2.5


def test_binary_release_without_retained_independent_review_is_rejected():
    frozen = C.freeze_registration(registration())
    outcomes = [
        {
            "case_id": case["case_id"],
            "before_answer": "abstain",
            "proposed_answer": "abstain",
            "released_answer": "abstain",
            "independent_review": "not_applicable",
            "model_calls": 0,
            "operational_failure": False,
        }
        for case in registration()["cases"]
    ]
    outcomes[0].update(proposed_answer="yes", released_answer="yes", independent_review="reject")
    with pytest.raises(ValueError, match="binary release requires"):
        C.score_campaign(frozen, outcomes)


@pytest.mark.parametrize(
    "proposed,released,review",
    [
        ("yes", "no", "retain"),
        ("no", "yes", "retain"),
        ("abstain", "yes", "retain"),
        ("yes", "yes", "reject"),
    ],
)
def test_review_cannot_flip_or_invent_a_binary(proposed, released, review):
    with pytest.raises(ValueError):
        C.CaseOutcome(
            case_id="ui-case",
            before_answer="abstain",
            proposed_answer=proposed,
            released_answer=released,
            independent_review=review,
            model_calls=2,
        )


def test_operational_failure_cannot_release_a_binary():
    with pytest.raises(ValueError, match="operational failure"):
        C.CaseOutcome(
            case_id="ui-case",
            before_answer="abstain",
            proposed_answer="yes",
            released_answer="yes",
            independent_review="retain",
            model_calls=2,
            operational_failure=True,
        )


def test_failed_unresolved_case_is_counted_only_as_an_operational_failure():
    frozen = C.freeze_registration(registration())
    outcomes = [
        dict(
            case_id=case["case_id"],
            before_answer="abstain",
            proposed_answer="abstain",
            released_answer="abstain",
            independent_review="not_applicable",
            model_calls=1,
            operational_failure=case["reference"] == "abstain",
        )
        for case in registration()["cases"]
    ]
    report = C.score_campaign(frozen, outcomes)
    assert report["scores"]["operational_failure"] == 1
    assert report["scores"]["correct_abstain"] == 0
    assert report["scores"]["missed_definite"] == 2
    assert sum(report["scores"].values()) == report["denominator"] == 3
    assert not report["rows"][2]["correct"]
