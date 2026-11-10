"""Failure-mix freeze and scoring controls for answer-specific V3."""

import copy

import pytest

from bench import answer_specific_development_v3 as D
from bench import answer_specific_reference_v3 as Q


def pack():
    categories = [
        "lost_correct",
        "initial_abstention",
        "retained_wrong",
        "caught_wrong",
        "uncertainty_control",
        "reference_flag",
    ]
    rows = []
    for index, category in enumerate(categories):
        case_id = f"case-{index}"
        original = "undetermined" if category == "uncertainty_control" else "yes"
        qualified = "no" if category == "reference_flag" else original
        rows.append(
            {
                "case_id": case_id,
                "public_sha256": f"{index + 1:064x}",
                "target_request_sha256": f"{index + 11:064x}",
                "target_raw_sha256": f"{index + 21:064x}",
                "target_sha256": f"{index + 31:064x}",
                "original_reference": original,
                "qualified_literal_reference": qualified,
                "polarity_relation": "reversed"
                if category == "reference_flag"
                else ("unresolved" if original == "undetermined" else "aligned"),
                "mapping_sha256": f"{index + 41:064x}",
            }
        )
    return Q.build_reference_pack(rows)


def cases():
    categories = [
        "lost_correct",
        "initial_abstention",
        "retained_wrong",
        "caught_wrong",
        "uncertainty_control",
        "reference_flag",
    ]
    return [
        {
            "case_id": f"case-{index}",
            "categories": [category],
            "selection_reason": "Frozen representative of the observed V2 failure mix.",
            "candidate_call_cap": 2 if category == "initial_abstention" else 1,
            "baseline_call_cap": 2 if category == "initial_abstention" else 1,
        }
        for index, category in enumerate(categories)
    ]


def test_manifest_freezes_every_required_failure_category_and_equal_budgets():
    refs = pack()
    manifest = D.freeze_manifest(cases(), refs)
    assert manifest["selection_frozen_before_dispatch"]
    assert manifest["references_frozen_before_dispatch"]
    assert manifest["equal_logical_budgets"]
    D.verify_manifest(manifest, refs)


def test_manifest_rejects_missing_category_unequal_budget_and_missing_reference():
    refs = pack()
    with pytest.raises(ValueError, match="misses required"):
        D.freeze_manifest(cases()[:-1], refs)
    unequal = cases()
    unequal[0] = {**unequal[0], "baseline_call_cap": 2}
    with pytest.raises(ValueError, match="equal"):
        D.freeze_manifest(unequal, refs)
    missing = cases()
    missing[0] = {**missing[0], "case_id": "foreign"}
    with pytest.raises(ValueError, match="missing from"):
        D.freeze_manifest(missing, refs)


def test_scoring_separates_gains_losses_wrong_retention_controls_and_operational_attrition():
    refs = pack()
    manifest = D.freeze_manifest(cases(), refs)
    rows = [
        # lost_correct: baseline correct, candidate abstains
        {
            "case_id": "case-0",
            "initial_answer": "yes",
            "candidate_answer": "abstain",
            "baseline_answer": "yes",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        },
        # initial_abstention: candidate recovers, baseline remains abstain
        {
            "case_id": "case-1",
            "initial_answer": "abstain",
            "candidate_answer": "yes",
            "baseline_answer": "abstain",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        },
        # retained_wrong: both wrong against yes
        {
            "case_id": "case-2",
            "initial_answer": "no",
            "candidate_answer": "no",
            "baseline_answer": "no",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        },
        # caught_wrong: baseline wrong, candidate abstains
        {
            "case_id": "case-3",
            "initial_answer": "no",
            "candidate_answer": "abstain",
            "baseline_answer": "no",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        },
        # uncertainty control: clean semantic abstention
        {
            "case_id": "case-4",
            "initial_answer": "yes",
            "candidate_answer": "abstain",
            "baseline_answer": "yes",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        },
        # reference flag: candidate operationally withholds; original ref yes
        {
            "case_id": "case-5",
            "initial_answer": "yes",
            "candidate_answer": "abstain",
            "baseline_answer": "yes",
            "candidate_status": "operational",
            "baseline_status": "semantic",
        },
    ]
    score = D.score_development(manifest, refs, rows)
    metrics = score["metrics"]
    assert metrics["correct_gained"] == 1
    assert metrics["correct_lost"] == 2
    assert metrics["wrong_retained"] == 1
    assert metrics["wrong_removed"] == 1
    assert metrics["clean_control_abstentions"] == 1
    assert metrics["candidate_operational_attrition"] == 1


def test_original_and_qualified_reference_views_are_reported_separately():
    refs = pack()
    manifest = D.freeze_manifest(cases(), refs)
    rows = [
        {
            "case_id": f"case-{index}",
            "initial_answer": "abstain",
            "candidate_answer": "abstain",
            "baseline_answer": "abstain",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        }
        for index in range(6)
    ]
    rows[-1] = {**rows[-1], "candidate_answer": "no", "baseline_answer": "yes"}
    original = D.score_development(manifest, refs, rows, reference_view="original")
    qualified = D.score_development(manifest, refs, rows, reference_view="qualified")
    assert original["rows"][-1]["candidate_outcome"] == "wrong"
    assert qualified["rows"][-1]["candidate_outcome"] == "correct"
    assert original["rows"][-1]["baseline_outcome"] == "correct"
    assert qualified["rows"][-1]["baseline_outcome"] == "wrong"


def test_manifest_seal_detects_post_freeze_selection_change():
    refs = pack()
    manifest = D.freeze_manifest(cases(), refs)
    forged = copy.deepcopy(manifest)
    forged["cases"][0]["selection_reason"] = "Changed after dispatch."
    with pytest.raises(ValueError, match="seal"):
        D.verify_manifest(forged, refs)


def test_unresolved_reference_is_unscored_rather_than_an_uncertainty_control():
    original = pack()
    ref_rows = copy.deepcopy(original["rows"])
    ref_rows[-1].update(qualified_literal_reference="unresolved", polarity_relation="unresolved")
    refs = Q.build_reference_pack(ref_rows)
    manifest = D.freeze_manifest(cases(), refs)
    rows = [
        {
            "case_id": f"case-{i}",
            "initial_answer": "yes",
            "candidate_answer": "yes",
            "baseline_answer": "abstain",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        }
        for i in range(6)
    ]
    score = D.score_development(manifest, refs, rows, reference_view="qualified")
    assert score["rows"][-1]["candidate_outcome"] == "unscored"
    assert score["metrics"]["unresolved_reference_cases"] == 1
    assert score["metrics"]["uncertainty_control_cases"] == 1
    assert score["metrics"]["control_false_categorical"] == 1
    rows[-1]["candidate_answer"] = "abstain"
    rescored = D.score_development(manifest, refs, rows, reference_view="qualified")
    assert rescored["metrics"]["clean_control_abstentions"] == 0
    with pytest.raises(ValueError, match="reference view"):
        D.score_development(manifest, refs, rows, reference_view="typo")


def test_operational_failures_cannot_be_counted_as_categorical_successes():
    for arm in ("candidate", "baseline"):
        value = {
            "case_id": "case-0",
            "initial_answer": "yes",
            "candidate_answer": "yes",
            "baseline_answer": "yes",
            "candidate_status": "semantic",
            "baseline_status": "semantic",
        }
        value[arm + "_status"] = "operational"
        with pytest.raises(ValueError, match="operational failure"):
            D.DevelopmentResult.model_validate(value)
