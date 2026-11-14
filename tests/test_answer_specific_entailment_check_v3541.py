"""Mixed-indicator/residual-premise contracts and unchanged native review."""

import copy
import json

import pytest
from jsonschema import Draft202012Validator, ValidationError
from test_answer_specific_entailment_check_v354 import binary_reply, setup
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _review_base

from bench import answer_specific_entailment_check_v354 as previous
from bench import answer_specific_entailment_check_v3541 as E
from bench import answer_specific_original_target_v353 as P


def prepared(*, two=False):
    bundle, parent, old = setup(two=two)
    request = E.prepare_request(
        bundle, "original", parent, old["assessment_basis"], old["typed_record_observations"]
    )
    return bundle, parent, request


def mixed_reply(request):
    reply = binary_reply(request)
    reply["missing_fact_assessments"][0].update(
        status="absent_but_not_necessary",
        derivation_ground_indices=[],
        justification_ground_indices=[2],
        evidence_request=None,
    )
    reply["residual_evidence_needs"] = [
        {
            "need_id": "n000",
            "premise": "The particular asset belongs to the designated reuse program.",
            "reason": "An unnecessary UI indicator and the underlying designation are distinct.",
            "evidence_ids": citations(request, "scenario") + citations(request, "policy_text"),
            "source_fact_ids": [],
            "evidence_request": "Provide image-bound designation evidence or its policy derivation.",
        }
    ]
    reply["proposal"].update(
        answer="abstain",
        decisive_ground_indices=[],
        rationale="The indicator is unnecessary while the underlying designation is unresolved.",
        uncertainties=[
            {
                "kind": "missing_fact",
                "description": "The underlying asset designation remains unknown.",
                "affected_ground_indices": [2],
                "evidence_ids": citations(request, "scenario"),
            }
        ],
    )
    reply["proposal"]["grounds"][2]["claim"] = (
        "Absence of an unnecessary label does not establish the underlying asset designation."
    )
    return reply


def test_nonessential_indicator_and_material_residual_need_form_valid_abstention():
    bundle, parent, request = prepared()
    reply = mixed_reply(request)
    Draft202012Validator(request["response_schema"]).validate(reply)
    checked = E.validate_reply(bundle, parent, request, raw(reply))
    assert checked["status"] == "valid", checked
    assert checked["proposed_answer"] == checked["released_answer"] == "abstain"
    assert checked["review_eligible"] is False
    E.verify_result(bundle, parent, request, checked)
    with pytest.raises(ValueError, match="only valid binary"):
        E.prepare_independent_review(bundle, parent, request, checked)


def test_residual_required_premise_blocks_binary_even_when_indicator_is_unnecessary():
    bundle, parent, request = prepared()
    reply = mixed_reply(request)
    reply["proposal"]["answer"] = "yes"
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(reply)
    checked = E.validate_reply(bundle, parent, request, raw(reply))
    assert checked["status"] == "invalid" and "unresolved required premise" in checked["error"]


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "derivable_from_supplied_evidence", "derivation_ground_indices": []},
        {"status": "derivable_from_supplied_evidence", "evidence_request": "Need new data"},
        {"status": "absent_and_necessary", "derivation_ground_indices": []},
        {"status": "unsettled_source_record_correspondence", "derivation_ground_indices": []},
        {"derivation_ground_indices": [True]},
        {"derivation_ground_indices": ["2"]},
    ],
)
def test_status_shape_and_index_type_fail_both_schema_and_validator(changes):
    bundle, parent, request = prepared()
    reply = binary_reply(request)
    reply["missing_fact_assessments"][0].update(changes)
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(reply)
    assert E.validate_reply(bundle, parent, request, raw(reply))["status"] == "invalid"


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_derived_binary_is_unreleased_until_unchanged_native_review(answer):
    bundle, parent, request = prepared()
    checked = E.validate_reply(bundle, parent, request, raw(binary_reply(request, answer=answer)))
    assert checked["status"] == "valid", checked
    assert checked["review_eligible"] and checked["released_answer"] == "abstain"
    review = E.prepare_independent_review(bundle, parent, request, checked)
    assert review == P.prepare_review_request(bundle, checked["proposal_result"])
    payload = _review_base(review)
    if answer == "no":
        payload["applicability"]["individual_applicability"] = "no"
        payload["decisive_negative_branch"] = {
            "status": "supported",
            "route_kind": "direct_denial",
            "exception_id": None,
            "activation_fact_ids": [],
            "override_fact_ids": [],
            "reason": "Authored native control attests a source denial of the exact target.",
            "evidence_ids": citations(review, "policy_text") + citations(review, "scenario"),
        }
    audited = P.validate_review(bundle, review, raw(payload))
    assert audited["status"] == "valid", audited
    assert audited["released_answer"] == answer


def test_derived_truth_must_point_to_inference_not_claim_new_observation():
    bundle, parent, request = prepared()
    reply = binary_reply(request)
    reply["missing_fact_assessments"][0]["derivation_ground_indices"] = [1]
    checked = E.validate_reply(bundle, parent, request, raw(reply))
    assert checked["status"] == "invalid" and "inference" in checked["error"]


def test_clearance_unknown_cannot_be_omitted_or_relabelled_by_image_result():
    bundle, parent, request = prepared(two=True)
    reply = binary_reply(request)
    assert E.validate_reply(bundle, parent, request, raw(reply))["status"] == "invalid"
    reply["missing_fact_assessments"].append(
        {
            "uncertainty_id": "u001",
            "status": "absent_and_necessary",
            "reason": "The explicit clearance conjunct remains unknown.",
            "evidence_ids": citations(request, "scenario"),
            "evidence_request": "Provide the required clearance facts.",
        }
    )
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(reply)
    assert E.validate_reply(bundle, parent, request, raw(reply))["status"] == "invalid"


def test_abstention_with_no_unresolved_premise_fails_both_schema_and_native_profile():
    bundle, parent, request = prepared()
    reply = binary_reply(request)
    reply["proposal"]["answer"] = "abstain"
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(reply)
    assert E.validate_reply(bundle, parent, request, raw(reply))["status"] == "invalid"


def test_legacy_mixed_reply_stays_invalid_and_cannot_be_reinterpreted_by_new_protocol():
    bundle, parent, old_request = setup()
    reply = binary_reply(old_request)
    reply["proposal"]["answer"] = "abstain"
    reply["missing_fact_assessments"][0].update(
        status="absent_but_not_necessary", evidence_request="Need the underlying designation"
    )
    before = previous.validate_reply(bundle, parent, old_request, raw(reply))
    assert before["status"] == "invalid"
    with pytest.raises(ValueError, match="not a V3.5.4.1"):
        E.validate_reply(bundle, parent, old_request, raw(reply))
    assert previous.validate_reply(bundle, parent, old_request, raw(reply)) == before


def test_exact_request_binding_and_nested_proposal_values_are_preserved():
    bundle, parent, request = prepared()
    reply = binary_reply(request)
    del reply["proposal"]["uncertainties"]
    checked = E.validate_reply(bundle, parent, request, raw(reply))
    assert checked["status"] == "valid"
    assert json.loads(bytes.fromhex(checked["proposal_result"]["raw_hex"])) == reply["proposal"]
    altered = copy.deepcopy(request)
    altered["assessment_basis"]["basis"] = "external_verification"
    with pytest.raises(ValueError):
        E.verify_result(bundle, parent, altered, checked)
