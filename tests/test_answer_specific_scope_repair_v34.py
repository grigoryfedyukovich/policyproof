"""Selective V3.4 scope/source repair controls; no model calls or labels in requests."""

import copy
import json

import pytest
from test_answer_specific_prediction import clear_audit, fixture, raw

from bench import answer_specific_revalidation_v33 as V
from bench import answer_specific_scope_repair_v34 as S


def parents(*, parent_answer="no", with_uncertainty=False):
    answer_bundle, answer, ids = fixture()
    answer = copy.deepcopy(answer)
    answer["answer"] = parent_answer
    answer["grounds"][2]["claim"] = (
        "Permission is not established because the application fee is unknown."
    )
    answer["rationale"] = "No permission is established while the fee remains unknown."
    if with_uncertainty:
        answer["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": "The application fee is unknown.",
                "affected_ground_indices": [2],
                "evidence_ids": ids["scenario"],
            }
        ]
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["target_coverage"]["scope"] = {
        "status": "narrowed",
        "ground_ids": ["g002"],
        "reason": "The inference substitutes current fee knowledge for the broader permission target.",
        "evidence_ids": ids["policy_text"],
    }
    audit["commitment_fidelity"]["g002"] = {
        "status": "unsupported",
        "reason": "The policy says the fee does not change permission.",
        "evidence_ids": ids["policy_text"],
    }
    audit["commitment_fidelity"]["rationale"] = {
        "status": "unsupported",
        "reason": "The rationale treats the unknown fee as defeating permission.",
        "evidence_ids": ids["policy_text"],
    }
    if with_uncertainty:
        audit["uncertainty_effects"] = {
            "u000": {
                "reason": "The fee amount is unresolved but the supplied source says it does not change permission.",
                "evidence_ids": ids["policy_text"] + ids["scenario"],
            }
        }
    return answer_bundle, answer, ids, review_bundle, audit


def repair_reply(ids, *, answer="yes"):
    return {
        "disposition": "repair",
        "answer": answer,
        "ground_repairs": [
            {
                "component_id": "g002",
                "claim": "The questioner may apply despite the unknown application fee.",
                "evidence_ids": ids["policy_text"] + ids["scenario"],
            }
        ],
        "decisive_ground_ids": ["g000", "g001", "g002"],
        "rationale": "Registration permits the application and the source says the fee does not change permission.",
        "explanation": "Correct the fee-based narrowing while preserving the fixed permission target.",
    }


def test_concrete_narrowing_opens_one_reference_blind_local_repair():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    S.verify_repair_bundle(bundle)
    request = bundle["request"]
    assert request["protocol"] == S.PROTOCOL
    assert request["literal_target"] == answer_bundle["request"]["literal_target"]
    assert request["authorized_findings"]["editable_ground_ids"] == ["g002"]
    assert request["authorized_findings"]["required_ground_repairs"] == ["g002"]
    assert request["authorized_findings"]["rationale_editable"]
    serialized = json.dumps(request, sort_keys=True).lower()
    for forbidden in ("gold_answer", "reference_answer", "original_label", "expected_label"):
        assert forbidden not in serialized

    result = S.validate_repair(bundle, raw(repair_reply(ids)))
    assert result["status"] == "valid"
    assert result["final_answer"] == "yes"
    assert result["initial_answer"] == "no"
    assert not result["source_review_complete"]
    assert result["publication_authority"] == "none"


def test_supported_and_observed_grounds_are_frozen_by_code():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    bad = repair_reply(ids)
    bad["ground_repairs"][0]["component_id"] = "g000"
    result = S.validate_repair(bundle, raw(bad))
    assert result["status"] == "invalid"
    assert "outside the audit-authorized" in result["error"]

    bad = repair_reply(ids)
    bad["ground_repairs"][0]["component_id"] = "g001"
    result = S.validate_repair(bundle, raw(bad))
    assert result["status"] == "invalid"
    assert "outside the audit-authorized" in result["error"]


def test_narrowing_links_do_not_authorize_edits_to_supported_rules():
    answer_bundle, answer, ids, _, audit = parents()
    audit["target_coverage"]["scope"]["ground_ids"] = ["g000", "g001", "g002"]
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    assert bundle["request"]["authorized_findings"]["editable_ground_ids"] == ["g002"]
    bad = repair_reply(ids)
    bad["ground_repairs"][0]["component_id"] = "g000"
    assert S.validate_repair(bundle, raw(bad))["status"] == "invalid"


def test_narrowed_unresolved_inference_is_editable_without_rewriting_supported_rules():
    answer_bundle, answer, ids, _, audit = parents()
    audit["target_coverage"]["scope"]["ground_ids"] = ["g000", "g001", "g002"]
    audit["commitment_fidelity"]["g002"]["status"] = "unresolved"
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    assert bundle["request"]["authorized_findings"]["editable_ground_ids"] == ["g002"]
    assert bundle["request"]["authorized_findings"]["required_ground_repairs"] == []
    assert S.validate_repair(bundle, raw(repair_reply(ids)))["status"] == "valid"


def test_identity_ground_edit_cannot_authorize_a_polarity_change():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    bad = repair_reply(ids)
    original = bundle["request"]["frozen_answer"]["grounds"][2]
    bad["ground_repairs"][0]["claim"] = original["claim"]
    bad["ground_repairs"][0]["evidence_ids"] = list(reversed(original["evidence_ids"]))
    result = S.validate_repair(bundle, raw(bad))
    assert result["status"] == "invalid"
    assert "must change" in result["error"]


def test_polarity_change_requires_a_concrete_ground_edit():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    bad = repair_reply(ids)
    bad["ground_repairs"] = []
    result = S.validate_repair(bundle, raw(bad))
    assert result["status"] == "invalid"
    assert "unsupported editable commitment" in result["error"]


def test_genuine_missing_fact_inventory_is_preserved_exactly():
    answer_bundle, answer, ids, _, audit = parents(with_uncertainty=True)
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    parent_uncertainties = copy.deepcopy(bundle["request"]["frozen_answer"]["uncertainties"])
    result = S.validate_repair(bundle, raw(repair_reply(ids)))
    assert result["status"] == "valid"
    assert result["candidate"]["native_parent"]["proposal"]["uncertainties"] == parent_uncertainties


def test_plain_abstention_or_unresolved_review_does_not_open_selective_repair():
    answer_bundle, answer, ids = fixture()
    answer = copy.deepcopy(answer)
    answer["answer"] = "abstain"
    answer["decisive_ground_indices"] = []
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    for field in V.TARGET_FIELDS:
        audit["target_coverage"][field] = {
            "status": "unresolved",
            "ground_ids": [],
            "reason": "The abstaining parent supplies no decisive support for this target field.",
            "evidence_ids": ids["policy_text"],
        }
    with pytest.raises(ValueError, match="concrete scope/source defect"):
        S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))


def test_observed_fact_defect_alone_has_no_model_edit_surface():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["commitment_fidelity"]["g001"] = {
        "status": "unsupported",
        "reason": "The observed-fact paraphrase is not supported by the scenario.",
        "evidence_ids": ids["scenario"],
    }
    with pytest.raises(ValueError, match="no safe local repair surface"):
        S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))


def test_repairer_can_withdraw_to_abstention_without_manufacturing_a_recovery():
    answer_bundle, answer, _, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    reply = {
        "disposition": "abstain",
        "explanation": "The audit defect is real but no supported local binary correction is available.",
    }
    result = S.validate_repair(bundle, raw(reply))
    assert result["status"] == "valid"
    assert result["repair_status"] == "valid_abstention"
    assert result["final_answer"] == "abstain"
    assert result["candidate"] is None


def test_transition_metrics_do_not_count_binary_to_abstain_as_correct_recovery():
    repaired = {
        "withdraw": {"status": "valid", "final_answer": "abstain"},
        "recover": {"status": "valid", "final_answer": "yes"},
        "harm": {"status": "valid", "final_answer": "no"},
        "failure": {"status": "invalid", "final_answer": "yes"},
    }
    report = S.compare_repairs(
        {"withdraw": "no", "recover": "no", "harm": "yes", "failure": "yes"},
        repaired,
        {"withdraw": "yes", "recover": "yes", "harm": "yes", "failure": "yes"},
    )
    assert report["transitions"]["correct_recovery"] == ["recover"]
    assert report["transitions"]["binary_to_abstain"] == ["withdraw"]
    assert report["transitions"]["correct_loss"] == ["harm"]
    assert report["transitions"]["new_wrong_binary"] == ["harm"]
    assert report["transitions"]["operational_failure"] == ["failure"]
