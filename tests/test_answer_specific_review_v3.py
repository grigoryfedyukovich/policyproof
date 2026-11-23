"""V3 answer-material review controls; no model calls."""

import copy
import json

from jsonschema import Draft202012Validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_review_v3 as R
from bench.answer_specific_prediction_recovery import V3ChallengeInputs, _validated_answer

PUBLIC = {
    "id": "review-v3-control",
    "policy_text": "Members may reserve the room unless suspended. Suspended members may not reserve.",
    "question": "May I reserve the room?",
    "scenario": "I am a member and I am not suspended.",
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(req, source):
    return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)


def proposal_value(req, *, answer="yes", uncertainties=None, extra_ground=False):
    grounds = [
        {
            "kind": "source_rule",
            "claim": "A non-suspended member may reserve the room.",
            "evidence_ids": [cite(req, "policy_text")],
        },
        {
            "kind": "observed_fact",
            "claim": "The questioner is a member and is not suspended.",
            "evidence_ids": [cite(req, "scenario")],
        },
    ]
    if extra_ground:
        grounds.append(
            {
                "kind": "source_rule",
                "claim": "An intentionally unused broad rule.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        )
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The questioner is permitted to reserve this room now.",
            "answer_mode": "permission" if answer != "abstain" else "permission",
            "quantifier": "individual",
            "time": "The current stated scenario.",
            "scope": "The questioner and this room.",
            "explicit_conditions": [],
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": grounds,
        "decisive_ground_indices": [0, 1] if answer != "abstain" else [],
        "rationale": "The stated route applies and the exception is absent.",
        "uncertainties": list(uncertainties or []),
    }


def bound(req, **kwargs):
    result = R.validate_proposal(req, raw(proposal_value(req, **kwargs)))
    assert result["status"] == "valid", result
    return result


def blocker(challenge_req, source_id, affected, *, effect="cannot_change_claim"):
    value = {
        "blocker_id": "b000",
        "source_id": source_id,
        "affected_component_ids": list(affected),
        "claim": challenge_req["claim_frame"],
        "effect": effect,
        "reason": "Synthetic claim-materiality assessment.",
        "evidence_ids": [cite(challenge_req, "policy_text")],
        "unsupported_step": None,
        "defeating_completion": None,
    }
    if effect == "decisive_source_gap":
        value["unsupported_step"] = "The decisive permission premise lacks source support."
    if effect == "defeating_completion":
        value["defeating_completion"] = {
            "fixed_claim": challenge_req["claim_frame"],
            "preserved_reported_fact_component_ids": challenge_req["reported_fact_component_ids"],
            "additional_assumptions": ["A source-compatible exception applies."],
            "opposite_result_reason": "The same fixed claim would then be false.",
            "evidence_ids": [cite(challenge_req, "policy_text")],
        }
    return value


def issue(req, component, *, issue_id="i1", severity="concern", kind="missing_support"):
    return {
        "issue_id": issue_id,
        "severity": severity,
        "kind": kind,
        "affected_component_ids": [component],
        "reason": "Synthetic atomic review issue.",
        "evidence_ids": [cite(req, "policy_text")],
    }


def challenge(req, proposal_result, *, issues=(), blockers=()):
    request = R.prepare_challenge(req, proposal_result)
    value = {"issues": list(issues), "blocker_assessments": list(blockers)}
    result = R.validate_challenge(request, raw(value))
    return request, result


def test_supported_binary_answer_is_retained():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    _, c = challenge(req, p)
    assert c["status"] == "valid"
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["primary_reason"] == "retained"


def test_duplicate_raw_polarity_cannot_pass_proposal_validation():
    req = R.prepare_proposal(PUBLIC)
    ambiguous = b'{"answer":"no",' + raw(proposal_value(req))[1:]
    result = R.validate_proposal(req, ambiguous)
    assert result["status"] == "invalid"
    assert result["error"] == "duplicate JSON key"


def test_duplicate_review_keys_cannot_retain_a_binary():
    req = R.prepare_proposal(PUBLIC)
    proposal = bound(req)
    challenger = R.prepare_challenge(req, proposal)
    ambiguous = b'{"issues":false,"issues":[],"blocker_assessments":[]}'
    review = R.validate_challenge(challenger, ambiguous)
    assert review["status"] == "invalid"
    assert review["error"] == "duplicate JSON key"
    assert R.reduce_answer(proposal, review)["primary_reason"] == "review_invalid"


def test_review_response_no_longer_authors_aggregate_judgments_or_reverse_links():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    properties = challenge_req["response_schema"]["properties"]
    assert set(properties) == {"issues", "blocker_assessments"}
    assert "target_alignment" not in properties
    assert "scenario_derivation" not in properties
    assert "included_commitment_fidelity" not in properties


def test_unclaimed_unknown_remains_visible_without_defeating_answer():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_fact",
        "description": "An unrelated administrative fact is unspecified.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
    _, c = challenge(req, p, blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["unknown_blocker_ids"] == ["b000"]


def test_unknown_target_meaning_is_not_treated_like_irrelevant_unknown():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "target_meaning",
        "description": "The literal target meaning is unresolved.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "question")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
    _, c = challenge(req, p, blockers=[b])
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "target_unresolved"


def test_decisive_source_gap_blocks_without_fabricated_opposite_world():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_source",
        "description": "The decisive permission rule may be incomplete.",
        "affected_ground_indices": [0],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="decisive_source_gap")
    _, c = challenge(req, p, blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["primary_reason"] == "decisive_source_gap"
    assert decision["empirical_answer"] == "abstain"


def test_derived_components_use_the_frozen_uncertainty_identity():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_fact",
        "description": "An unclaimed later event is unknown.",
        "affected_ground_indices": [0],
        "evidence_ids": [cite(req, "policy_text")],
    }
    parent_raw = raw(proposal_value(req, uncertainties=[uncertainty]))
    parent_wire = raw(req)
    receipt = io._capture_receipt(io._digest(parent_wire), parent_raw)
    p = R.validate_proposal(req, parent_raw)
    legacy = R.prepare_challenge(req, p)
    request = V3ChallengeInputs(parent_wire, parent_raw, receipt, R.DERIVED_COMPONENTS_PROTOCOL).prepare()
    assert request["component_catalog"] == legacy["component_catalog"]
    assert request["proposal_raw_sha256"] == legacy["proposal_raw_sha256"]
    assert "affected_component_ids" not in request["response_schema"]["$defs"]["BlockerAssessment"]["properties"]
    entry = blocker(request, "u000", ["g000"])
    value = {"blocker_assessments": [entry]}
    assert R.validate_challenge(legacy, raw(value))["status"] == "invalid"
    assert R.validate_challenge(request, raw(value))["status"] == "invalid"
    del entry["affected_component_ids"]
    wire = raw(request)
    reply = raw(value)
    assert _validated_answer(request, reply, io._capture_receipt(io._digest(wire), reply), wire) == "challenge-v3"
    result = R.validate_challenge(request, reply)
    assert result["status"] == "valid", result
    assert result["challenge"]["blocker_assessments"][0]["affected_component_ids"] == ["u000"]
    assert R.reduce_answer(p, result)["empirical_answer"] == "yes"
    entry["source_id"] = "g000"
    assert R.validate_challenge(request, raw(value))["status"] == "invalid"


def test_original_scope_check_withholds_a_narrowed_claim_even_if_it_is_supported():
    public = {
        **PUBLIC,
        "policy_text": "Everyone may submit a reservation request. Only members who paid a bond may reserve.",
        "scenario": "I am a member. Whether I paid the bond is unknown.",
    }
    request = R.prepare_proposal(public)
    candidate = proposal_value(request)
    candidate["interpretation"]["yes_means"] = "The questioner may submit a reservation request."
    candidate["interpretation"]["answer_mode"] = "permission_to_apply"
    candidate["grounds"][0]["claim"] = "Everyone may submit a reservation request."
    candidate["grounds"][1]["claim"] = "The questioner is a member."
    parent_raw = raw(candidate)
    wire = raw(request)
    receipt = io._capture_receipt(io._digest(wire), parent_raw)
    challenge_req = V3ChallengeInputs(wire, parent_raw, receipt, R.ORIGINAL_SCOPE_PROTOCOL).prepare()
    parent = R.validate_proposal(request, parent_raw)
    value = {
        "scope_check": {
            "original_target": "Whether the member may reserve the room now.",
            "decision": "narrowed",
            "reason": "The answer establishes permission to submit only.",
            "evidence_ids": [cite(challenge_req, "question"), cite(challenge_req, "policy_text")],
            "scope_difference": "The reservation itself depends on the unreported bond payment.",
        },
    }
    packet = raw(challenge_req)
    reply = raw(value)
    assert _validated_answer(challenge_req, reply, io._capture_receipt(io._digest(packet), reply), packet) == "challenge-v3"
    checked = R.validate_challenge(challenge_req, reply)
    decision = R.reduce_answer(parent, checked)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "original_scope_narrowed"
    value["scope_check"]["evidence_ids"] = [cite(challenge_req, "question")]
    assert R.validate_challenge(challenge_req, raw(value))["status"] == "invalid"
    assert R.validate_challenge(challenge_req, b"{}")["status"] == "invalid"


def test_original_scope_alignment_preserves_a_supported_answer():
    request = R.prepare_proposal(PUBLIC)
    parent = bound(request)
    challenge_req = R.prepare_challenge(request, parent, protocol=R.ORIGINAL_SCOPE_PROTOCOL)
    value = {
        "scope_check": {
            "original_target": "Whether the questioner may reserve the room now.",
            "decision": "aligned",
            "reason": "The proposal keeps the original permission and time.",
            "evidence_ids": [cite(challenge_req, "question")],
            "scope_difference": None,
        }
    }
    checked = R.validate_challenge(challenge_req, raw(value))
    assert R.reduce_answer(parent, checked)["empirical_answer"] == "yes"
    value["scope_check"]["decision"] = "unresolved"
    assert R.validate_challenge(challenge_req, raw(value))["status"] == "invalid"


def modal_review(*, answer="yes", modality="possibility"):
    public = {
        **PUBLIC,
        "policy_text": "The board may sanction an operator who opens without a permit.",
        "question": "Could I be sanctioned for opening without a permit?",
        "scenario": "I opened without a permit.",
    } if modality == "possibility" else PUBLIC
    request = R.prepare_proposal(public)
    candidate = proposal_value(request, answer=answer)
    if modality == "possibility":
        candidate["interpretation"]["yes_means"] = "The board could sanction the questioner."
        candidate["grounds"][0]["claim"] = public["policy_text"]
        candidate["grounds"][1]["claim"] = public["scenario"]
        candidate["rationale"] = "The reported opening meets the stated condition for possible sanctions."
    parent = R.validate_proposal(request, raw(candidate))
    challenge_req = R.prepare_challenge(request, parent, protocol=R.MODALITY_PROTOCOL)
    scope = {
        "original_target": public["question"],
        "decision": "aligned",
        "reason": "The answer uses the question's modality.",
        "evidence_ids": [cite(challenge_req, "question")],
        "scope_difference": None,
        "modality": modality,
    }
    return parent, challenge_req, scope


def nest_assessment(req, concern, effect):
    assessment = blocker(req, concern["issue_id"], [], effect=effect)
    del assessment["affected_component_ids"]
    del assessment["source_id"]
    concern["blocker_assessment"] = assessment
    return assessment


def test_modal_positive_possibility_requires_more_than_one_favorable_completion():
    parent, req, scope = modal_review()
    concern = issue(req, "g000")
    assessment = nest_assessment(req, concern, "defeating_completion")
    assessment["defeating_completion"]["additional_assumptions"] = ["The board elects to take no action."]
    assessment["defeating_completion"]["opposite_result_reason"] = "There is no sanction in this instance."
    value = {"scope_check": scope, "issues": [concern]}
    schema = Draft202012Validator(req["response_schema"])
    assert not schema.is_valid(value)
    invalid = R.validate_challenge(req, raw(value))
    assert invalid["status"] == "invalid"
    assert "one completion" in invalid["error"]

    concern["reason"] = "The board's choice remains open, and the rule establishes the possibility."
    nest_assessment(req, concern, "cannot_change_claim")
    packet = raw(req)
    reply = raw(value)
    assert _validated_answer(req, reply, io._capture_receipt(io._digest(packet), reply), packet) == "challenge-v3"
    result = R.validate_challenge(req, reply)
    assert result["challenge"]["blocker_assessments"][0]["source_id"] == concern["issue_id"]
    assert R.reduce_answer(parent, result)["empirical_answer"] == "yes"

    gap = nest_assessment(req, concern, "decisive_source_gap")
    gap["evidence_ids"] = [cite(req, "question")]
    assert "must cite the policy" in R.validate_challenge(req, raw(value))["error"]


def test_modal_negative_possibility_can_be_defeated_by_one_source_supported_witness():
    parent, req, scope = modal_review(answer="no")
    concern = issue(req, "g000")
    assessment = nest_assessment(req, concern, "defeating_completion")
    completion = assessment["defeating_completion"]
    completion["additional_assumptions"] = ["The board exercises its cited sanction authority."]
    completion["opposite_result_reason"] = "The operator could then be sanctioned."
    value = {"scope_check": scope, "issues": [concern]}
    assert Draft202012Validator(req["response_schema"]).is_valid(value)
    result = R.validate_challenge(req, raw(value))
    assert R.reduce_answer(parent, result)["primary_reason"] == "answer_material_counterexample"


def test_modal_wire_prevents_incoherent_targets_and_assessment_attachments():
    _, req, scope = modal_review(modality="other")
    validator = Draft202012Validator(req["response_schema"])
    defect = issue(req, "g000", kind="derivation_error", severity="defect")
    assessment = nest_assessment(req, defect, "decisive_source_gap")
    concern = issue(req, "g000")
    floating = {**assessment, "source_id": concern["issue_id"]}
    for fields in (
        {"issues": [issue(req, "target")]},
        {"issues": [issue(req, "g000", kind="target_meaning")]},
        {"issues": [defect]},
        {"issues": [concern], "blocker_assessments": [floating]},
    ):
        value = {"scope_check": scope, **fields}
        assert not validator.is_valid(value)
        assert R.validate_challenge(req, raw(value))["status"] == "invalid"


def test_derived_components_preserve_defeating_evidence_and_severity_validation():
    public = {
        **PUBLIC,
        "policy_text": "A member may reserve the room only after paying the bond.",
        "scenario": "I am a member.",
    }
    req = R.prepare_proposal(public)
    candidate = proposal_value(req)
    candidate["grounds"][0]["claim"] = "Members may reserve after paying the bond."
    candidate["grounds"][1]["claim"] = "The questioner is a member."
    candidate["rationale"] = "Membership permits the reservation."
    p = R.validate_proposal(req, raw(candidate))
    request = R.prepare_challenge(req, p, protocol=R.DERIVED_COMPONENTS_PROTOCOL)
    i = issue(request, "g000")
    i["reason"] = "Membership alone does not establish that the bond was paid."
    b = blocker(request, i["issue_id"], [], effect="defeating_completion")
    b["defeating_completion"]["additional_assumptions"] = ["The questioner has never paid the bond."]
    b["defeating_completion"]["opposite_result_reason"] = "An unpaid member may not reserve."
    del b["affected_component_ids"]
    value = {"issues": [i], "blocker_assessments": [b]}
    result = R.validate_challenge(request, raw(value))
    assert result["status"] == "valid", result
    assert R.reduce_answer(p, result)["primary_reason"] == "answer_material_counterexample"
    b["defeating_completion"]["preserved_reported_fact_component_ids"] = []
    assert R.validate_challenge(request, raw(value))["status"] == "invalid"

    rules = request["response_schema"]["$defs"]["AtomicIssue"]["allOf"]
    pairs = {
        rule["if"]["properties"]["kind"]["const"]: rule["then"]["properties"]["severity"]["const"]
        for rule in rules
    }
    assert pairs == {"missing_support": "concern", "derivation_error": "defect"}
    for kind, invalid_severity in (("missing_support", "defect"), ("derivation_error", "concern")):
        invalid = issue(request, "g000", kind=kind, severity=invalid_severity)
        assert R.validate_challenge(request, raw({"issues": [invalid]}))["status"] == "invalid"


def test_concrete_defeating_completion_preserves_target_and_reported_facts():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["primary_reason"] == "answer_material_counterexample"


def test_narrowed_defeating_completion_is_rejected():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    b["defeating_completion"]["fixed_claim"]["answer_mode"] = "route_exists"
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "invalid"


def test_completion_that_drops_a_reported_fact_is_rejected():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    b["defeating_completion"]["preserved_reported_fact_component_ids"] = []
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "invalid"


def test_blocker_cannot_change_mode_quantifier_time_scope_or_conditions():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_fact",
        "description": "An irrelevant detail is unknown.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    for field, value in (
        ("answer_mode", "approved_outcome"),
        ("quantifier", "all"),
        ("time", "A later time."),
        ("scope", "A broader population."),
        ("explicit_conditions", ["A new condition."]),
    ):
        b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
        b["claim"] = copy.deepcopy(challenge_req["claim_frame"])
        b["claim"][field] = value
        _, c = challenge(req, p, blockers=[b])
        assert c["status"] == "invalid", field


def test_unused_defective_commitment_does_not_veto_independent_answer():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req, extra_ground=True)
    i = issue(
        R.prepare_challenge(req, p),
        "g002",
        severity="defect",
        kind="source_mismatch",
    )
    _, c = challenge(req, p, issues=[i])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["included_commitment_fidelity"] == "defective"


def test_answer_sensitive_unknown_concern_is_not_a_global_unknown_veto():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="unknown")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["scenario_derivation"] == "unresolved"
    assert decision["empirical_answer"] == "yes"
    assert decision["unknown_blocker_ids"] == ["b000"]


def test_target_concern_still_withholds_and_must_be_explicitly_target_typed():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "target", kind="target_meaning")
    b = blocker(challenge_req, "i1", ["target"], effect="unknown")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert R.reduce_answer(p, c)["primary_reason"] == "target_unresolved"

    bad = issue(challenge_req, "target", kind="source_mismatch")
    b = blocker(challenge_req, "i1", ["target"], effect="unknown")
    _, invalid = challenge(req, p, issues=[bad], blockers=[b])
    assert invalid["status"] == "invalid"


def test_review_for_another_first_response_cannot_retain_this_answer():
    req = R.prepare_proposal(PUBLIC)
    first = bound(req)
    second = bound(req, extra_ground=True)
    _, review = challenge(req, first)
    decision = R.reduce_answer(second, review)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "review_parent_mismatch"


def test_review_for_another_public_request_cannot_retain_this_answer():
    req = R.prepare_proposal(PUBLIC)
    first = bound(req)
    _, review = challenge(req, first)
    other = R.prepare_proposal({**PUBLIC, "id": "different-case"})
    decision = R.reduce_answer(bound(other), review)
    assert decision["primary_reason"] == "review_parent_mismatch"


def test_issue_cannot_reuse_a_component_identity_as_its_blocker_source():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    i = issue(R.prepare_challenge(req, p), "g000", issue_id="g000")
    _, review = challenge(req, p, issues=[i])
    assert review["status"] == "invalid"
    assert "collides" in review["error"]
