"""V3.4.3 original-target lane, bounded scheduling and layered applicability controls."""

import copy
import json

import pytest

from bench import answer_specific_applicability_qualification_v333 as A
from bench import answer_specific_interpretation_v34 as I
from bench import answer_specific_original_target_v343 as P
from bench import answer_specific_reference_v3 as R


def raw(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def citations(request, source):
    return [row["citation_id"] for row in request["citation_catalog"] if row["source"] == source]


def freeze(public, *, mode="permission_to_apply"):
    request = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    target = {
        "target": {
            "yes_means": "The exact original question has a supported affirmative answer.",
            "answer_mode": mode,
            "quantifier": "individual",
            "time": "For the described situation.",
            "scope": "The complete original literal question.",
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "source_justification": "Freeze the complete original literal target before interpretation.",
        "policy_evidence_ids": citations(request, "policy_text"),
        "limitations": [],
    }
    bound = R.validate_target_qualification(request, raw(target))
    assert bound["status"] == "valid", bound
    return request, bound


def missing(request, description):
    return {
        "description": description,
        "effect": "unresolved",
        "reason": "The source author records the fact without deciding answer polarity.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
    }


def reading(request, *, fit, scope, mode="permission_to_apply", missing_facts=()):
    return {
        "fit": fit,
        "proposition": {
            "yes_means": scope,
            "answer_mode": mode,
            "quantifier": "individual",
            "time": "For the described situation.",
            "scope": scope,
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "interpretation_reason": "This is a plausible question reading.",
        "interpretation_evidence_ids": citations(request, "question"),
        "missing_facts": list(missing_facts),
        "support_status": "unresolved" if missing_facts else "definite",
        "support_reason": "Record source resolvability without supplying answer polarity.",
        "support_evidence_ids": citations(request, "policy_text") + citations(request, "question"),
    }


def bind_interpretation(request, bound, rows, *, ambiguous=True):
    req = I.prepare_interpretation_request(request, bound, protocol=I.PROTOCOL_V341)
    payload = {
        "preference_status": "ambiguous_no_unique_preference" if ambiguous else "unique_preference",
        "preference_reason": "The wording permits several contextual readings." if ambiguous else "One reading is preferred.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": rows,
    }
    binding = I.validate_interpretation_qualification(request, bound, req, raw(payload))
    assert binding["status"] == "valid", binding
    return req, binding


def bind_applicability(request, bound, *, layer="present_eligibility", conditions=()):
    req = A.prepare_applicability_request(request, bound)
    payload = {
        "claim_layer": layer,
        "conditions": [
            {
                "description": description,
                "policy_evidence_ids": citations(request, "policy_text"),
                "context_evidence_ids": citations(request, "scenario"),
            }
            for description in conditions
        ],
        "rationale": "Qualify the exact original target before any answer candidate exists.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "question"),
    }
    binding = A.validate_applicability_qualification(request, bound, req, raw(payload))
    assert binding["status"] == "valid", binding
    return req, binding


def answer_payload(request, answer="yes", *, uncertainty=None):
    policy = citations(request, "policy_text")
    context = citations(request, "scenario") or citations(request, "question")
    if answer == "abstain":
        return {
            "answer": "abstain",
            "grounds": [],
            "decisive_ground_indices": [],
            "rationale": "The exact lane remains unresolved.",
            "uncertainties": [],
        }
    result = {
        "answer": answer,
        "grounds": [
            {"kind": "source_rule", "claim": "The cited source rule governs this lane.", "evidence_ids": policy},
            {"kind": "observed_fact", "claim": "The scenario fixes the reported context.", "evidence_ids": context},
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "The source and reported facts determine the exact lane.",
        "uncertainties": [],
    }
    if uncertainty is not None:
        result["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": uncertainty,
                "evidence_ids": citations(request, "question"),
                "affected_ground_indices": [0],
            }
        ]
    return result


def review_payload(
    review_request,
    *,
    decision="retain",
    exact="yes",
    individual="yes",
    outcome="not_required",
    default_fact_status="established_true",
    default_fact_effect="answer_invariant",
):
    policy = citations(review_request, "policy_text")
    context = citations(review_request, "question") + citations(review_request, "scenario")
    layer = review_request["claim_layer"]
    rule = "not_required"
    if layer in {"conditional_route", "rule_or_type"}:
        rule = exact
    elif layer == "present_eligibility":
        individual = exact
    else:
        outcome = exact
    answer = review_request["frozen_candidate"]["answer"]
    return {
        "decision": decision,
        "decisive_rule": {"status": "supported", "reason": "The decisive rule is source-supported.", "evidence_ids": policy},
        "reported_facts": {"status": "supported", "reason": "The reported facts are source-grounded.", "evidence_ids": context},
        "scope_interpretation": {"status": "supported", "reason": "The candidate preserves the exact lane scope.", "evidence_ids": context},
        "applicability": {
            "claim_layer": layer,
            "rule_existence": rule,
            "individual_applicability": individual,
            "successful_outcome": outcome,
            "reason": "Keep rule existence, present applicability and successful outcome separate.",
            "evidence_ids": policy + context,
        },
        "fact_assessments": {
            item["fact_id"]: {
                "status": default_fact_status,
                "effect": default_fact_effect,
                "reason": "Assess this code-owned fact independently of candidate omission.",
                "evidence_ids": policy + context,
            }
            for item in review_request["fact_catalog"]
        },
        "alternative_bases": {
            "status": "covered" if answer == "no" else "not_applicable",
            "reason": "Relevant alternatives within the exact scope were checked." if answer == "no" else "Not required for this affirmative candidate.",
            "evidence_ids": policy,
        },
        "summary": "Independent layered review of the exact frozen candidate.",
    }


def make_bundle(*, max_proposals=3, layer="present_eligibility", count=2, exact_reading=False):
    request, bound = freeze(
        {
            "id": "v343-original-target",
            "policy_text": "A person may use Route A if Condition X holds. Later approval is separate.",
            "question": "Can this person use Route A?",
            "scenario": "Condition X may be unstated.",
        }
    )
    rows = []
    for index in range(count):
        rows.append(
            reading(
                request,
                fit="plausible_alternative",
                scope=f"Scoped interpretation {index}.",
                mode="permission_to_apply" if index % 2 == 0 else "approved_outcome",
                missing_facts=(missing(request, f"Missing fact {index}."),) if index == 0 else (),
            )
        )
    if exact_reading:
        rows[0]["proposition"] = copy.deepcopy(bound["target"])
    interp_request, interp_binding = bind_interpretation(request, bound, rows)
    app_request, app_binding = bind_applicability(
        request, bound, layer=layer, conditions=("Condition X holds for this person.",)
    )
    bundle = P.prepare_proposal_bundle(
        request,
        bound,
        interp_request,
        interp_binding,
        app_request,
        app_binding,
        max_proposals=max_proposals,
    )
    return bundle


def validate_and_review(bundle, lane_id, *, answer="yes", review=None):
    proposal = P.validate_proposal(bundle, lane_id, raw(answer_payload(bundle["requests"][lane_id], answer)))
    assert proposal["status"] == "valid", proposal
    request = P.prepare_review_request(bundle, proposal)
    payload = review or review_payload(request, exact=answer)
    result = P.validate_review(bundle, request, raw(payload))
    return proposal, request, result


def test_original_target_lane_is_reserved_even_when_preference_is_ambiguous():
    bundle = make_bundle(count=2)
    assert list(bundle["requests"])[0] == P.ORIGINAL_LANE_ID
    request = bundle["requests"][P.ORIGINAL_LANE_ID]
    assert request["lane_kind"] == "original_target"
    assert request["lane_literal_target"] == bundle["bound_target"]["target"]
    assert bundle["interpretation_binding"]["frame"]["preferred_reading_id"] is None


def test_overflow_schedules_original_first_and_preserves_unscheduled_readings():
    bundle = make_bundle(max_proposals=3, count=4)
    assert list(bundle["requests"]) == ["original", "r000", "r001"]
    assert [row["reading_id"] for row in bundle["unscheduled_readings"]] == ["r002", "r003"]
    assert all(row["reason"] == "proposal_budget_exhausted" for row in bundle["unscheduled_readings"])
    proposals = {}
    reviews = {}
    for lane_id in bundle["requests"]:
        proposal, request, result = validate_and_review(bundle, lane_id)
        assert result["status"] == "valid", result
        proposals[lane_id] = proposal
        reviews[lane_id] = (request, result)
    resolved = P.resolve_lanes(bundle, proposals, reviews)
    assert resolved["original_target_primary"]["answer"] == "yes"
    assert resolved["capacity_limited_reading_count"] == 2
    assert resolved["operational_failure_count"] == 0


def test_exact_original_reading_is_deduplicated_not_double_dispatched():
    bundle = make_bundle(max_proposals=3, count=2, exact_reading=True)
    assert "r000" not in bundle["requests"]
    assert bundle["covered_by_original_target"][0]["reading_id"] == "r000"


def test_general_route_can_retain_with_unknown_individual_applicability_when_only_procedure_changes():
    bundle = make_bundle(layer="conditional_route", count=2)
    proposal = P.validate_proposal(bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes")))
    request = P.prepare_review_request(bundle, proposal)
    reply = review_payload(request, exact="yes", individual="undetermined")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "procedure_only"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "yes"


def test_individual_permission_cannot_retain_when_applicability_is_undetermined_and_answer_material():
    bundle = make_bundle(layer="present_eligibility", count=2)
    proposal = P.validate_proposal(bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes")))
    request = P.prepare_review_request(bundle, proposal)
    reply = review_payload(request, decision="retain", exact="undetermined")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "answer_changes"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "exact-layer" in result["error"]


def test_unknown_date_that_changes_only_procedure_does_not_block_present_permission():
    bundle = make_bundle(layer="present_eligibility", count=2)
    proposal = P.validate_proposal(bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes")))
    request = P.prepare_review_request(bundle, proposal)
    reply = review_payload(request, exact="yes")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "procedure_only"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid" and result["released_answer"] == "yes"


def test_future_outcome_uncertainty_is_nonblocking_for_permission_but_blocks_actual_outcome():
    permission = make_bundle(layer="present_eligibility", count=2)
    proposal = P.validate_proposal(permission, "original", raw(answer_payload(permission["requests"]["original"], "yes")))
    request = P.prepare_review_request(permission, proposal)
    reply = review_payload(request, exact="yes")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "outcome_only"
    assert P.validate_review(permission, request, raw(reply))["status"] == "valid"

    request0, bound0 = freeze(
        {
            "id": "v343-outcome",
            "policy_text": "Approval may be granted after review.",
            "question": "Will this application be approved?",
            "scenario": "The review has not happened.",
        },
        mode="approved_outcome",
    )
    rows = [
        reading(request0, fit="plausible_alternative", scope="A route exists.", mode="route_exists"),
        reading(request0, fit="plausible_alternative", scope="Approval occurs.", mode="approved_outcome"),
    ]
    ireq, ibind = bind_interpretation(request0, bound0, rows)
    areq, abind = bind_applicability(request0, bound0, layer="actual_outcome", conditions=("The future review grants approval.",))
    outcome = P.prepare_proposal_bundle(request0, bound0, ireq, ibind, areq, abind)
    proposal = P.validate_proposal(outcome, "original", raw(answer_payload(outcome["requests"]["original"], "yes")))
    review_request = P.prepare_review_request(outcome, proposal)
    reply = review_payload(review_request, exact="yes")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "outcome_only"
    assert P.validate_review(outcome, review_request, raw(reply))["status"] == "invalid"


def test_source_fact_cannot_disappear_when_candidate_omits_uncertainty():
    bundle = make_bundle(count=2)
    proposal = P.validate_proposal(bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes")))
    request = P.prepare_review_request(bundle, proposal)
    assert {row["fact_id"] for row in request["fact_catalog"]} == {"a000"}
    reply = review_payload(request, exact="yes")
    reply["fact_assessments"].pop("a000")
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"


def test_candidate_uncertainty_joins_same_fact_catalog_and_needs_review():
    bundle = make_bundle(count=2)
    authored = answer_payload(bundle["requests"]["original"], "yes", uncertainty="A candidate-raised missing fact.")
    proposal = P.validate_proposal(bundle, "original", raw(authored))
    request = P.prepare_review_request(bundle, proposal)
    assert {row["fact_id"] for row in request["fact_catalog"]} == {"a000", "u000"}
    reply = review_payload(request, exact="yes")
    reply["fact_assessments"]["u000"]["status"] = "unknown"
    reply["fact_assessments"]["u000"]["effect"] = "answer_changes"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_original_target_primary_does_not_inherit_scoped_answer_by_implication():
    bundle = make_bundle(count=2)
    proposals = {}
    reviews = {}
    original = P.validate_proposal(bundle, "original", raw(answer_payload(bundle["requests"]["original"], "abstain")))
    proposals["original"] = original
    for lane_id in list(bundle["requests"])[1:]:
        proposal, request, result = validate_and_review(bundle, lane_id)
        proposals[lane_id] = proposal
        reviews[lane_id] = (request, result)
    resolved = P.resolve_lanes(bundle, proposals, reviews)
    assert resolved["validated_binary_scoped_count"] >= 1
    assert resolved["original_target_primary"]["answer"] == "abstain"
    assert resolved["whole_question_disposition"] == "scoped_answers_with_original_unresolved"


def test_v342_protocol_constants_remain_distinct_and_unchanged():
    assert P.previous.PROTOCOL == "answer-specific-reading-proposal-v3.4.2"
    assert P.previous.REVIEW_PROTOCOL == "answer-specific-reading-revalidation-v3.4.2"
    assert P.PROTOCOL != P.previous.PROTOCOL


def test_invalid_proposal_budget_does_not_reinterpret_overflow_as_case_failure():
    bundle = make_bundle(max_proposals=1, count=4)
    assert list(bundle["requests"]) == ["original"]
    assert len(bundle["unscheduled_readings"]) == 4
    with pytest.raises(ValueError, match="proposal budget"):
        P.prepare_proposal_bundle(
            bundle["target_request"],
            bundle["bound_target"],
            bundle["interpretation_request"],
            bundle["interpretation_binding"],
            bundle["applicability_request"],
            bundle["applicability_binding"],
            max_proposals=0,
        )
