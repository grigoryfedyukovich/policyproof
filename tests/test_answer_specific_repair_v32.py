"""Bounded local repair, independent release, lineage and first-response controls."""

import copy

import pytest
from test_answer_specific_challenge_v32 import (
    atom,
    challenge,
    cite,
    completion_issue,
    parents,
    raw,
    span,
)

from bench import answer_specific_challenge_v32 as C
from bench import answer_specific_counterexample_v32 as F
from bench import answer_specific_repair_run_v32 as run
from bench import answer_specific_repair_v32 as P
from bench import answer_specific_review_v3 as R


def repair_parents(*, target_defect=True, extra_ground=False):
    public = {
        "id": "synthetic-allowance-local-defect",
        "policy_text": "Relief can be claimed above the annual allowance. A separate charge may apply.",
        "question": "Can I claim pension relief?",
        "scenario": "I made eligible pension contributions.",
    }
    req = R.prepare_proposal(public)
    value = {
        "answer": "yes",
        "interpretation": {
            "yes_means": "I can claim pension relief on these contributions.",
            "answer_mode": "eligibility",
            "quantifier": "individual",
            "time": "The stated contribution period",
            "scope": "The questioner's contributions",
            "explicit_conditions": ["Contributions stay within the annual allowance."]
            if target_defect
            else [],
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Relief requires staying within the annual allowance.",
                "evidence_ids": [cite(req, "policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": public["scenario"],
                "evidence_ids": [cite(req, "scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "Synthetic defective claim with a local allowance condition.",
        "uncertainties": [],
    }
    if extra_ground:
        value["grounds"].append(
            {
                "kind": "source_rule",
                "claim": "An unused additional unsupported assertion.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        )
    target = {k: v for k, v in value["interpretation"].items() if k != "evidence_ids"}
    target.update(explicit_conditions=[], question_evidence_ids=[cite(req, "question")])
    policy = F.freeze_policy(public, {"target": target})
    p = R.validate_proposal(req, raw(value))
    creq = C.prepare_challenge(req, p, policy)
    issue = {
        "issue_id": "allowance_defect",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": (["target", "g000"] if target_defect else ["g000"]),
        "reason": "The allowance is being treated as a relief eligibility condition despite the supplied text.",
        "evidence_ids": [cite(req, "policy_text")],
    }
    c = challenge(creq, [issue])
    assert c["status"] == "valid", c
    return req, p, creq, c


def bundle(**kwargs):
    return P.prepare_repair_bundle(*repair_parents(**kwargs))


def repair_reply(b):
    return {
        "disposition": "repair",
        "ground_repairs": [
            {
                "component_id": "g000",
                "claim": "Relief can be claimed above the allowance; a separate charge may apply.",
                "evidence_ids": [cite(b["request"], "policy_text")],
            }
        ],
        "remove_conditions": b["request"]["removable_conditions"],
        "rationale": "The allowance charge does not turn the allowance into a relief eligibility condition.",
        "explanation": "Correct only the local condition and its cited ground.",
    }


def candidate(b):
    result = P.validate_repair_candidate(b, raw(repair_reply(b)))
    assert result["status"] == "valid", result
    return result


def successful_review(b, c):
    v = P.prepare_validation_bundle(b, c)
    result = P.validate_repair_review(b, c, v, raw({"issues": [], "uncertainty_assessments": {}}))
    assert result["status"] == "valid", result
    return v, result


def test_allowance_condition_is_repaired_without_discarding_the_answer():
    b = bundle()
    original = copy.deepcopy(b)
    c = candidate(b)
    v, result = successful_review(b, c)
    final = P.reduce_repair(b, c, v, result)
    assert final["final_answer"] == "yes" and final["repaired"]
    assert final["primary_reason"] == "repaired_and_independently_validated"
    assert final["final_proposal"]["interpretation"]["explicit_conditions"] == []
    assert (
        final["final_proposal"]["grounds"][1]
        == b["request"]["frozen_original_proposal"]["grounds"][1]
    )
    assert final["initial_first_pass_preserved"] and final["denominator_preserved"]
    assert b == original
    assert not final["semantic_truth_verified"] and final["publication_authority"] == "none"


def compound_condition_bundle():
    req, original, creq, result = repair_parents()
    public = {
        **req["public"],
        "policy_text": req["public"]["policy_text"]
        + " Relief also requires staying within the earnings limit.",
    }
    req = R.prepare_proposal(public)
    wire = copy.deepcopy(original["proposal"])
    wire["grounds"] = [{k: v for k, v in g.items() if k != "component_id"} for g in wire["grounds"]]
    wire["interpretation"]["explicit_conditions"] = [
        "Contributions stay within earnings and annual allowance limits."
    ]
    bound = R.validate_proposal(req, raw(wire))
    assert bound["status"] == "valid"
    spec = copy.deepcopy(creq["policy_contract"]["spec"])
    spec["target"]["explicit_conditions"] = ["Contributions stay within earnings limits."]
    contract = F.freeze_policy(public, spec)
    creq = C.prepare_challenge(req, bound, contract)
    result = challenge(creq, result["wire_challenge"]["issues"])
    assert result["status"] == "valid"
    return P.prepare_repair_bundle(req, bound, creq, result)


def test_compound_condition_repair_preserves_the_legitimate_earnings_limit():
    b = compound_condition_bundle()
    reply = repair_reply(b)
    old, new = next(iter(b["request"]["allowed_condition_replacements"].items()))
    reply["condition_repairs"] = [{"original_condition": old, "replacement_condition": new}]
    c = P.validate_repair_candidate(b, raw(reply))
    assert c["status"] == "valid", c
    assert c["candidate"]["interpretation"]["explicit_conditions"] == [new]
    validation, result = successful_review(b, c)
    assert P.reduce_repair(b, c, validation, result)["final_answer"] == "yes"


@pytest.mark.parametrize("edit", ["remove_both", "weaken_earnings", "omit_replacement"])
def test_compound_condition_cannot_be_deleted_or_weakened_arbitrarily(edit):
    b = compound_condition_bundle()
    reply = repair_reply(b)
    old, new = next(iter(b["request"]["allowed_condition_replacements"].items()))
    if edit == "remove_both":
        reply["remove_conditions"] = [old]
    elif edit == "weaken_earnings":
        reply["condition_repairs"] = [
            {"original_condition": old, "replacement_condition": "Any contribution qualifies."}
        ]
    c = P.validate_repair_candidate(b, raw(reply))
    assert c["status"] == "invalid", (edit, new)


def test_a_corrected_candidate_alone_never_releases_the_answer():
    b = bundle()
    c = candidate(b)
    result = P.reduce_repair(b, c)
    assert result["final_answer"] == "abstain"
    assert result["primary_reason"] == "repair_validation_missing"
    assert result["result_status"] == "operational"


def test_independent_reviewer_sees_only_the_corrected_claim_not_repair_hints():
    b = bundle()
    c = candidate(b)
    v = P.prepare_validation_bundle(b, c)
    req = v["request"]
    assert req["frozen_proposal"] == c["candidate"]
    for key in (
        "defect_issues",
        "wire_reply",
        "parent",
        "removable_conditions",
        "frozen_original_proposal",
    ):
        assert key not in req
    assert req["proposal_raw_sha256"] == c["raw_sha256"]
    assert req["proposal_raw_sha256"] != b["parent"]["proposal_result"]["raw_sha256"]


def test_local_ground_only_defect_does_not_require_editing_the_target():
    b = bundle(target_defect=False)
    c = candidate(b)
    assert (
        c["candidate"]["interpretation"]
        == b["request"]["frozen_original_proposal"]["interpretation"]
    )
    v, result = successful_review(b, c)
    assert P.reduce_repair(b, c, v, result)["repaired"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("answer", "no"),
        ("answer_mode", "route_exists"),
        ("yes_means", "A weaker claim."),
        ("scope", "Some other person"),
        ("observations", []),
        ("uncertainties", []),
    ],
)
def test_repair_wire_cannot_flip_polarity_change_target_or_erase_unknowns(field, value):
    b = bundle()
    reply = repair_reply(b)
    reply[field] = value
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"


@pytest.mark.parametrize("component", ["g001", "g999", "target"])
def test_observed_facts_and_unidentified_components_are_not_editable(component):
    b = bundle()
    reply = repair_reply(b)
    reply["ground_repairs"][0]["component_id"] = component
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"


def test_unauthorized_condition_removal_and_unrepaired_condition_are_rejected():
    b = bundle()
    reply = repair_reply(b)
    reply["remove_conditions"] = ["An invented condition."]
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"
    reply["remove_conditions"] = []
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"


def test_rule_repair_cannot_cite_case_observations_as_policy():
    b = bundle()
    reply = repair_reply(b)
    reply["ground_repairs"][0]["evidence_ids"] = [cite(b["request"], "scenario")]
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"


def test_repair_noop_duplicates_and_empty_edit_are_rejected():
    b = bundle(target_defect=False)
    reply = repair_reply(b)
    orig = b["request"]["frozen_original_proposal"]["grounds"][0]
    reply["ground_repairs"] = [{k: v for k, v in orig.items() if k != "kind"}]
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"
    reply = repair_reply(b)
    reply["ground_repairs"].append(copy.deepcopy(reply["ground_repairs"][0]))
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"
    reply["ground_repairs"] = []
    assert P.validate_repair_candidate(b, raw(reply))["status"] == "invalid"


def test_source_supported_abstention_is_terminal_not_a_collection_failure():
    b = bundle()
    c = P.validate_repair_candidate(
        b,
        raw(
            {
                "disposition": "abstain",
                "explanation": "No supported local correction is available.",
            }
        ),
    )
    assert c["status"] == "valid"
    final = P.reduce_repair(b, c)
    assert final["primary_reason"] == "repair_abstained" and final["result_status"] == "semantic"
    with pytest.raises(ValueError, match="valid repaired"):
        P.prepare_validation_bundle(b, c)


def test_genuine_source_gap_cannot_be_treated_as_local_repair():
    req, p, cr, c = repair_parents()
    wire = copy.deepcopy(c["wire_challenge"])
    issue = completion_issue(cr, [], ["unused"])
    issue["materiality"] = {
        "effect": "decisive_source_gap",
        "reason": "Missing the decisive policy rule.",
        "unsupported_step": "A distinct mandatory eligibility premise is unsupported.",
        "evidence_ids": [cite(cr, "policy_text")],
    }
    wire["issues"].append(issue)
    c = C.validate_challenge(cr, raw(wire))
    assert c["status"] == "valid", c
    with pytest.raises(ValueError, match="substantive hard blocker"):
        P.prepare_repair_bundle(req, p, cr, c)


def test_nonlocal_actual_outcome_to_possibility_change_is_rejected_before_repair():
    req, p, cr, c = repair_parents()
    spec = copy.deepcopy(cr["policy_contract"]["spec"])
    spec["target"]["answer_mode"] = "route_exists"
    contract = F.freeze_policy(req["public"], spec)
    cr = C.prepare_challenge(req, p, contract)
    c = C.validate_challenge(cr, raw(c["wire_challenge"]))
    with pytest.raises(ValueError, match="nonlocal target"):
        P.prepare_repair_bundle(req, p, cr, c)


def test_defect_in_observed_fact_is_not_licensed_for_rewrite():
    req, p, cr, c = repair_parents(target_defect=False)
    wire = copy.deepcopy(c["wire_challenge"])
    wire["issues"][0]["affected_component_ids"] = ["g001"]
    c = C.validate_challenge(cr, raw(wire))
    with pytest.raises(ValueError, match="must not edit observations"):
        P.prepare_repair_bundle(req, p, cr, c)


def test_fresh_review_can_reject_the_repaired_derivation():
    b = bundle()
    c = candidate(b)
    v = P.prepare_validation_bundle(b, c)
    issue = {
        "issue_id": "remaining_defect",
        "severity": "defect",
        "kind": "derivation_error",
        "affected_component_ids": ["g000"],
        "reason": "The correction does not establish the fixed claim.",
        "evidence_ids": [cite(v["request"], "policy_text")],
    }
    result = P.validate_repair_review(
        b, c, v, raw({"issues": [issue], "uncertainty_assessments": {}})
    )
    final = P.reduce_repair(b, c, v, result)
    assert final["final_answer"] == "abstain" and final["primary_reason"] == "repair_not_validated"
    assert final["final_proposal"] is None


def test_even_a_remaining_nondecisive_defect_prevents_release_of_a_repaired_text():
    b = bundle(extra_ground=True)
    c = candidate(b)
    v = P.prepare_validation_bundle(b, c)
    issue = {
        "issue_id": "unused_defect",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": ["g002"],
        "reason": "The unused assertion is still wrong.",
        "evidence_ids": [cite(v["request"], "policy_text")],
    }
    result = P.validate_repair_review(
        b, c, v, raw({"issues": [issue], "uncertainty_assessments": {}})
    )
    final = P.reduce_repair(b, c, v, result)
    assert final["validation_decision"]["empirical_answer"] == "yes"
    assert not final["repaired"] and final["primary_reason"] == "repair_not_validated"


def test_invalid_fresh_review_is_operational_withholding():
    b = bundle()
    c = candidate(b)
    v = P.prepare_validation_bundle(b, c)
    bad = P.validate_repair_review(b, c, v, b"not json")
    final = P.reduce_repair(b, c, v, bad)
    assert final["primary_reason"] == "repair_validation_invalid"
    assert final["result_status"] == "operational"


def test_candidate_validation_and_parent_lineage_are_not_interchangeable():
    b = bundle()
    c = candidate(b)
    forged = copy.deepcopy(c)
    forged["candidate"]["answer"] = "no"
    with pytest.raises(ValueError, match="payload changed"):
        P.prepare_validation_bundle(b, forged)
    forged = copy.deepcopy(c)
    forged["repair_bundle_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="different local repair"):
        P.prepare_validation_bundle(b, forged)
    v, result = successful_review(b, c)
    forged = copy.deepcopy(result)
    forged["proposal_raw_sha256"] = b["parent"]["proposal_result"]["raw_sha256"]
    with pytest.raises(ValueError, match="different V3.2"):
        P.reduce_repair(b, c, v, forged)
    forged = copy.deepcopy(v)
    forged["candidate_raw_sha256"] = "1" * 64
    with pytest.raises(ValueError, match="lineage changed"):
        P.reduce_repair(b, c, forged, result)


def test_resealed_repair_scope_cannot_authorize_observation_edits():
    b = bundle()
    b["request"]["allowed_ground_ids"].append("g001")
    b = P._sealed({k: v for k, v in b.items() if k != "sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        P.validate_repair_candidate(b, raw(repair_reply(b)))


def start_run(tmp_path):
    b = bundle()
    root = tmp_path / "repair-run"
    run.initialize(root, b, requested_model="synthetic-no-model-dispatch")
    return root, b


def test_two_slot_run_freezes_first_responses_and_replays_identically(tmp_path):
    root, b = start_run(tmp_path)
    req = run.reserve_call(root, "repair", job_id="repair-job")
    assert req == b["request"]
    run.capture_first_response(root, "repair", job_id="repair-job", raw_bytes=raw(repair_reply(b)))
    validation_req = run.reserve_call(root, "validation", job_id="independent-review-job")
    assert "defect_issues" not in validation_req
    run.capture_first_response(
        root,
        "validation",
        job_id="independent-review-job",
        raw_bytes=raw({"issues": [], "uncertainty_assessments": {}}),
    )
    final = run.finalize(root)
    assert final["repaired"] and final["reserved_calls"] == final["returned_calls"] == 2
    assert final["transport_failures"] == 0 and final["missing_responses"] == 0
    assert run.finalize(root) == final
    with pytest.raises(ValueError, match="closed"):
        run.reserve_call(root, "repair", job_id="retry")


def test_repair_slot_cannot_be_retried_or_resampled_after_invalid_output(tmp_path):
    root, _ = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="first")
    with pytest.raises(FileExistsError):
        run.reserve_call(root, "repair", job_id="second")
    run.capture_first_response(root, "repair", job_id="first", raw_bytes=b"malformed")
    with pytest.raises(ValueError, match="already frozen"):
        run.capture_first_response(root, "repair", job_id="first", raw_bytes=b"{}")
    assert run.prepare_validation(root) is None
    final = run.finalize(root)
    assert final["final_answer"] == "abstain" and final["primary_reason"] == "repair_invalid"
    assert final["reserved_calls"] == final["returned_calls"] == 1


def test_transport_failure_consumes_slot_without_counting_as_semantic_abstention(tmp_path):
    root, _ = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="timeout-job")
    run.capture_first_response(
        root, "repair", job_id="timeout-job", raw_bytes=None, failure_reason="timeout"
    )
    with pytest.raises(ValueError, match="already frozen"):
        run.capture_first_response(root, "repair", job_id="timeout-job", raw_bytes=b"{}")
    final = run.finalize(root)
    assert final["transport_failures"] == 1 and final["returned_calls"] == 0
    assert final["reserved_calls"] == 1 and final["result_status"] == "operational"


def test_missing_validation_or_third_stage_cannot_release_candidate(tmp_path):
    root, b = start_run(tmp_path)
    with pytest.raises(ValueError, match="third"):
        run.reserve_call(root, "repair_again", job_id="bad")
    with pytest.raises(ValueError, match="no valid corrected"):
        run.reserve_call(root, "validation", job_id="early")
    run.reserve_call(root, "repair", job_id="r")
    run.capture_first_response(root, "repair", job_id="r", raw_bytes=raw(repair_reply(b)))
    run.reserve_call(root, "validation", job_id="v")
    final = run.finalize(root)
    assert final["final_answer"] == "abstain" and final["missing_responses"] == 1
    assert final["primary_reason"] == "repair_validation_missing"


def test_raw_byte_tampering_is_detected_not_revalidated_as_a_new_response(tmp_path):
    root, b = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="r")
    run.capture_first_response(root, "repair", job_id="r", raw_bytes=raw(repair_reply(b)))
    path = root / "repair" / "raw.bin"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="bytes changed"):
        run.prepare_validation(root)


def test_failed_recovery_does_not_create_a_second_repair_opportunity(tmp_path):
    root, _ = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="r")
    run.capture_first_response(
        root,
        "repair",
        job_id="r",
        raw_bytes=raw({"disposition": "abstain", "explanation": "Missing source remains missing."}),
    )
    assert run.prepare_validation(root) is None
    final = run.finalize(root)
    assert final["primary_reason"] == "repair_abstained" and final["result_status"] == "semantic"
    with pytest.raises(ValueError, match="closed"):
        run.prepare_validation(root)


def test_a_real_counterexample_is_not_cleared_by_a_simultaneous_local_defect():
    req, p, cr = parents()
    completion = completion_issue(cr, [atom("incorporated", True)], ["contractual_obligation"])
    defect = {
        "issue_id": "local_defect",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": ["g000"],
        "reason": "A separately identified local claim defect.",
        "evidence_ids": [cite(cr, "policy_text")],
    }
    c = challenge(cr, [completion, defect])
    assert c["completion_admission"]["i1"]["status"] == "admitted"
    with pytest.raises(ValueError, match="substantive hard blocker"):
        P.prepare_repair_bundle(req, p, cr, c)


def test_validation_job_identity_cannot_reuse_the_repair_job(tmp_path):
    root, b = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="same-job")
    run.capture_first_response(root, "repair", job_id="same-job", raw_bytes=raw(repair_reply(b)))
    with pytest.raises(ValueError, match="already been used"):
        run.reserve_call(root, "validation", job_id="same-job")


def test_validation_request_tampering_is_detected_even_with_resealed_outer_metadata(tmp_path):
    import json

    root, b = start_run(tmp_path)
    run.reserve_call(root, "repair", job_id="r")
    run.capture_first_response(root, "repair", job_id="r", raw_bytes=raw(repair_reply(b)))
    run.reserve_call(root, "validation", job_id="v")
    run.capture_first_response(
        root, "validation", job_id="v", raw_bytes=raw({"issues": [], "uncertainty_assessments": {}})
    )
    path = root / "validation" / "request.json"
    value = json.loads(path.read_bytes())
    value["frozen_proposal"]["answer"] = "no"
    path.write_bytes(raw(value))
    with pytest.raises(ValueError, match="request changed"):
        run.finalize(root)


def test_disconnected_derived_cycle_cannot_hide_an_inconsistent_policy_world():
    req, p, cr = parents()
    spec = copy.deepcopy(cr["policy_contract"]["spec"])
    spec["derived_facts"] = [{"fact_id": "d", "description": "An unrelated derived predicate."}]
    for sign in (False, True):
        spec["rules"].append(
            {
                "rule_id": "cycle_" + str(sign),
                "premises": [atom("d", sign)],
                "conclusion": atom("d", not sign),
                "policy_spans": [span(cr["public"], "policy_text")],
            }
        )
    contract = F.freeze_policy(req["public"], spec)
    cr = C.prepare_challenge(req, p, contract)
    issue = completion_issue(cr, [atom("incorporated", True)], ["contractual_obligation"])
    result = challenge(cr, [issue])
    assert result["completion_admission"]["i1"]["reason"] == "incomplete_or_foreign_derived_model"
    for value in (False, True):
        issue["materiality"]["defeating_completion"]["derived_values"] = [atom("d", value)]
        result = challenge(cr, [issue])
        assert (
            result["completion_admission"]["i1"]["reason"] == "derived_model_violates_frozen_policy"
        )
        assert C.reduce_answer(p, result, request=cr)["empirical_answer"] == "no"


def test_residual_derived_model_is_checked_but_cannot_be_used_as_a_proof_premise():
    req, p, cr = parents()
    spec = copy.deepcopy(cr["policy_contract"]["spec"])
    spec["derived_facts"] = [
        {"fact_id": "d", "description": "An unrelated open derived predicate."}
    ]
    contract = F.freeze_policy(req["public"], spec)
    cr = C.prepare_challenge(req, p, contract)
    issue = completion_issue(cr, [atom("incorporated", True)], ["contractual_obligation"])
    issue["materiality"]["defeating_completion"]["derived_values"] = [atom("d", False)]
    result = challenge(cr, [issue])
    assert result["completion_admission"]["i1"]["total_boolean_model_checked"]
    # The same declared model value cannot bootstrap an unsupported derivation.
    spec["rules"][0]["premises"].append(atom("d", True))
    cr = C.prepare_challenge(req, p, F.freeze_policy(req["public"], spec))
    issue["materiality"]["defeating_completion"]["derived_values"] = [atom("d", True)]
    result = challenge(cr, [issue])
    assert (
        result["completion_admission"]["i1"]["reason"] == "unsupported_or_out_of_order_derivation"
    )
