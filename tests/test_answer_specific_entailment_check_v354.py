"""V3.5.4 bounded abstention entailment proposal and unchanged V3.5.3 handoff."""

import copy
import json

import pytest
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _custom_bundle

from bench import answer_specific_entailment_check_v354 as E
from bench import answer_specific_original_target_v353 as P


def abstention_payload(request, *, two=False):
    policy = citations(request, "policy_text")
    scenario = citations(request, "scenario")
    uncertainties = [
        {
            "kind": "missing_fact",
            "description": "Whether the reported object facts entail the exact asset designation is unresolved.",
            "affected_ground_indices": [0],
            "evidence_ids": policy + scenario,
        }
    ]
    if two:
        uncertainties.append(
            {
                "kind": "missing_fact",
                "description": "Whether third-party rights required for the intended reuse are cleared is unreported.",
                "affected_ground_indices": [0],
                "evidence_ids": policy + scenario,
            }
        )
    return {
        "answer": "abstain",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The source distinguishes the exact target from other propositions.",
                "evidence_ids": policy,
            }
        ],
        "decisive_ground_indices": [],
        "rationale": "The exact target remains unresolved on the frozen first response.",
        "uncertainties": uncertainties,
    }


def setup(*, two=False):
    bundle, _, _ = _custom_bundle()
    request = bundle["requests"]["original"]
    frozen = P.validate_proposal(bundle, "original", raw(abstention_payload(request, two=two)))
    assert frozen["status"] == "valid", frozen
    basis = {
        "basis": "supplied_snapshot",
        "reason": "Assess only the frozen supplied policy and record snapshot.",
        "evidence_ids": citations(request, "question"),
    }
    observations = [
        {
            "observation_id": "r001",
            "proposition_role": "work_status",
            "subject": "object-27992",
            "field": "is_public_domain",
            "value_type": "boolean",
            "value": True,
            "evidence_ids": citations(request, "scenario"),
            "source_locator": "frozen-record/object-27992",
        },
        {
            "observation_id": "r002",
            "proposition_role": "asset_identity",
            "subject": "object-27992",
            "field": "image_id",
            "value_type": "string",
            "value": "image-abc",
            "evidence_ids": citations(request, "scenario"),
            "source_locator": "frozen-record/object-27992",
        },
    ]
    entailment_request = E.prepare_request(bundle, "original", frozen, basis, observations)
    return bundle, frozen, entailment_request


def binary_reply(request, *, answer="yes"):
    policy = citations(request, "policy_text")
    scenario = citations(request, "scenario")
    return {
        "missing_fact_assessments": [
            {
                "uncertainty_id": "u000",
                "status": "derivable_from_supplied_evidence",
                "reason": "The cited policy and reported facts support the exact target proposition without treating an indicator as a necessary premise.",
                "evidence_ids": policy + scenario,
                "record_observation_ids": ["r001", "r002"],
                "derivation_ground_indices": [2],
                "evidence_request": None,
            }
        ],
        "proposal": {
            "answer": answer,
            "grounds": [
                {
                    "kind": "source_rule",
                    "claim": "The cited policy supplies the governing source rule.",
                    "evidence_ids": policy,
                },
                {
                    "kind": "observed_fact",
                    "claim": "The frozen scenario reports the object facts used by the derivation.",
                    "evidence_ids": scenario,
                },
                {
                    "kind": "inference",
                    "claim": "Under the supplied source rule, the reported facts entail the exact target proposition.",
                    "evidence_ids": policy + scenario,
                },
            ],
            "decisive_ground_indices": [0, 1, 2],
            "rationale": "The exact target is derivable from the supplied source rule and reported facts.",
            "uncertainties": [],
        },
    }


def abstain_reply(request, *, assessments=None):
    policy = citations(request, "policy_text")
    scenario = citations(request, "scenario")
    if assessments is None:
        assessments = [
            {
                "uncertainty_id": "u000",
                "status": "unsettled_source_record_correspondence",
                "reason": "The source-to-record step is not established by the supplied snapshot.",
                "evidence_ids": policy + scenario,
                "record_observation_ids": ["r001", "r002"],
                "derivation_ground_indices": [],
                "evidence_request": "Provide source evidence that directly binds the reported record facts to the target asset-level designation.",
            }
        ]
    proposal_grounds = []
    if any(item["status"] == "derivable_from_supplied_evidence" for item in assessments):
        proposal_grounds = binary_reply(request)["proposal"]["grounds"]
    return {
        "missing_fact_assessments": assessments,
        "proposal": {
            "answer": "abstain",
            "grounds": proposal_grounds,
            "decisive_ground_indices": [],
            "rationale": "A target-required source/record correspondence remains unsupported.",
            "uncertainties": [
                {
                    "kind": "missing_fact",
                    "description": "The target-required source/record correspondence remains unresolved.",
                    "affected_ground_indices": [],
                    "evidence_ids": policy + scenario,
                }
            ],
        },
    }


def test_request_binds_exact_abstention_basis_observations_and_native_context():
    bundle, frozen, request = setup()
    E.verify_request(bundle, frozen, request)
    assert request["frozen_abstention"]["answer"] == "abstain"
    assert request["selected_missing_facts"][0]["uncertainty_id"] == "u000"
    assert request["qualification_fingerprint"]["reuse_mode"] == "exact_native_replay_only"
    assert (
        request["native_qualification"]["lane_literal_target"]
        == bundle["requests"]["original"]["lane_literal_target"]
    )
    assert request["reference_labels_supplied"] is False


def test_binary_proposal_passes_native_validation_but_is_not_released_before_v353_review():
    bundle, frozen, request = setup()
    result = E.validate_reply(bundle, frozen, request, raw(binary_reply(request)))
    assert result["status"] == "valid", result
    assert result["proposed_answer"] == "yes"
    assert result["review_eligible"] is True
    assert result["released_answer"] == "abstain"
    assert result["original_abstention_preserved"] is True
    review_request = E.prepare_independent_review(bundle, frozen, request, result)
    assert review_request["protocol"] == P.REVIEW_PROTOCOL
    assert review_request == P.prepare_review_request(bundle, result["proposal_result"])


def test_unsettled_correspondence_stays_abstain_with_specific_evidence_request():
    bundle, frozen, request = setup()
    result = E.validate_reply(bundle, frozen, request, raw(abstain_reply(request)))
    assert result["status"] == "valid", result
    assert result["proposed_answer"] == "abstain"
    assert result["review_eligible"] is False
    with pytest.raises(ValueError):
        E.prepare_independent_review(bundle, frozen, request, result)


def test_binary_cannot_bypass_necessary_or_unsettled_missing_fact():
    bundle, frozen, request = setup()
    payload = binary_reply(request)
    payload["missing_fact_assessments"][0].update(
        status="absent_and_necessary",
        derivation_ground_indices=[],
        evidence_request="Provide the missing asset-specific designation.",
    )
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "invalid"
    assert "cannot bypass" in result["error"]


def test_derived_fact_must_remain_explicit_inference_not_new_observation():
    bundle, frozen, request = setup()
    payload = binary_reply(request)
    payload["missing_fact_assessments"][0]["derivation_ground_indices"] = [1]
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "invalid"
    assert "marked as inference" in result["error"]


def test_all_selected_missing_facts_are_covered_and_clearance_gap_blocks_conjunctive_binary():
    bundle, frozen, request = setup(two=True)
    payload = binary_reply(request)
    first = payload["missing_fact_assessments"][0]
    payload["missing_fact_assessments"] = [
        first,
        {
            "uncertainty_id": "u001",
            "status": "absent_and_necessary",
            "reason": "Third-party clearance is a separate explicit conjunct and is unreported.",
            "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
            "record_observation_ids": [],
            "derivation_ground_indices": [],
            "evidence_request": "Provide the third-party permissions or facts establishing that no such clearance is required.",
        },
    ]
    bad = E.validate_reply(bundle, frozen, request, raw(payload))
    assert bad["status"] == "invalid"

    good_payload = abstain_reply(request, assessments=payload["missing_fact_assessments"])
    good = E.validate_reply(bundle, frozen, request, raw(good_payload))
    assert good["status"] == "valid", good
    assert good["proposed_answer"] == "abstain"


def test_changed_record_observation_changes_request_and_prevents_cross_replay():
    bundle, frozen, request = setup()
    changed = copy.deepcopy(request["typed_record_observations"])
    changed[0]["value"] = False
    other = E.prepare_request(
        bundle,
        "original",
        frozen,
        request["assessment_basis"],
        changed,
        proposition_guardrails=tuple(request["proposition_guardrails"]),
    )
    assert other["request_sha256"] != request["request_sha256"]
    result = E.validate_reply(bundle, frozen, request, raw(binary_reply(request)))
    with pytest.raises(ValueError):
        E.verify_result(bundle, frozen, other, result)


def test_foreign_record_observation_id_and_incomplete_assessment_coverage_fail_closed():
    bundle, frozen, request = setup()
    payload = binary_reply(request)
    payload["missing_fact_assessments"][0]["record_observation_ids"] = ["foreign"]
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "invalid"
    assert "foreign record observation" in result["error"]

    bundle, frozen, request = setup(two=True)
    payload = binary_reply(request)
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "invalid"
    assert "cover exactly" in result["error"]


def test_absent_but_not_necessary_indicator_can_be_binary_but_still_requires_review():
    bundle, frozen, request = setup()
    payload = binary_reply(request)
    payload["missing_fact_assessments"][0] = {
        "uncertainty_id": "u000",
        "status": "absent_but_not_necessary",
        "reason": "The source does not make the missing indicator a necessary condition for the exact target.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
        "record_observation_ids": [],
        "derivation_ground_indices": [],
        "evidence_request": None,
    }
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "valid", result
    assert result["review_eligible"] is True
    assert result["released_answer"] == "abstain"


def test_external_verification_cannot_be_replaced_by_snapshot_entailment():
    bundle, frozen, request = setup()
    basis = {**request["assessment_basis"], "basis": "external_verification"}
    with pytest.raises(ValueError, match="external verification"):
        E.prepare_request(bundle, "original", frozen, basis, request["typed_record_observations"])


def test_native_handoff_preserves_omitted_fields_in_nested_model_object():
    bundle, frozen, request = setup()
    payload = binary_reply(request)
    del payload["proposal"]["uncertainties"]
    result = E.validate_reply(bundle, frozen, request, raw(payload))
    assert result["status"] == "valid", result
    native_object = json.loads(bytes.fromhex(result["proposal_result"]["raw_hex"]))
    assert native_object == payload["proposal"]
    assert "uncertainties" not in native_object
    assert result["reply"]["proposal"] == payload["proposal"]
