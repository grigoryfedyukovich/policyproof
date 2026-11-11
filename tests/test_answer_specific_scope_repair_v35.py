"""V3.5 selective-repair authorization and disjoint wire-shape regressions."""

import copy
import json

import pytest
from test_answer_specific_prediction import clear_audit, fixture, raw
from test_answer_specific_scope_repair_v34 import parents, repair_reply

from bench import answer_specific_revalidation_v33 as V
from bench import answer_specific_scope_repair_v35 as S


def test_narrowing_supported_commitments_is_concern_only_and_dispatch_stops():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["target_coverage"]["scope"] = {
        "status": "narrowed",
        "ground_ids": ["g000", "g001", "g002"],
        "reason": "The review asks whether this particular presentation satisfies extra conditions.",
        "evidence_ids": ids["policy_text"],
    }

    decision = S.assess_repair_authorization(answer_bundle, raw(answer), raw(audit))
    assert not decision["repair_authorized"]
    assert decision["review_concern_only"]
    assert decision["editable_ground_ids"] == []
    assert decision["unsupported_commitments"] == {}
    assert decision["authorization_reason"] == "narrowing_only_with_supported_commitments"
    with pytest.raises(ValueError, match="narrowing_only_with_supported_commitments"):
        S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))


def test_narrowed_unresolved_ground_still_opens_only_that_local_surface():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["target_coverage"]["scope"] = {
        "status": "narrowed",
        "ground_ids": ["g000", "g002"],
        "reason": "The inference may narrow the literal target.",
        "evidence_ids": ids["policy_text"],
    }
    audit["commitment_fidelity"]["g002"] = {
        "status": "unresolved",
        "reason": "The inference remains unresolved against the cited rule.",
        "evidence_ids": ids["policy_text"],
    }
    decision = S.assess_repair_authorization(answer_bundle, raw(answer), raw(audit))
    assert decision["repair_authorized"]
    assert decision["editable_ground_ids"] == ["g002"]
    assert decision["required_ground_repairs"] == []
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    assert bundle["request"]["authorized_findings"]["editable_ground_ids"] == ["g002"]


def test_unsupported_rationale_only_is_a_separate_explicit_repair_case():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["commitment_fidelity"]["rationale"] = {
        "status": "unsupported",
        "reason": "The rationale adds a condition not stated by the rule.",
        "evidence_ids": ids["policy_text"],
    }
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    auth = bundle["request"]["authorized_findings"]
    assert auth["editable_ground_ids"] == []
    assert auth["rationale_editable"]
    assert auth["authorization_reason"] == "unsupported_rationale"


def test_unsupported_observation_alone_does_not_make_observation_editable():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["commitment_fidelity"]["g001"] = {
        "status": "unsupported",
        "reason": "The observation paraphrase is challenged.",
        "evidence_ids": ids["scenario"],
    }
    decision = S.assess_repair_authorization(answer_bundle, raw(answer), raw(audit))
    assert not decision["repair_authorized"]
    assert decision["authorization_reason"] == "defect_has_no_mutable_local_surface"
    with pytest.raises(ValueError, match="defect_has_no_mutable_local_surface"):
        S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))


def test_wire_schema_is_disjoint_and_machine_visible():
    answer_bundle, answer, _, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    schema = bundle["request"]["response_schema"]
    assert schema["discriminator"]["propertyName"] == "disposition"
    assert len(schema["oneOf"]) == 2
    withdrawal = schema["$defs"]["WithdrawalResponse"]
    binary = schema["$defs"]["BinaryRepairResponse"]
    assert withdrawal["additionalProperties"] is False
    assert set(withdrawal["properties"]) == {"disposition", "explanation"}
    assert binary["additionalProperties"] is False
    assert "ground_repairs" in binary["properties"]


def test_clean_withdrawal_is_recommendation_not_selected_answer():
    answer_bundle, answer, _, _, audit = parents(parent_answer="yes")
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    result = S.validate_repair(
        bundle,
        raw(
            {
                "disposition": "abstain",
                "explanation": "The bounded correction cannot support a replacement binary.",
            }
        ),
    )
    assert result["status"] == "valid"
    assert result["ordinary_prediction"] == "yes"
    assert result["proposal_kind"] == "withdrawal"
    assert result["proposed_answer"] is None
    assert result["withdrawal_recommended"]


def test_hybrid_withdrawal_and_extra_fields_are_rejected_by_wire_contract():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    hybrid = {
        "disposition": "abstain",
        "explanation": "Withdraw.",
        "ground_repairs": repair_reply(ids)["ground_repairs"],
    }
    result = S.validate_repair(bundle, raw(hybrid))
    assert result["status"] == "invalid"
    assert result["proposal_kind"] == "operational_failure"

    extra = {
        "disposition": "abstain",
        "explanation": "Withdraw.",
        "answer": "no",
    }
    assert S.validate_repair(bundle, raw(extra))["status"] == "invalid"


def test_duplicate_out_of_scope_and_identity_ground_edits_fail():
    answer_bundle, answer, ids, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))

    duplicate = repair_reply(ids)
    duplicate["ground_repairs"].append(copy.deepcopy(duplicate["ground_repairs"][0]))
    assert S.validate_repair(bundle, raw(duplicate))["status"] == "invalid"

    outside = repair_reply(ids)
    outside["ground_repairs"][0]["component_id"] = "g000"
    assert S.validate_repair(bundle, raw(outside))["status"] == "invalid"

    identity = repair_reply(ids)
    original = bundle["request"]["frozen_answer"]["grounds"][2]
    identity["ground_repairs"][0]["claim"] = original["claim"]
    identity["ground_repairs"][0]["evidence_ids"] = list(reversed(original["evidence_ids"]))
    result = S.validate_repair(bundle, raw(identity))
    assert result["status"] == "invalid"
    assert "must change" in result["error"]


def test_polarity_flip_requires_authorized_ground_content_change():
    answer_bundle, answer, ids = fixture()
    review_bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V331)
    audit = clear_audit(review_bundle, ids)
    audit["commitment_fidelity"]["rationale"] = {
        "status": "unsupported",
        "reason": "The rationale overstates the rule.",
        "evidence_ids": ids["policy_text"],
    }
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    reply = {
        "disposition": "repair",
        "answer": "no",
        "ground_repairs": [],
        "decisive_ground_ids": ["g000", "g001", "g002"],
        "rationale": "A narrower rationale that removes the unsupported statement.",
        "explanation": "Change the rationale and flip the answer.",
    }
    result = S.validate_repair(bundle, raw(reply))
    assert result["status"] == "invalid"
    assert "polarity change requires" in result["error"]


def test_v35_request_stays_reference_blind():
    answer_bundle, answer, _, _, audit = parents()
    bundle = S.prepare_repair_bundle(answer_bundle, raw(answer), raw(audit))
    serialized = json.dumps(bundle["request"], sort_keys=True).lower()
    for forbidden in ("gold_answer", "reference_answer", "original_label", "expected_label"):
        assert forbidden not in serialized
