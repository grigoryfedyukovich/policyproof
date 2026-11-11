"""V3.5 prediction selection, independent review lineage, and transition metrics."""

import copy

import pytest
from test_answer_specific_prediction import clear_audit, fixture, raw
from test_answer_specific_scope_repair_v34 import parents, repair_reply

from bench import answer_specific_revalidation_v33 as V
from bench import answer_specific_scope_repair_v35 as S


def rationale_defect(parent_answer: str):
    answer_bundle, answer, ids = fixture()
    answer = copy.deepcopy(answer)
    answer["answer"] = parent_answer
    answer["rationale"] = "The rule is treated as proving an extra unstated condition."
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["commitment_fidelity"]["rationale"] = {
        "status": "unsupported",
        "reason": "The rationale adds an unstated condition.",
        "evidence_ids": ids["policy_text"],
    }
    return answer_bundle, answer, ids, audit


@pytest.mark.parametrize("parent_answer", ["yes", "no"])
def test_concern_withdrawal_is_recorded_but_default_selection_retains_parent(parent_answer):
    answer_bundle, answer, _, audit = rationale_defect(parent_answer)
    withdrawal = raw(
        {
            "disposition": "abstain",
            "explanation": "Record the concern without asserting a replacement binary.",
        }
    )
    selected = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=withdrawal,
    )
    assert selected["initial_prediction"] == parent_answer
    assert selected["selected_prediction"] == parent_answer
    assert selected["selection_disposition"] == "recommendation_only_withdrawal"
    assert selected["withdrawal"] == {"recommended": True, "applied": False}
    assert not selected["actual_replacement"]
    assert not selected["semantic_truth_verified"]


def test_withdrawal_application_is_an_explicit_separate_policy_decision():
    answer_bundle, answer, _, audit = rationale_defect("yes")
    withdrawal = raw(
        {
            "disposition": "abstain",
            "explanation": "The explicit unsupported rationale warrants withdrawal under policy.",
        }
    )
    retained = S.select_prediction(answer_bundle, raw(answer), raw(audit), raw_repair=withdrawal)
    applied = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=withdrawal,
        apply_withdrawal=True,
    )
    assert retained["selected_prediction"] == "yes"
    assert applied["selected_prediction"] == "abstain"
    assert applied["selection_disposition"] == "actual_replacement"
    assert applied["withdrawal"] == {"recommended": True, "applied": True}


def test_unsupported_inference_is_not_marked_source_complete_by_retention():
    answer_bundle, answer, _, _, audit = parents()
    withdrawal = raw(
        {
            "disposition": "abstain",
            "explanation": "No bounded binary repair is proposed.",
        }
    )
    selected = S.select_prediction(answer_bundle, raw(answer), raw(audit), raw_repair=withdrawal)
    qualification = selected["source_qualification"]
    assert "g002" in qualification["reported_defective_commitments"]
    assert not qualification["initial_source_review_complete"]
    assert selected["selected_prediction"] == answer["answer"]


def test_binary_repair_does_not_replace_parent_before_independent_review():
    answer_bundle, answer, ids, _, audit = parents()
    proposal = raw(repair_reply(ids))
    selected = S.select_prediction(answer_bundle, raw(answer), raw(audit), raw_repair=proposal)
    assert selected["proposed_repair"]["kind"] == "binary_repair"
    assert selected["proposed_repair"]["proposed_answer"] == "yes"
    assert selected["selected_prediction"] == "no"
    assert selected["selection_disposition"] == "default_retention"
    assert selected["selection_reason"] == "binary_repair_pending_independent_review"


def test_binary_review_lineage_preserves_target_and_source_snapshot_and_can_replace():
    answer_bundle, answer, ids, _, audit = parents()
    proposal = raw(repair_reply(ids))
    repair_bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    candidate_review = S.prepare_candidate_review_bundle(repair_bundle, proposal)
    S.verify_candidate_review_bundle(candidate_review)
    request = candidate_review["review_bundle"]["request"]
    assert request["literal_target"] == repair_bundle["request"]["literal_target"]
    assert (
        request["source_snapshot_identity"] == repair_bundle["request"]["source_snapshot_identity"]
    )
    assert (
        candidate_review["repair_raw_sha256"]
        == S.validate_repair(repair_bundle, proposal)["raw_sha256"]
    )

    clean_review = raw(clear_audit(candidate_review["review_bundle"], ids))
    selected = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=proposal,
        candidate_review_bundle=candidate_review,
        raw_candidate_review=clean_review,
    )
    assert selected["selected_prediction"] == "yes"
    assert selected["selection_disposition"] == "actual_replacement"
    assert selected["selection_reason"] == "independently_reviewed_binary_repair"
    assert selected["source_qualification"]["candidate_source_review_complete"]
    assert not selected["semantic_truth_verified"]


def test_invalid_repair_is_operational_and_cannot_fabricate_a_new_answer():
    answer_bundle, answer, _, _, audit = parents()
    selected = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=b"not-json",
    )
    assert selected["selected_prediction"] == answer["answer"]
    assert selected["selection_disposition"] == "operational_failure"
    assert selected["proposed_repair"]["proposed_answer"] is None


def test_valid_independent_review_concerns_do_not_veto_empirical_binary_repair():
    answer_bundle, answer, ids, _, audit = parents()
    proposal = raw(repair_reply(ids))
    repair_bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    candidate_review = S.prepare_candidate_review_bundle(repair_bundle, proposal)
    review = clear_audit(candidate_review["review_bundle"], ids)
    review["target_coverage"]["scope"] = {
        "status": "unresolved",
        "ground_ids": [],
        "reason": "The cited source does not settle a remaining scope concern.",
        "evidence_ids": ids["policy_text"],
    }
    selected = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=proposal,
        candidate_review_bundle=candidate_review,
        raw_candidate_review=raw(review),
    )
    assert selected["selected_prediction"] == "yes"
    assert selected["actual_replacement"]
    assert selected["source_qualification"]["candidate_review_status"] == "valid"
    assert not selected["source_qualification"]["candidate_source_review_complete"]
    assert not selected["semantic_truth_verified"]
    assert selected["publication_authority"] == "none"


def test_invalid_independent_review_retains_parent_and_records_operational_failure():
    answer_bundle, answer, ids, _, audit = parents()
    proposal = raw(repair_reply(ids))
    repair_bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    candidate_review = S.prepare_candidate_review_bundle(repair_bundle, proposal)
    selected = S.select_prediction(
        answer_bundle,
        raw(answer),
        raw(audit),
        raw_repair=proposal,
        candidate_review_bundle=candidate_review,
        raw_candidate_review=b"not-json",
    )
    assert selected["selected_prediction"] == answer["answer"]
    assert selected["selection_disposition"] == "operational_failure"
    assert selected["selection_reason"] == "binary_repair_review_invalid"


def test_unauthorized_supported_only_narrowing_cannot_accept_repair_material():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["target_coverage"]["scope"] = {
        "status": "narrowed",
        "ground_ids": ["g000", "g001", "g002"],
        "reason": "The reviewer asks about uncommitted completion conditions.",
        "evidence_ids": ids["policy_text"],
    }
    selected = S.select_prediction(answer_bundle, raw(answer), raw(audit))
    assert selected["selected_prediction"] == "yes"
    assert selected["selection_reason"] == "narrowing_only_with_supported_commitments"
    assert not selected["repair_opportunity"]
    with pytest.raises(ValueError, match="unauthorized repair material"):
        S.select_prediction(
            answer_bundle,
            raw(answer),
            raw(audit),
            raw_repair=raw({"disposition": "abstain", "explanation": "Withdraw."}),
        )


def test_metrics_catch_correct_to_wrong_and_abstain_to_wrong_and_split_operations():
    initial = {
        "correct": {"prediction_status": "valid", "prediction": "yes"},
        "abstain": {"prediction_status": "valid", "prediction": "abstain"},
        "initial_op": {"prediction_status": "invalid", "prediction": None},
        "repair_op": {"prediction_status": "valid", "prediction": "yes"},
    }
    selected = {
        "correct": {
            "selected_prediction": "no",
            "selection_disposition": "actual_replacement",
            "withdrawal": {"recommended": False, "applied": False},
            "actual_replacement": True,
            "repair_opportunity": True,
        },
        "abstain": {
            "selected_prediction": "no",
            "selection_disposition": "actual_replacement",
            "withdrawal": {"recommended": False, "applied": False},
            "actual_replacement": True,
            "repair_opportunity": True,
        },
        "initial_op": {
            "selected_prediction": None,
            "selection_disposition": "operational_failure",
            "withdrawal": {"recommended": False, "applied": False},
            "actual_replacement": False,
            "repair_opportunity": False,
        },
        "repair_op": {
            "selected_prediction": "yes",
            "selection_disposition": "operational_failure",
            "withdrawal": {"recommended": True, "applied": False},
            "actual_replacement": False,
            "repair_opportunity": True,
        },
    }
    report = S.compare_selections(
        initial,
        selected,
        {"correct": "yes", "abstain": "yes", "initial_op": "yes", "repair_op": "yes"},
    )
    assert report["transitions"]["new_wrong_binary"] == ["correct", "abstain"]
    assert report["transitions"]["correct_to_wrong"] == ["correct"]
    assert report["transitions"]["abstain_to_wrong"] == ["abstain"]
    assert report["transitions"]["correct_losses"] == ["correct"]
    assert report["arms"]["initial"]["operational"] == 1
    assert report["arms"]["selected"]["operational"] == 1
    assert report["transitions"]["initial_operational_failures"] == ["initial_op"]
    assert report["transitions"]["repair_operational_failures"] == ["repair_op"]
    assert report["transitions"]["proposed_withdrawals"] == ["repair_op"]
