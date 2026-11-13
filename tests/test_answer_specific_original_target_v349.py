"""V3.4.9 clear diagnostic semantics and blocker IDs."""

from test_answer_specific_original_target_v343 import raw
from test_answer_specific_original_target_v346 import prepare, review_reply
from test_answer_specific_original_target_v347 import _evidence, _mapped, _mapping
from test_answer_specific_original_target_v348 import negative_bundle, reply_for

from bench import answer_specific_original_target_v349 as P


def _upgrade_reply(request, reply, *, comparability="comparable"):
    old_truth = reply["literal_target_truth"]
    reply["literal_target_truth"] = {
        "value": old_truth["value"],
        "reason": old_truth["reason"],
        "evidence_ids": old_truth["evidence_ids"],
    }
    selected = {
        "conditional_route": "rule_existence",
        "rule_or_type": "rule_existence",
        "present_eligibility": "individual_applicability",
        "actual_outcome": "successful_outcome",
    }[request["claim_layer"]]
    reply["diagnostic_semantics"] = {
        "selected_diagnostic": selected,
        "comparability": comparability,
        "reason": "Assess semantic comparability separately from the two recorded values.",
        "evidence_ids": _evidence(request),
    }
    return reply


def test_equal_no_diagnostic_is_derived_without_model_authored_reversal():
    bundle, _, proposal, _ = prepare(answer="yes")
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request, decision="reject", truth="no")
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply["applicability"]["individual_applicability"] = "no"
    reply = _upgrade_reply(request, reply)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["diagnostics"]["mechanical_value_relation"] == "equal"
    assert any(x["blocker_id"] == "literal_target.candidate_mismatch" for x in result["blockers"])


def test_negated_or_non_equivalent_target_does_not_require_opposite_relation_field():
    bundle, proposal, _ = negative_bundle()
    request = P.prepare_review_request(bundle, proposal)
    reply = reply_for(request)
    reply["applicability"]["individual_applicability"] = "yes"
    reply = _upgrade_reply(request, reply, comparability="not_equivalent")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "retain"
    assert result["diagnostics"]["mechanical_value_relation"] == "not_comparable"


def test_comparable_opposite_values_are_diagnostic_not_a_blocker():
    bundle, proposal, _ = negative_bundle()
    request = P.prepare_review_request(bundle, proposal)
    reply = reply_for(request)
    reply["applicability"]["individual_applicability"] = "yes"
    reply = _upgrade_reply(request, reply, comparability="comparable")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "retain"
    assert result["diagnostics"]["mechanical_value_relation"] == "opposite"
    assert not any(x["blocker_id"].startswith("diagnostic.comparable_") for x in result["blockers"])


def test_unresolved_semantic_comparability_blocks_retain():
    bundle, _, proposal, _ = prepare()
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request)
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply = _upgrade_reply(request, reply, comparability="unresolved")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v349_gate_inconsistency"
    assert any(x["blocker_id"] == "diagnostic.comparability_unresolved" for x in result["blockers"])


def test_partial_compound_mapping_returns_specific_blocker_id():
    bundle, _, request0, reply = _mapped()
    request = P.prepare_review_request(bundle, _proposal_from_request(bundle, request0))
    # Rebuild reply against the V3.4.9 request; common facts/candidate are byte-equivalent.
    reply = review_reply(request, decision="reject")
    m = _mapping(
        ids=("a000",), status="partial", residual="Training-hours predicate remains unmapped."
    )
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply = _upgrade_reply(request, reply)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert any(x["blocker_id"] == "u000.compound_correspondence" for x in result["blockers"])


def _proposal_from_request(bundle, request):
    # The frozen proposal raw bytes are already bound into the request. Rebuild
    # through the repository's ordinary proposal validator rather than editing it.
    candidate = request["frozen_candidate"]
    return P.validate_proposal(bundle, request["lane_id"], raw(candidate))


def test_branch_materiality_returns_fact_specific_blocker_id():
    bundle, _, request0 = negative_bundle()
    proposal = _proposal_from_request(bundle, request0)
    request = P.prepare_review_request(bundle, proposal)
    reply = reply_for(request, decision="reject")
    reply["branch_materiality"]["a000"]["if_true"] = "could_change"
    reply = _upgrade_reply(request, reply)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert any(x["blocker_id"] == "a000.branch_materiality" for x in result["blockers"])


def test_unestablished_exception_activation_reports_fact_and_route_blockers():
    bundle, proposal, _ = negative_bundle()
    request = P.prepare_review_request(bundle, proposal)
    reply = reply_for(request, decision="reject")
    reply["fact_assessments"]["a002"]["status"] = "unknown"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a002"]["status"] = (
        "no_reported_activation"
    )
    reply = _upgrade_reply(request, reply)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    blocker_ids = {x["blocker_id"] for x in result["blockers"]}
    assert "a002.materiality" in blocker_ids
    assert "negative_branch.unestablished" in blocker_ids


def test_counterfactual_change_blocks_despite_generic_invariant_label():
    bundle, proposal, _ = negative_bundle()
    request = P.prepare_review_request(bundle, proposal)
    reply = reply_for(request, decision="reject")
    reply["fact_assessments"]["a000"]["effect"] = "answer_invariant"
    reply["branch_materiality"]["a000"]["if_false"] = "could_change"
    result = P.validate_review(bundle, request, raw(_upgrade_reply(request, reply)))
    assert result["status"] == "valid", result
    assert any(x["blocker_id"] == "a000.branch_materiality" for x in result["blockers"])


def test_retain_with_native_blocker_is_gate_inconsistency_not_schema_error():
    bundle, _, request0, _ = _mapped()
    proposal = _proposal_from_request(bundle, request0)
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request, decision="retain")
    m = _mapping(ids=("a000",), status="partial", residual="One conjunct remains unmapped.")
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply = _upgrade_reply(request, reply)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v349_gate_inconsistency"
    assert any(x["kind"] == "gate_inconsistency" for x in result["blockers"])


def test_missing_diagnostic_semantics_is_schema_error_with_structured_blocker():
    bundle, _, proposal, _ = prepare()
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request)
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    old_truth = reply["literal_target_truth"]
    reply["literal_target_truth"] = {
        "value": old_truth["value"],
        "reason": old_truth["reason"],
        "evidence_ids": old_truth["evidence_ids"],
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v349_schema_invalid"
    assert result["blockers"][0]["blocker_id"] == "schema.response"


def test_response_schema_no_longer_requests_aligned_reversed_relation():
    bundle, _, proposal, _ = prepare()
    request = P.prepare_review_request(bundle, proposal)
    truth_def = request["response_schema"]["$defs"]["LiteralTargetTruthAssessment"]
    assert "relation_to_selected_diagnostic" not in truth_def["properties"]
    assert "diagnostic_semantics" in request["response_schema"]["properties"]


def test_v348_protocol_remains_distinct():
    from bench import answer_specific_original_target_v348 as old

    assert P.REVIEW_PROTOCOL != old.REVIEW_PROTOCOL
