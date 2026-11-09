"""P1 answer-specific proposal controls; no model calls."""

import copy
import json

import pytest

from bench import answer_specific_review as review

PUBLIC = {
    "id": "answer-specific-control",
    "policy_text": "Members may reserve the room unless suspended. Suspended members may not reserve.",
    "question": "May I reserve the room?",
    "scenario": "I am a member and I am not suspended.",
}


def request(public=None):
    return review.prepare_proposal(public or PUBLIC, source_snapshot_identity="snapshot-v1")


def cite(req, source):
    return next(entry["citation_id"] for entry in req["citation_catalog"] if entry["source"] == source)


def proposal(req, *, answer="yes"):
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The questioner is permitted to reserve the room in the stated scenario.",
            "mode": "permission" if answer != "abstain" else "unresolved",
            "scope": "The questioner, this room, and the stated current scenario.",
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "A non-suspended member may reserve the room.",
                "evidence_ids": [cite(req, "policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": "The scenario says the questioner is a member and not suspended.",
                "evidence_ids": [cite(req, "scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1] if answer != "abstain" else [],
        "rationale": "The stated route applies and the stated exception does not.",
        "uncertainties": [],
    }


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "field",
    ["gold", "expected_answer", "prior_score", "evaluator_reason", "reference_answer", "extra"],
)
def test_t01_public_inputs_reject_labels_and_unknown_fields(field):
    with pytest.raises(ValueError):
        review.prepare_proposal({**PUBLIC, field: "yes"})


def test_t02_short_handles_are_catalog_bound_not_global_identity():
    local = request()
    foreign = request({**PUBLIC, "id": "other-case"})
    assert cite(local, "policy_text") == cite(foreign, "policy_text")
    assert local["citation_catalog_sha256"] != foreign["citation_catalog_sha256"]
    # The semantic parser accepts only handles from the local catalog; external
    # request/capture identity must therefore use the catalog/request digests.
    result = review.validate_proposal(local, raw(proposal(local)))
    assert result["status"] == "valid"
    review.verify_proposal_binding(local, result)
    foreign_result = review.validate_proposal(foreign, raw(proposal(foreign)))
    with pytest.raises(ValueError, match="different request"):
        review.verify_proposal_binding(local, foreign_result)


@pytest.mark.parametrize("field", ["public", "question_scenario_sha256", "citation_catalog"])
def test_t03_resealed_request_substitution_fails_exact_reconstruction(field):
    req = request()
    forged = copy.deepcopy(req)
    if field == "public":
        forged["public"]["scenario"] += " Changed."
    elif field == "question_scenario_sha256":
        forged[field] = "0" * 64
    else:
        forged[field][0]["quote"] += " changed"
    forged["request_sha256"] = review.digest(
        {key: value for key, value in forged.items() if key != "request_sha256"}
    )
    with pytest.raises(ValueError, match="reconstruction"):
        review.verify_proposal_request(forged)


@pytest.mark.parametrize("kind", ["duplicate_index", "invalid_index", "unknown_citation"])
def test_t04_invalid_support_or_citations_are_typed_operational_failures(kind):
    req = request()
    value = proposal(req)
    if kind == "duplicate_index":
        value["decisive_ground_indices"] = [0, 0]
    elif kind == "invalid_index":
        value["decisive_ground_indices"] = [99]
    else:
        value["grounds"][0]["evidence_ids"] = ["c999"]
    result = review.validate_proposal(req, raw(value))
    assert result["status"] == "invalid"
    assert result["operational_reason"].startswith("proposal_")


def test_t05_policy_conclusion_cannot_be_labeled_as_observed_scenario_fact():
    req = request()
    value = proposal(req)
    value["grounds"][1] = {
        "kind": "observed_fact",
        "claim": "Policy conclusion mislabeled as a scenario fact.",
        "evidence_ids": [cite(req, "policy_text")],
    }
    result = review.validate_proposal(req, raw(value))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "proposal_citation_invalid"


def test_t06_no_native_target_inventory_or_certificate_is_needed():
    req = request()
    assert req["semantic_target"] is None
    assert "inventory" not in req and "certificate" not in req and "native" not in req
    result = review.validate_proposal(req, raw(proposal(req)))
    assert result["status"] == "valid"
    assert [g["component_id"] for g in result["proposal"]["grounds"]] == ["g000", "g001"]


def test_t07_strict_raw_json_has_no_transport_repair():
    req = request()
    good = raw(proposal(req))
    assert review.validate_proposal(req, good)["status"] == "valid"
    assert review.validate_proposal(req, good + b"\\n")["status"] == "invalid"
    assert review.validate_proposal(req, good + b"{}")["status"] == "invalid"


def bound(req, *, answer="yes", uncertainties=None, extra_ground=False):
    value = proposal(req, answer=answer)
    if extra_ground:
        value["grounds"].append(
            {
                "kind": "source_rule",
                "claim": "An intentionally unused broad rule.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        )
    if uncertainties is not None:
        value["uncertainties"] = uncertainties
    result = review.validate_proposal(req, raw(value))
    assert result["status"] == "valid", result
    return result


def supported_judgment(req, *, findings=(), concerns=(), scope):
    finding_ids = [item["finding_id"] for item in findings if scope in item["scopes"]]
    concern_ids = [item["concern_id"] for item in concerns if scope in item["scopes"]]
    return {
        "status": "defective" if finding_ids else "unresolved" if concern_ids else "supported",
        "reason": "Synthetic answer-specific review fixture.",
        "evidence_ids": [cite(req, "policy_text")],
        "finding_ids": finding_ids,
        "concern_ids": concern_ids,
    }


def challenge_reply(challenge_req, *, findings=(), concerns=(), uncertainty_effects=None, counterexamples=()):
    proposal_value = challenge_req["frozen_proposal"]
    assessments = []
    effects = uncertainty_effects or {}
    for item in proposal_value["uncertainties"]:
        assessments.append(
            {
                "uncertainty_id": item["uncertainty_id"],
                "effect": effects.get(item["uncertainty_id"], "cannot_change_answer"),
                "reason": "Synthetic assessment of whether the recorded uncertainty changes this answer.",
                "evidence_ids": item["evidence_ids"],
            }
        )
    return {
        "target_alignment": supported_judgment(
            challenge_req, findings=findings, concerns=concerns, scope="target_alignment"
        ),
        "scenario_derivation": supported_judgment(
            challenge_req, findings=findings, concerns=concerns, scope="scenario_derivation"
        ),
        "included_commitment_fidelity": supported_judgment(
            challenge_req,
            findings=findings,
            concerns=concerns,
            scope="included_commitment_fidelity",
        ),
        "findings": list(findings),
        "concerns": list(concerns),
        "uncertainty_assessments": assessments,
        "counterexamples": list(counterexamples),
        "native_binding_assessments": [],
    }


def validated_challenge(req, proposal_result, **kwargs):
    challenge_req = review.prepare_challenge(req, proposal_result)
    result = review.validate_challenge(challenge_req, raw(challenge_reply(challenge_req, **kwargs)))
    assert result["status"] == "valid", result
    return challenge_req, result


def finding(component_id, *, scopes, finding_id="f1"):
    return {
        "finding_id": finding_id,
        "affected_component_ids": [component_id],
        "scopes": list(scopes),
        "encoded_claim": "The proposed component claims too much.",
        "source_supported_relation": "The source relation is narrower.",
        "mismatch": "The component omits a source guard or exception.",
        "reason": "Synthetic demonstrated source mismatch.",
        "evidence_ids": ["c001"],
    }


def concern(component_id, *, scopes, concern_id="uconcern"):
    return {
        "concern_id": concern_id,
        "affected_component_ids": [component_id],
        "scopes": list(scopes),
        "obligation": "A necessary answer-sensitive premise remains unsupported.",
        "reason": "Synthetic unresolved obligation.",
        "evidence_ids": ["c001"],
    }


def with_request_evidence(req, item):
    result = copy.deepcopy(item)
    result["evidence_ids"] = [cite(req, "policy_text")]
    return result


def test_t08_supported_yes_route_is_retained():
    req = request()
    p = bound(req, answer="yes")
    _, c = validated_challenge(req, p)
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes" and decision["primary_reason"] == "retained"


def test_t09_supported_no_from_violated_necessity_is_retained():
    req = request()
    p = bound(req, answer="no")
    _, c = validated_challenge(req, p)
    assert review.reduce_answer(p, c)["empirical_answer"] == "no"


def test_t10_no_sufficient_route_cannot_be_upgraded_from_satisfied_necessity():
    req = request()
    p = bound(req)
    issue = with_request_evidence(req, concern("g000", scopes=("scenario_derivation",)))
    _, c = validated_challenge(req, p, concerns=[issue])
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "answer_material_uncertainty"


def test_t11_unused_overbroad_rule_can_survive_empirically_but_not_formally():
    req = request()
    p = bound(req, extra_ground=True)
    issue = with_request_evidence(
        req, finding("g002", scopes=("included_commitment_fidelity",))
    )
    _, c = validated_challenge(req, p, findings=[issue])
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["included_commitment_fidelity"] == "defective"
    assert not decision["formal_evidence_qualified"]


def test_t12_exception_affecting_decisive_rule_withholds():
    req = request()
    p = bound(req)
    issue = with_request_evidence(
        req,
        finding(
            "g000", scopes=("scenario_derivation", "included_commitment_fidelity")
        ),
    )
    _, c = validated_challenge(req, p, findings=[issue])
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "answer_defect"


def test_t13_missing_premise_may_remain_unresolved_without_counterexample():
    req = request()
    p = bound(req)
    issue = with_request_evidence(req, concern("g001", scopes=("scenario_derivation",)))
    _, c = validated_challenge(req, p, concerns=[issue])
    assert c["challenge"]["counterexamples"] == []
    assert review.reduce_answer(p, c)["primary_reason"] == "answer_material_uncertainty"


def test_t14_unspecified_fact_that_may_reverse_answer_withholds():
    req = request()
    uncertainty = {
        "kind": "missing_fact",
        "description": "Whether a source exception applies is unspecified.",
        "affected_ground_indices": [0],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    _, c = validated_challenge(req, p, uncertainty_effects={"u000": "may_change_answer"})
    assert review.reduce_answer(p, c)["primary_reason"] == "answer_material_uncertainty"


def test_t15_immaterial_unspecified_fact_can_retain_answer():
    req = request()
    uncertainty = {
        "kind": "missing_fact",
        "description": "A stated but irrelevant administrative detail is unspecified.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    _, c = validated_challenge(req, p, uncertainty_effects={"u000": "cannot_change_answer"})
    assert review.reduce_answer(p, c)["empirical_answer"] == "yes"


def test_t16_available_route_cannot_silently_become_actual_approval():
    req = request()
    p = bound(req)
    issue = with_request_evidence(req, concern("target", scopes=("target_alignment",)))
    _, c = validated_challenge(req, p, concerns=[issue])
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "target_mismatch"


def test_t17_opposite_polarity_is_not_automatically_substituted():
    req = request()
    p = bound(req, answer="yes")
    issue = with_request_evidence(
        req,
        finding(
            "g000", scopes=("scenario_derivation", "included_commitment_fidelity")
        ),
    )
    counterexample = {
        "finding_ids": ["f1"],
        "affected_component_ids": ["g000"],
        "evidence_ids": [cite(req, "policy_text")],
        "completion": "A source-compatible exception applies.",
        "opposite_result_reason": "Under the same target this completion yields NO.",
        "executable_receipt_id": None,
    }
    _, c = validated_challenge(req, p, findings=[issue], counterexamples=[counterexample])
    decision = review.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["proposed_answer"] == "yes"


def test_t40_unlinked_answer_relevant_counterexample_rejects_review():
    req = request()
    p = bound(req)
    challenge_req = review.prepare_challenge(req, p)
    value = challenge_reply(challenge_req)
    value["counterexamples"] = [
        {
            "finding_ids": ["missing-finding"],
            "affected_component_ids": ["g000"],
            "evidence_ids": [cite(req, "policy_text")],
            "completion": "An allegedly compatible exception applies.",
            "opposite_result_reason": "Would reverse the answer.",
            "executable_receipt_id": None,
        }
    ]
    result = review.validate_challenge(challenge_req, raw(value))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "review_consistency_invalid"


def reviewed_native(answer):
    from app.translation import source_case_proof as cases
    from test_source_case_proof import reviewed_setup

    from bench import source_case_observation_bridge as bridge

    context, envelope, effect_review = reviewed_setup()
    facts = (
        {"active": True, "guests": 1, "available": True}
        if answer == "yes"
        else {"available": False}
    )
    proof = cases.prove_reviewed_case(
        context, envelope, facts, raw_effect_review=effect_review
    )
    decision = bridge.qualify_reviewed_structured_case(
        context,
        envelope,
        proof,
        cases.native.canonical_bytes(facts),
        case_id="answer-native-" + answer,
        quantifier="individual",
        raw_effect_review=effect_review,
    )
    attachment = {
        "type": review.NATIVE_REVIEWED_SOURCE_CASE,
        "context": context,
        "envelope": envelope,
        "proof": proof,
        "decision": decision,
        "raw_effect_review": effect_review,
    }
    return attachment, decision


def v5_noncategorical_native():
    from app.translation import source_frontend_scoped as native
    from app.translation import source_primitive_preservation_v5 as v5
    from test_source_measurement_binding import typed_context
    from test_source_primitive_preservation_v5 import age_roles, cited_adjudication, combined_reply

    from bench import source_primitive_preservation_observation_v5 as observation

    context = typed_context()
    role_binding = age_roles(context)
    raw_review = combined_reply(context, role_binding)
    source_finding = v5._review(context, role_binding, raw_review, None)[3][0]
    adjudications = {
        source_finding.finding_id: cited_adjudication(source_finding, "cannot_weaken_bound")
    }
    kwargs = {
        "role_binding": role_binding,
        "raw_review": raw_review,
        "source_adjudications": adjudications,
    }
    proof = v5.prove_case(context, {"age": 12}, **kwargs)
    decision = observation.qualify_structured_case(
        context,
        proof,
        native.canonical_bytes({"age": 12}),
        case_id="answer-native-v5",
        quantifier="individual",
        **kwargs,
    )
    assert decision["answer"] == "abstain"
    return {
        "type": review.NATIVE_PRIMITIVE_V5,
        "context": context,
        "role_binding": role_binding,
        "proof": proof,
        "decision": decision,
        "raw_review": raw_review,
        "source_adjudications": adjudications,
    }, decision


def native_request(answer):
    attachment, decision = reviewed_native(answer)
    req = review.prepare_proposal(
        decision["public"],
        semantic_target=decision["observation_target"],
        source_snapshot_identity="native-snapshot",
    )
    return req, attachment, decision


def challenge_with_native(req, p, native, *, assessment_status="supported"):
    challenge_req = review.prepare_challenge(req, p, native_evidence=native)
    value = challenge_reply(challenge_req)
    value["native_binding_assessments"] = [
        {
            "bridge_component_id": item["bridge_component_id"],
            "status": assessment_status,
            "reason": "Synthetic assessment of the explicit native bridge.",
            "evidence_ids": [cite(req, "policy_text")],
        }
        for item in challenge_req["native_bridge_catalog"]
        if item.get("requires_review", True)
    ]
    result = review.validate_challenge(challenge_req, raw(value))
    assert result["status"] == "valid", result
    return challenge_req, result


def test_t18_absent_native_evidence_does_not_block_empirical_review():
    req = request()
    p = bound(req)
    _, c = validated_challenge(req, p)
    decision = review.reduce_answer(p, c, native_evidence=None)
    assert decision["empirical_answer"] == "yes"
    assert decision["native_status"] == "absent"
    assert not decision["formal_evidence_qualified"]


def test_t19_corrupted_recognized_native_proof_is_integrity_failure_not_absence():
    req, attachment, _ = native_request("yes")
    p = bound(req)
    broken = dict(attachment)
    broken["decision"] = copy.deepcopy(attachment["decision"])
    broken["decision"]["sha256"] = "0" * 64
    native = review.adapt_native_evidence(req, broken)
    assert native["status"] == "integrity_failed"
    _, c = validated_challenge(req, p)
    decision = review.reduce_answer(p, c, native_evidence=native)
    assert decision["primary_reason"] == "integrity_failure"
    assert decision["native_status"] == "integrity_failed"


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_t20_reviewed_source_native_yes_and_no_replay(answer):
    req, attachment, _ = native_request(answer)
    native = review.adapt_native_evidence(req, attachment)
    assert native["status"] == "replayed"
    assert native["native_answer"] == answer
    assert native["same_target"] and native["formal_authority"]
    assert native["bridge_ready"]


def test_t21_primitive_v5_noncategorical_replay_neither_grants_yes_nor_refutes_empirical_yes():
    attachment, decision = v5_noncategorical_native()
    req = review.prepare_proposal(
        decision["public"],
        semantic_target=decision["observation_target"],
        source_snapshot_identity="v5-snapshot",
    )
    native = review.adapt_native_evidence(req, attachment)
    assert native["status"] == "replayed" and native["native_answer"] is None
    p = bound(req, answer="yes")
    _, c = challenge_with_native(req, p, native)
    decision_record = review.reduce_answer(p, c, native_evidence=native)
    assert decision_record["empirical_answer"] == "yes"
    assert not decision_record["formal_evidence_qualified"]


def test_t22_same_target_replayed_native_polarity_conflict_withholds():
    req, attachment, _ = native_request("no")
    native = review.adapt_native_evidence(req, attachment)
    p = bound(req, answer="yes")
    _, c = challenge_with_native(req, p, native)
    decision = review.reduce_answer(p, c, native_evidence=native)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "native_conflict"


def test_t23_english_scenario_without_observation_or_target_bridge_never_formally_qualifies():
    _, attachment, native_decision = native_request("yes")
    english_public = dict(
        native_decision["public"],
        scenario="I satisfy the relevant conditions, but this is ordinary English rather than native JSON.",
    )
    req = review.prepare_proposal(english_public, source_snapshot_identity="english-snapshot")
    native = review.adapt_native_evidence(req, attachment)
    assert native["status"] == "replayed"
    assert not native["same_target"] and not native["bridge_ready"]
    p = bound(req, answer="yes")
    _, c = challenge_with_native(req, p, native)
    result = review.reduce_answer(p, c, native_evidence=native)
    assert result["empirical_answer"] == "yes"
    assert not result["formal_evidence_qualified"]


def test_t24_legacy_protocol_constants_remain_unchanged():
    from bench import source_fidelity_review_v3 as v3
    from bench import source_fidelity_review_v4 as v4
    from app.translation import source_primitive_preservation_v5 as v5

    assert v3.PROTOCOL == "source-fidelity-retrospective-review-v3"
    assert v4.PROTOCOL == "source-fidelity-retrospective-review-v4"
    assert v5.REVIEW_PROTOCOL == "source-primitive-preservation-review-v5"


def synthetic_native(*, empirical_component="g000"):
    bridge = {
        "bridge_component_id": "nb-observation-synthetic",
        "kind": "observation",
        "requires_review": True,
        "bridge_state": "supplied",
        "empirical_component_ids": [empirical_component],
    }
    view = {
        "status": "replayed",
        "kind": "synthetic-test-only",
        "native_protocol": "synthetic-native-v1",
        "native_answer": "yes",
        "evidence_identity": "e" * 64,
        "formal_authority": True,
        "same_target": True,
        "target_bridge_candidate": True,
        "bridge_ready": True,
        "bridge_catalog": [bridge],
    }
    return {**view, "formal_scope": "synthetic", "request_view": copy.deepcopy(view)}


def test_t41_native_binding_coverage_and_adverse_decisive_binding():
    req = request()
    p = bound(req)
    native = synthetic_native()
    challenge_req = review.prepare_challenge(req, p, native_evidence=native)

    missing = challenge_reply(challenge_req)
    assert review.validate_challenge(challenge_req, raw(missing))["status"] == "invalid"

    foreign = challenge_reply(challenge_req)
    foreign["native_binding_assessments"] = [
        {
            "bridge_component_id": "foreign",
            "status": "supported",
            "reason": "Foreign bridge should be rejected.",
            "evidence_ids": [cite(req, "policy_text")],
        }
    ]
    assert review.validate_challenge(challenge_req, raw(foreign))["status"] == "invalid"

    duplicate = challenge_reply(challenge_req)
    item = {
        "bridge_component_id": "nb-observation-synthetic",
        "status": "supported",
        "reason": "Duplicate coverage is invalid.",
        "evidence_ids": [cite(req, "policy_text")],
    }
    duplicate["native_binding_assessments"] = [item, item]
    assert review.validate_challenge(challenge_req, raw(duplicate))["status"] == "invalid"

    adverse = challenge_reply(challenge_req)
    adverse["native_binding_assessments"] = [
        {
            "bridge_component_id": "nb-observation-synthetic",
            "status": "defective",
            "reason": "The English observation does not support the native value.",
            "evidence_ids": [cite(req, "scenario")],
        }
    ]
    validated = review.validate_challenge(challenge_req, raw(adverse))
    assert validated["status"] == "valid"
    decision = review.reduce_answer(p, validated, native_evidence=native)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "answer_defect"
