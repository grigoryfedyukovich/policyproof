"""V3.4.2 reading-specific proposal and independent revalidation controls."""

import copy
import json

import pytest

from bench import answer_specific_interpretation_v34 as I
from bench import answer_specific_reading_proposals_v342 as P
from bench import answer_specific_reference_v3 as R


def raw(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def citations(request, source):
    return [row["citation_id"] for row in request["citation_catalog"] if row["source"] == source]


def frozen(public):
    request = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    target = {
        "target": {
            "yes_means": "The exact original question has a supported affirmative answer.",
            "answer_mode": "eligibility",
            "quantifier": "individual",
            "time": "For the described situation.",
            "scope": "The complete original literal question.",
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "source_justification": "Freeze the original literal target before reading-specific treatment.",
        "policy_evidence_ids": citations(request, "policy_text"),
        "limitations": [],
    }
    bound = R.validate_target_qualification(request, raw(target))
    assert bound["status"] == "valid", bound
    return request, bound


def missing(request, description, effect="unresolved"):
    return {
        "description": description,
        "effect": effect,
        "reason": "This fact may matter to the exact reading and is not established by the scenario.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
    }


def reading(
    request,
    *,
    fit,
    yes_means,
    mode,
    scope,
    support="definite",
    missing_facts=(),
):
    return {
        "fit": fit,
        "proposition": {
            "yes_means": yes_means,
            "answer_mode": mode,
            "quantifier": "individual",
            "time": "For the described situation.",
            "scope": scope,
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "interpretation_reason": "The question supports this distinct reading.",
        "interpretation_evidence_ids": citations(request, "question"),
        "missing_facts": list(missing_facts),
        "support_status": support,
        "support_reason": "The source author records resolvability without revealing polarity.",
        "support_evidence_ids": citations(request, "policy_text") + citations(request, "question"),
    }


def bind(request, bound, payload):
    req = I.prepare_interpretation_request(request, bound, protocol=I.PROTOCOL_V341)
    binding = I.validate_interpretation_qualification(request, bound, req, raw(payload))
    assert binding["status"] == "valid", binding
    return req, binding


def answer_payload(request, answer="yes"):
    policy = citations(request, "policy_text")
    scenario = citations(request, "scenario") or citations(request, "question")
    if answer == "abstain":
        return {
            "answer": "abstain",
            "grounds": [],
            "decisive_ground_indices": [],
            "rationale": "The exact reading remains unresolved from the supplied source.",
            "uncertainties": [],
        }
    return {
        "answer": answer,
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The cited rule directly governs this reading.",
                "evidence_ids": policy,
            },
            {
                "kind": "observed_fact",
                "claim": "The reported case fact fixes the relevant context.",
                "evidence_ids": scenario,
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "The source rule and reported fact determine the scoped answer.",
        "uncertainties": [],
    }


def review_payload(review_request, *, decision="retain", defect=None):
    public_request = {"citation_catalog": review_request["citation_catalog"]}
    policy = citations(public_request, "policy_text")
    question = citations(public_request, "question")
    context = question + citations(public_request, "scenario")
    answer = review_request["frozen_candidate"]["answer"]
    mode = review_request["reading_literal_target"]["answer_mode"]
    missing_assessments = {
        item["missing_fact_id"]: {
            "effect": "answer_invariant",
            "reason": "Varying this recorded unknown does not change this exact scoped answer.",
            "evidence_ids": policy + context,
        }
        for item in review_request["reading_missing_facts"]
    }
    payload = {
        "decision": decision,
        "decisive_rule": {
            "status": "supported",
            "reason": "The decisive rule is supported by the full source.",
            "evidence_ids": policy,
        },
        "reported_facts": {
            "status": "supported",
            "reason": "The candidate uses only facts reported in the question/scenario.",
            "evidence_ids": context,
        },
        "scope_interpretation": {
            "status": "supported",
            "reason": "The candidate stays within the exact reading scope and modality.",
            "evidence_ids": question,
        },
        "missing_fact_assessments": missing_assessments,
        "alternative_bases": {
            "status": "covered" if answer == "no" else "not_applicable",
            "reason": "All relevant bases within the stated scope were checked."
            if answer == "no"
            else "Alternative-basis completeness is not needed for this affirmative answer.",
            "evidence_ids": policy,
        },
        "permission_outcome": {
            "status": "preserved"
            if mode in {"permission", "permission_to_apply"}
            else "not_applicable",
            "reason": "Permission remains distinct from completed approval."
            if mode in {"permission", "permission_to_apply"}
            else "This reading is not a permission/outcome claim.",
            "evidence_ids": policy + question,
        },
        "summary": "Independent source review of the exact reading and frozen candidate.",
    }
    if defect == "alternative_basis":
        payload["alternative_bases"]["status"] = "missing"
        payload["alternative_bases"]["reason"] = "A relevant alternative basis was not addressed."
    elif defect == "permission_strengthening":
        payload["permission_outcome"]["status"] = "strengthened"
        payload["permission_outcome"]["reason"] = (
            "The answer turned filing permission into approval."
        )
    elif defect == "missing_material":
        key = next(iter(payload["missing_fact_assessments"]))
        payload["missing_fact_assessments"][key]["effect"] = "answer_changes"
        payload["missing_fact_assessments"][key]["reason"] = "This missing fact changes the answer."
    return payload


def make_ambiguous_bundle():
    request, bound = frozen(
        {
            "id": "ambiguous-reading-proposals",
            "policy_text": "A member may file Form A. Filing does not mean Form A is approved.",
            "question": "Can the member get Form A?",
            "scenario": "The person is a member.",
        }
    )
    payload = {
        "preference_status": "ambiguous_no_unique_preference",
        "preference_reason": "The wording can ask either filing permission or completed approval.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="plausible_alternative",
                yes_means="The member may file Form A.",
                mode="permission_to_apply",
                scope="Permission to file Form A.",
                support="definite",
            ),
            reading(
                request,
                fit="plausible_alternative",
                yes_means="Form A is approved for the member.",
                mode="approved_outcome",
                scope="Completed approval of Form A.",
                support="unresolved",
            ),
        ],
    }
    interpretation_request, binding = bind(request, bound, payload)
    old = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    assert old["request"] is None
    bundle = P.prepare_proposal_bundle(request, bound, interpretation_request, binding)
    return request, bound, interpretation_request, binding, bundle


def test_ambiguous_v341_no_call_becomes_one_proposal_request_per_viable_reading():
    _, _, _, binding, bundle = make_ambiguous_bundle()
    assert binding["frame"]["abstention_reason"] == "question_interpretation_ambiguous"
    assert list(bundle["requests"]) == ["r000", "r001"]
    assert bundle["generation_requires_unique_preference"] is False
    assert bundle["generation_requires_source_definite"] is False
    assert bundle["source_author_support_status"] == {"r000": "definite", "r001": "unresolved"}
    for request in bundle["requests"].values():
        assert "support_status" not in json.dumps(request, sort_keys=True)
        assert request["ranking_metadata"]["competing_viable_reading_ids"]


def test_source_unresolved_preferred_reading_is_attempted_without_changing_old_gate():
    request, bound = frozen(
        {
            "id": "fallible-source-resolvability",
            "policy_text": "Eligible applicants may file Form B.",
            "question": "May this eligible applicant file Form B?",
            "scenario": "The applicant is eligible.",
        }
    )
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks filing permission.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The eligible applicant may file Form B.",
                mode="permission_to_apply",
                scope="Permission to file Form B.",
                support="unresolved",
            )
        ],
    }
    interpretation_request, binding = bind(request, bound, payload)
    assert (
        I.prepare_answer_bundle(request, bound, interpretation_request, binding)["request"] is None
    )
    bundle = P.prepare_proposal_bundle(request, bound, interpretation_request, binding)
    assert list(bundle["requests"]) == ["r000"]


def test_scope_mode_mismatch_remains_rejected_and_is_never_dispatched():
    request, bound = frozen(
        {
            "id": "rejected-reading-v342",
            "policy_text": "A holder may file Form C. Approval is separate.",
            "question": "May this holder file Form C?",
            "scenario": "The person is a holder.",
        }
    )
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks filing permission.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The holder may file Form C.",
                mode="permission_to_apply",
                scope="Permission to file Form C.",
            ),
            reading(
                request,
                fit="scope_mode_mismatch",
                yes_means="Form C is approved.",
                mode="approved_outcome",
                scope="Completed approval.",
                support="unresolved",
            ),
        ],
    }
    interpretation_request, binding = bind(request, bound, payload)
    bundle = P.prepare_proposal_bundle(request, bound, interpretation_request, binding)
    assert list(bundle["requests"]) == ["r000"]
    assert bundle["rejected_readings"][0]["reading_id"] == "r001"


def test_binary_proposal_is_revalidated_against_exact_reading_before_release():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(
        bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "yes"))
    )
    assert proposal["status"] == "valid"
    review_request = P.prepare_review_request(bundle, proposal)
    assert (
        review_request["reading_literal_target"]
        == bundle["requests"]["r000"]["reading_literal_target"]
    )
    retained = P.validate_review(bundle, review_request, raw(review_payload(review_request)))
    assert retained["status"] == "valid"
    assert retained["released_answer"] == "yes"
    assert retained["replacement_answer_allowed"] is False


def test_model_abstention_is_distinct_and_does_not_get_review_call():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(
        bundle, "r001", raw(answer_payload(bundle["requests"]["r001"], "abstain"))
    )
    assert proposal["status"] == "valid" and proposal["wire_answer"]["answer"] == "abstain"
    with pytest.raises(ValueError, match="does not receive"):
        P.prepare_review_request(bundle, proposal)


def test_negative_retain_requires_alternative_basis_coverage_within_scope():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(
        bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "no"))
    )
    review_request = P.prepare_review_request(bundle, proposal)
    good = P.validate_review(bundle, review_request, raw(review_payload(review_request)))
    assert good["status"] == "valid" and good["released_answer"] == "no"
    bad_payload = review_payload(review_request, decision="retain", defect="alternative_basis")
    bad = P.validate_review(bundle, review_request, raw(bad_payload))
    assert bad["status"] == "invalid"
    assert "retain conflicts" in bad["error"]


def test_permission_revalidation_blocks_strengthening_into_approval():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(
        bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "yes"))
    )
    review_request = P.prepare_review_request(bundle, proposal)
    payload = review_payload(review_request, decision="reject", defect="permission_strengthening")
    result = P.validate_review(bundle, review_request, raw(payload))
    assert result["status"] == "valid"
    assert result["released_answer"] == "abstain"
    assert result["review_disposition"] == "reject"


def test_answer_changing_missing_fact_blocks_retain_but_can_support_reject():
    request, bound = frozen(
        {
            "id": "material-missing-fact-v342",
            "policy_text": "A refund is available only for requests made within 14 days.",
            "question": "Can this person receive a refund?",
            "scenario": "A request was made, but its date is not stated.",
        }
    )
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks present refund eligibility.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The person is eligible for a refund.",
                mode="eligibility",
                scope="Refund eligibility under the stated rule.",
                support="unresolved",
                missing_facts=(missing(request, "Whether the request was made within 14 days."),),
            )
        ],
    }
    interpretation_request, binding = bind(request, bound, payload)
    bundle = P.prepare_proposal_bundle(request, bound, interpretation_request, binding)
    proposal = P.validate_proposal(
        bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "yes"))
    )
    review_request = P.prepare_review_request(bundle, proposal)
    retain = P.validate_review(
        bundle,
        review_request,
        raw(review_payload(review_request, decision="retain", defect="missing_material")),
    )
    assert retain["status"] == "invalid"
    reject = P.validate_review(
        bundle,
        review_request,
        raw(review_payload(review_request, decision="reject", defect="missing_material")),
    )
    assert reject["status"] == "valid" and reject["released_answer"] == "abstain"


def test_resolution_keeps_opposite_scoped_answers_and_whole_question_ambiguity_visible():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposals = {}
    reviews = {}
    for reading_id, answer in (("r000", "yes"), ("r001", "no")):
        proposal = P.validate_proposal(
            bundle, reading_id, raw(answer_payload(bundle["requests"][reading_id], answer))
        )
        proposals[reading_id] = proposal
        request = P.prepare_review_request(bundle, proposal)
        result = P.validate_review(bundle, request, raw(review_payload(request)))
        reviews[reading_id] = (request, result)
    resolution = P.resolve_readings(bundle, proposals, reviews)
    assert [row["resolved_answer"] for row in resolution["readings"]] == ["yes", "no"]
    assert resolution["validated_binary_reading_count"] == 2
    assert [row["answer"] for row in resolution["resolved_readings"]] == ["yes", "no"]
    assert resolution["unresolved_alternatives"] == []
    assert resolution["ambiguity_visible"] is True
    assert resolution["whole_question_disposition"] == "scoped_answers_with_ambiguity"
    assert resolution["empirical_primary"]["answer"] == "abstain"
    assert resolution["empirical_primary"]["reason"] == "no_contextually_preferred_reading"


def test_operational_failure_is_not_collapsed_into_model_abstention():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposals = {
        "r000": P.validate_proposal(bundle, "r000", b"not-json"),
        "r001": P.validate_proposal(
            bundle, "r001", raw(answer_payload(bundle["requests"]["r001"], "abstain"))
        ),
    }
    resolution = P.resolve_readings(bundle, proposals, {})
    by_id = {row["reading_id"]: row for row in resolution["readings"]}
    assert by_id["r000"]["resolution_reason"] == "proposal_operational_failure"
    assert by_id["r000"]["operational_failure"] is True
    assert by_id["r001"]["resolution_reason"] == "model_abstention"
    assert by_id["r001"]["operational_failure"] is False


def test_request_and_candidate_binding_cannot_be_relabelled_between_readings():
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(
        bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "yes"))
    )
    request = P.prepare_review_request(bundle, proposal)
    changed = copy.deepcopy(request)
    changed["reading_id"] = "r001"
    changed.pop("request_sha256")
    changed = P.legacy._seal(changed)
    with pytest.raises(ValueError):
        P.verify_review_request(bundle, changed)


def preferred_bundle(*, mode="permission_to_apply", with_missing=False):
    request, bound, interp, binding, _ = make_ambiguous_bundle()
    payload = copy.deepcopy(binding["qualification"])
    payload["preference_status"] = "unique_preference"
    payload["readings"][0]["fit"] = "preferred_contextual"
    payload["readings"][0]["proposition"]["answer_mode"] = mode
    if with_missing:
        payload["readings"][0]["missing_facts"] = [
            missing(request, "An immaterial fact is unstated.", "answer_invariant")
        ]
    binding = I.validate_interpretation_qualification(request, bound, interp, raw(payload))
    assert binding["status"] == "valid", binding
    return P.prepare_proposal_bundle(request, bound, interp, binding)


@pytest.mark.parametrize("other_reading", [False, True])
def test_resolution_rejects_review_of_another_exact_response(other_reading):
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposals = {
        "r000": P.validate_proposal(
            bundle, "r000", raw(answer_payload(bundle["requests"]["r000"], "yes"))
        ),
        "r001": P.validate_proposal(
            bundle, "r001", raw(answer_payload(bundle["requests"]["r001"], "abstain"))
        ),
    }
    rid = "r001" if other_reading else "r000"
    other = P.validate_proposal(bundle, rid, raw(answer_payload(bundle["requests"][rid], "no")))
    request = P.prepare_review_request(bundle, other)
    result = P.validate_review(bundle, request, raw(review_payload(request)))
    assert result["status"] == "valid"
    with pytest.raises(ValueError, match="exact proposal"):
        P.resolve_readings(bundle, proposals, {"r000": (request, result)})


def test_route_exists_requires_permission_outcome_check():
    bundle = preferred_bundle(mode="route_exists")
    proposal = P.validate_proposal(bundle, "r000", raw(answer_payload(bundle["requests"]["r000"])))
    request = P.prepare_review_request(bundle, proposal)
    result = P.validate_review(bundle, request, raw(review_payload(request)))
    assert result["status"] == "invalid"
    assert "permission/route" in result["error"]


def test_source_materiality_judgments_are_hidden_and_candidate_uncertainties_are_reviewed():
    bundle = preferred_bundle(with_missing=True)
    request = bundle["requests"]["r000"]
    assert set(request["reading_missing_facts"][0]) == {
        "missing_fact_id",
        "description",
        "evidence_ids",
    }
    authored = answer_payload(request)
    authored["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": "A newly identified requirement is unstated.",
            "evidence_ids": citations(request, "question"),
            "affected_ground_indices": [0],
        }
    ]
    proposal = P.validate_proposal(bundle, "r000", raw(authored))
    review_request = P.prepare_review_request(bundle, proposal)
    assert {x["missing_fact_id"] for x in review_request["reading_missing_facts"]} == {
        "m000",
        "u000",
    }
    reply = review_payload(review_request)
    reply["missing_fact_assessments"].pop("u000")
    assert P.validate_review(bundle, review_request, raw(reply))["status"] == "invalid"
    reply = review_payload(review_request)
    reply["missing_fact_assessments"]["u000"]["effect"] = "answer_changes"
    assert P.validate_review(bundle, review_request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, review_request, raw(reply))["status"] == "valid"


@pytest.mark.parametrize(
    "field,rid", [("alternative_bases", "r000"), ("permission_outcome", "r001")]
)
def test_not_applicable_checks_still_reject_unknown_citations(field, rid):
    _, _, _, _, bundle = make_ambiguous_bundle()
    proposal = P.validate_proposal(bundle, rid, raw(answer_payload(bundle["requests"][rid])))
    request = P.prepare_review_request(bundle, proposal)
    reply = review_payload(request)
    assert reply[field]["status"] == "not_applicable"
    reply[field]["evidence_ids"] = ["unknown-citation"]
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"


def test_primary_collection_failure_is_not_a_model_abstention():
    bundle = preferred_bundle()
    proposals = {rid: P.validate_proposal(bundle, rid, b"not-json") for rid in bundle["requests"]}
    result = P.resolve_readings(bundle, proposals, {})
    assert result["empirical_primary"]["status"] == "operational_failure"
    assert result["empirical_primary"]["answer"] is None


def test_review_for_model_abstention_is_not_silently_ignored():
    _, _, _, _, bundle = make_ambiguous_bundle()
    binary = P.validate_proposal(bundle, "r000", raw(answer_payload(bundle["requests"]["r000"])))
    request = P.prepare_review_request(bundle, binary)
    result = P.validate_review(bundle, request, raw(review_payload(request)))
    proposals = {
        rid: P.validate_proposal(
            bundle, rid, raw(answer_payload(bundle["requests"][rid], "abstain"))
        )
        for rid in bundle["requests"]
    }
    with pytest.raises(ValueError, match="nonbinary"):
        P.resolve_readings(bundle, proposals, {"r000": (request, result)})


def test_missing_response_is_represented_without_fabricated_bytes():
    bundle = preferred_bundle()
    proposals = {rid: P.record_missing_proposal(bundle, rid) for rid in bundle["requests"]}
    result = P.resolve_readings(bundle, proposals, {})
    assert result["empirical_primary"]["status"] == "operational_failure"
    assert all(x["raw_hex"] is None and x["raw_sha256"] is None for x in proposals.values())
    changed = dict(proposals["r000"], raw_hex="")
    with pytest.raises(ValueError, match="missing proposal result changed"):
        P.verify_proposal_result(bundle, "r000", changed)
