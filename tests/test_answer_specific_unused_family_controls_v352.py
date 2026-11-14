"""Previously unused synthetic policy-family transfer controls for V3.5.2."""

from bench import answer_specific_unused_family_controls_v352 as controls


def _report():
    return controls.run_controls()


def test_balanced_unused_family_transfer_controls_cover_six_distinct_families():
    report = _report()
    assert report["evidence_kind"] == "provider_free_native_contract_transfer_control"
    assert report["population_precision_evidence"] is False
    assert report["model_quality_evidence"] is False
    assert report["metrics"]["enrolled_cases"] == 6
    assert report["metrics"]["distinct_policy_families"] == 6


def test_correct_binary_controls_retain_and_both_wrong_polarities_are_rejected():
    metrics = _report()["metrics"]
    assert metrics["correct_binary_retained"] == 2
    assert metrics["intentional_wrong_yes_rejected"] == 1
    assert metrics["intentional_wrong_no_rejected"] == 1
    assert metrics["wrong_releases"] == 0


def test_genuine_uncertainty_and_generation_abstention_remain_abstentions():
    metrics = _report()["metrics"]
    assert metrics["genuine_uncertain_controls_abstained"] == 1
    assert metrics["generation_abstentions"] == 1
    assert metrics["operational_failures"] == 0


def test_target_time_scope_layer_and_source_references_are_frozen_before_generation():
    for row in _report()["cases"]:
        frozen = row["pre_generation_freeze"]
        assert frozen["claim_layer"] == "present_eligibility"
        assert frozen["temporal_basis"] == "unspecified_temporal_basis"
        assert frozen["target_time_text"] == "For the described case at the frozen evaluation time."
        assert (
            frozen["target_scope"]
            == "Only the exact eligibility question in this synthetic fixture."
        )
        assert len(frozen["source_reference_ids"]) >= 3
        assert len(frozen["freeze_sha256"]) == 64


def test_transfer_report_tracks_requested_failure_classes_explicitly():
    metrics = _report()["metrics"]
    assert metrics["reference_disputes"] == 0
    assert metrics["temporal_failures"] == 0
    assert metrics["review_losses"] == 0
    assert metrics["capture_failures"] == 0
