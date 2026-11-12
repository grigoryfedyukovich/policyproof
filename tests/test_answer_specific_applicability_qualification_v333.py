"""Controls for candidate-blind applicability qualification and V3.3.3 review."""

import copy
import json

import pytest

from bench import answer_specific_applicability_qualification_v333 as A
from bench import answer_specific_policy_qualification_v32 as Q
from bench import answer_specific_reference_v3 as T
from bench import answer_specific_revalidation_v33 as V


def raw(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def source_fixture(*, claim_layer="conditional_route", candidate_uncertainty=False):
    public = {
        "id": "source-frame-route",
        "policy_text": (
            "A registered scheme may use the relief route for a qualifying contribution. "
            "An unregistered scheme may not use that route. "
            "A non-qualifying contribution may not use that route."
        ),
        "question": (
            "If the scheme is registered and the contribution qualifies, "
            "is the relief route available for this contribution?"
        ),
        "scenario": (
            "The contribution is contemplated. Registration and contribution qualification "
            "are not established."
        ),
    }
    target_request = T.prepare_target_request(public, protocol=T.TARGET_PROTOCOL_V3)
    cites = {
        source: [
            row["citation_id"]
            for row in target_request["citation_catalog"]
            if row["source"] == source
        ]
        for source in ("policy_text", "question", "scenario")
    }
    target = {
        "yes_means": (
            "If the scheme is registered and the contribution is qualifying, "
            "the stated relief route is available for this contribution."
        ),
        "answer_mode": "route_exists",
        "quantifier": "individual",
        "time": "For the contemplated contribution",
        "scope": "Availability of the stated relief route for this contribution",
        # Deliberately not a verbatim condition catalog: source qualification must
        # author the source-substantive requirements instead of copying this tuple.
        "explicit_conditions": ["Under the conditional wording of the question."],
        "question_evidence_ids": cites["question"],
        "context_evidence_ids": cites["scenario"],
    }
    bound_target = T.validate_target_qualification(
        target_request,
        raw(
            {
                "target": target,
                "source_justification": "The question asks a conditional route proposition.",
                "policy_evidence_ids": cites["policy_text"],
                "limitations": [],
            }
        ),
    )
    assert bound_target["status"] == "valid", bound_target

    app_request = A.prepare_applicability_request(target_request, bound_target)
    app_response = {
        "claim_layer": claim_layer,
        "conditions": [
            {
                "description": "The scheme is registered.",
                "policy_evidence_ids": cites["policy_text"],
                "context_evidence_ids": cites["scenario"],
            },
            {
                "description": "The contribution is qualifying.",
                "policy_evidence_ids": cites["policy_text"],
                "context_evidence_ids": cites["scenario"],
            },
        ]
        if claim_layer != "rule_or_type"
        else [],
        "rationale": "The source and question determine the claim layer before any answer exists.",
        "evidence_ids": cites["question"] + cites["policy_text"],
    }
    app_binding = A.validate_applicability_qualification(
        target_request, bound_target, app_request, raw(app_response)
    )
    assert app_binding["status"] == "valid", app_binding

    answer_bundle = Q.prepare_answer_bundle(
        target_request,
        bound_target,
        applicability_request=app_request,
        applicability_binding=app_binding,
    )
    answer = {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The policy supplies the route under its substantive antecedents.",
                "evidence_ids": cites["policy_text"],
            },
            {
                "kind": "observed_fact",
                "claim": public["scenario"],
                "evidence_ids": cites["scenario"],
            },
            {
                "kind": "inference",
                "claim": "The exact conditional route proposition is supported.",
                "evidence_ids": cites["policy_text"] + cites["question"],
            },
        ],
        "decisive_ground_indices": [0, 2],
        "rationale": "This answers the conditional route, not present eligibility.",
        "uncertainties": [],
    }
    if candidate_uncertainty:
        answer["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": "Registration is not established for the present case.",
                "affected_ground_indices": [1],
                "evidence_ids": cites["scenario"],
            }
        ]
    assert Q.validate_answer(answer_bundle, raw(answer))["status"] == "valid"
    return target_request, bound_target, app_request, app_binding, answer_bundle, answer, cites


def review_reply(bundle, cites, *, claim_support="yes", present_eligibility="undetermined"):
    frozen = bundle["request"]["frozen_answer"]
    decisive = frozen["grounds"][frozen["decisive_ground_indices"][0]]["component_id"]
    result = {
        "target_coverage": {
            field: {
                "status": "covered",
                "ground_ids": [decisive],
                "reason": "The decisive source-backed route ground covers this target field.",
                "evidence_ids": cites["policy_text"] + cites["question"],
            }
            for field in V.TARGET_FIELDS
        },
        "commitment_fidelity": {},
        "uncertainty_effects": {},
        "applicability": {
            "claim_layer": bundle["request"]["source_applicability_frame"]["claim_layer"],
            "claim_support": claim_support,
            "present_eligibility": present_eligibility,
            "conditions": {
                key: {
                    "status": "unknown",
                    "reason": (
                        "The source requirement is bound but present satisfaction is unstated."
                    ),
                    "evidence_ids": cites["policy_text"] + cites["scenario"],
                }
                for key in bundle["request"]["condition_catalog"]
            },
            "reason": (
                "The conditional route is source-supported while present satisfaction is unresolved."
            ),
            "evidence_ids": cites["policy_text"] + cites["scenario"],
        },
        "new_uncertainties": [],
    }
    for key, item in bundle["request"]["commitment_catalog"].items():
        evidence = cites["policy_text"]
        if item["kind"] == "observed_fact":
            evidence = cites["scenario"]
        elif item["kind"] in {"inference", "rationale"}:
            evidence = cites["policy_text"] + cites["question"]
        result["commitment_fidelity"][key] = {
            "status": "supported",
            "reason": "The commitment is faithful to the exact frozen proposition.",
            "evidence_ids": evidence,
        }
    for key in bundle["request"]["uncertainty_catalog"]:
        result["uncertainty_effects"][key] = {
            "reason": "Compare the exact claim with only this unresolved fact varied.",
            "evidence_ids": cites["policy_text"] + cites["scenario"],
            "hypothesis": "The unresolved fact holds.",
            "when_true": {
                "answer": "yes",
                "reason": "The exact claim remains supported.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            },
            "when_false": {
                "answer": "yes",
                "reason": "The exact claim remains supported.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            },
        }
    return result


def test_source_qualification_is_candidate_blind_and_assigns_stable_uncertainty_ids():
    target_request, bound_target, app_request, app_binding, _, _, _ = source_fixture()
    assert app_request["protocol"] == A.PROTOCOL
    assert not any(key in app_request for key in ("answer", "reference", "score", "selected_stage"))
    assert app_binding["candidate_answer_seen"] is False
    assert app_binding["reference_seen"] is False
    assert [row["condition_id"] for row in app_binding["frame"]["conditions"]] == [
        "c000",
        "c001",
    ]
    assert [row["uncertainty_id"] for row in app_binding["frame"]["conditions"]] == [
        "a000",
        "a001",
    ]
    assert app_binding["frame"]["conditions"][0]["description"] != target_request.get(
        "explicit_conditions"
    )
    A.verify_applicability_binding(target_request, bound_target, app_request, app_binding)


def test_source_qualification_does_not_copy_literal_explicit_conditions():
    _, bound_target, _, app_binding, _, _, _ = source_fixture()
    literal_conditions = bound_target["target"]["explicit_conditions"]
    frame_conditions = [row["description"] for row in app_binding["frame"]["conditions"]]
    assert literal_conditions == ["Under the conditional wording of the question."]
    assert frame_conditions == ["The scheme is registered.", "The contribution is qualifying."]


def test_source_qualification_separates_rule_type_from_actual_outcome_layers():
    _, _, _, rule_binding, _, _, _ = source_fixture(claim_layer="rule_or_type")
    _, _, _, outcome_binding, _, _, _ = source_fixture(claim_layer="actual_outcome")
    assert rule_binding["frame"]["claim_layer"] == "rule_or_type"
    assert outcome_binding["frame"]["claim_layer"] == "actual_outcome"
    assert rule_binding["frame_sha256"] != outcome_binding["frame_sha256"]


def test_source_qualification_requires_policy_and_question_for_layer_and_policy_for_conditions():
    target_request, bound_target, app_request, _, _, _, cites = source_fixture()
    bad_layer = {
        "claim_layer": "conditional_route",
        "conditions": [
            {
                "description": "The scheme is registered.",
                "policy_evidence_ids": cites["policy_text"],
                "context_evidence_ids": cites["scenario"],
            }
        ],
        "rationale": "Missing question provenance.",
        "evidence_ids": cites["policy_text"],
    }
    result = A.validate_applicability_qualification(
        target_request, bound_target, app_request, raw(bad_layer)
    )
    assert result["status"] == "invalid" and "question and policy" in result["error"]

    bad_condition = copy.deepcopy(bad_layer)
    bad_condition["evidence_ids"] = cites["question"] + cites["policy_text"]
    bad_condition["conditions"][0]["policy_evidence_ids"] = cites["scenario"]
    result = A.validate_applicability_qualification(
        target_request, bound_target, app_request, raw(bad_condition)
    )
    assert result["status"] == "invalid"


def test_frame_bound_answer_request_is_versioned_and_legacy_shape_remains_opt_in():
    target_request, bound_target, app_request, app_binding, framed, _, _ = source_fixture()
    legacy = Q.prepare_answer_bundle(target_request, bound_target)
    assert legacy["format"] == Q.ANSWER_BUNDLE_FORMAT
    assert legacy["request"]["protocol"] == Q.ANSWER_PROTOCOL
    assert "source_applicability_frame" not in legacy["request"]
    assert framed["format"] == Q.ANSWER_BUNDLE_FORMAT_V321
    assert framed["request"]["protocol"] == Q.ANSWER_PROTOCOL_V321
    assert framed["request"]["source_applicability_frame"] == app_binding["frame"]
    assert framed["request"]["source_applicability_frame_sha256"] == app_binding["frame_sha256"]
    Q.verify_answer_bundle(legacy)
    Q.verify_answer_bundle(framed)
    with pytest.raises(ValueError, match="both applicability"):
        Q.prepare_answer_bundle(
            target_request,
            bound_target,
            applicability_request=app_request,
        )


def test_v333_review_consumes_only_the_pre_candidate_source_frame():
    _, _, _, app_binding, answer_bundle, answer, cites = source_fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    assert bundle["request"]["source_applicability_frame"] == app_binding["frame"]
    assert set(bundle["request"]["source_applicability_uncertainty_catalog"]) == {
        "a000",
        "a001",
    }
    response = review_reply(bundle, cites)
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert result["assessment"]["action"] == "retain_with_concerns"
    assert result["assessment"]["claim_layer"] == "conditional_route"
    assert result["assessment"]["claim_support"] == "yes"
    assert result["assessment"]["present_eligibility"] == "undetermined"
    assert result["assessment"]["source_applicability_uncertainty_ids"] == ["a000", "a001"]
    assert result["assessment"]["unestablished_source_applicability_uncertainty_ids"] == [
        "a000",
        "a001",
    ]


def test_v333_reviewer_cannot_change_layer_or_condition_inventory():
    _, _, _, _, answer_bundle, answer, cites = source_fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    response = review_reply(bundle, cites)
    response["applicability"]["claim_layer"] = "present_eligibility"
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"
    response = review_reply(bundle, cites)
    response["applicability"]["conditions"].pop("c001")
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


def test_v333_reviewer_cannot_reassign_source_uncertainty_identity():
    _, _, _, _, answer_bundle, answer, cites = source_fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    response = review_reply(bundle, cites)
    response["applicability"]["conditions"]["c000"]["uncertainty_id"] = "a001"
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid"


def test_v333_conditional_route_cannot_hide_present_eligibility_assessment():
    _, _, _, _, answer_bundle, answer, cites = source_fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    response = review_reply(bundle, cites, present_eligibility="not_claimed")
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid"
    assert "assess present eligibility separately" in result["error"]


def test_v333_categorical_support_cannot_coexist_with_answer_changing_unresolved_fact():
    _, _, _, _, answer_bundle, answer, cites = source_fixture(candidate_uncertainty=True)
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    response = review_reply(bundle, cites)
    assessment = response["uncertainty_effects"]["u000"]
    assessment["when_false"]["answer"] = "no"
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid"
    assert "categorical claim support" in result["error"]


def test_v333_reconsideration_and_confirmation_keep_exact_source_frame_and_ids():
    _, _, _, app_binding, answer_bundle, answer, cites = source_fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(answer), protocol=V.PROTOCOL_V333)
    response = review_reply(bundle, cites, claim_support="no")
    revision = V.prepare_revision_bundle(bundle, raw(response))
    assert revision["request"]["protocol"] == V.REVISION_PROTOCOL_V333
    assert revision["request"]["source_applicability_frame"] == app_binding["frame"]

    corrected = copy.deepcopy(answer)
    corrected["answer"] = "no"
    corrected["grounds"][2]["claim"] = "The exact conditional route proposition is not supported."
    confirmation = V.prepare_review_bundle(
        answer_bundle,
        raw(corrected),
        revision_bundle=revision,
    )
    assert confirmation["request"]["protocol"] == V.PROTOCOL_V333
    assert confirmation["request"]["source_applicability_frame"] == app_binding["frame"]
    assert set(confirmation["request"]["source_applicability_uncertainty_catalog"]) == {
        "a000",
        "a001",
    }
    V.verify_review_bundle(confirmation)


def test_v333_rejects_legacy_answer_bundle_without_pre_candidate_frame():
    target_request, bound_target, _, _, _, answer, _ = source_fixture()
    legacy_answer = Q.prepare_answer_bundle(target_request, bound_target)
    with pytest.raises(ValueError, match="bound to source qualification"):
        V.prepare_review_bundle(legacy_answer, raw(answer), protocol=V.PROTOCOL_V333)


@pytest.mark.parametrize("omit_defaults", [False, True])
def test_source_binding_replays_exact_noncanonical_first_bytes(omit_defaults):
    tr, target, request, binding, _, _, _ = source_fixture()
    payload = copy.deepcopy(binding["qualification"])
    if omit_defaults:
        for condition in payload["conditions"]:
            condition.pop("context_evidence_ids")
    first_bytes = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode()
    bound = A.validate_applicability_qualification(tr, target, request, first_bytes)
    assert bound["status"] == "valid"
    A.verify_applicability_binding(tr, target, request, bound)
    assert bytes.fromhex(bound["qualification_raw_hex"]) == first_bytes
    framed = Q.prepare_answer_bundle(
        tr, target, applicability_request=request, applicability_binding=bound
    )
    Q.verify_answer_bundle(framed)


def test_source_request_cannot_substitute_public_inputs_under_original_target_hashes():
    tr, target, request, binding, _, _, _ = source_fixture()
    public = copy.deepcopy(tr["public"])
    public["scenario"] = "The scheme is unregistered and the contribution does not qualify."
    other = T.prepare_target_request(public, protocol=tr["protocol"])
    changed = copy.deepcopy(request)
    for key in ("public", "public_sha256", "citation_catalog", "citation_catalog_sha256"):
        changed[key] = other[key]
    changed.pop("request_sha256")
    changed = A.legacy._seal(changed)
    with pytest.raises(ValueError, match="different frozen target"):
        A.validate_applicability_qualification(tr, target, changed, raw(binding["qualification"]))


def test_source_binding_rejects_changed_raw_response_bytes():
    tr, target, request, binding, _, _, _ = source_fixture()
    changed = copy.deepcopy(binding)
    changed["qualification_raw_hex"] = (raw(binding["qualification"]) + b"\n").hex()
    with pytest.raises(ValueError, match="binding changed"):
        A.verify_applicability_binding(tr, target, request, changed)
