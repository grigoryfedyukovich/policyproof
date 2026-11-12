"""V3.4.6 atomic source conditions and predicate-specific exception activation."""

import copy

import pytest
from test_answer_specific_original_target_v343 import (
    answer_payload,
    bind_interpretation,
    citations,
    freeze,
    raw,
    reading,
)
from test_answer_specific_original_target_v344 import review_payload as literal_review_payload

from bench import answer_specific_applicability_qualification_v346 as A
from bench import answer_specific_original_target_v345 as V345
from bench import answer_specific_original_target_v346 as P


def atomic_bundle(*, answer_mode="permission_to_apply", exact_interpretation_missing=False):
    target_request, bound = freeze(
        {
            "id": "v346-atomic-exception",
            "policy_text": (
                "Ordinary workers are paid when weather stops work. "
                "A member of a named formal trainee programme is not paid for formal training hours. "
                "Separately contracted paid work remains paid."
            ),
            "question": "Is this worker entitled to pay for the stopped work?",
            "scenario": "The Grade 1 worker is learning under supervision. No formal programme is reported.",
        },
        mode=answer_mode,
    )
    rows = [
        reading(
            target_request,
            fit="plausible_alternative",
            scope="The exact worker-pay question.",
            mode=answer_mode,
        ),
        reading(
            target_request,
            fit="plausible_alternative",
            scope="A separate future payment-outcome reading.",
            mode="approved_outcome",
        ),
    ]
    if exact_interpretation_missing:
        rows[0]["proposition"] = copy.deepcopy(bound["target"])
        rows[0]["support_status"] = "unresolved"
        rows[0]["missing_facts"] = [
            {
                "description": "A distinct ordinary prerequisite remains unreported.",
                "effect": "unresolved",
                "reason": "Its relevance requires independent review.",
                "evidence_ids": citations(target_request, "question")
                + citations(target_request, "policy_text"),
            }
        ]
    interp_request, interp_binding = bind_interpretation(
        target_request,
        bound,
        rows,
        ambiguous=True,
    )
    app_request = A.prepare_applicability_request(target_request, bound)
    payload = {
        "claim_layer": "present_eligibility",
        "ordinary_conditions": [],
        "exceptions": [
            {
                "description": "Formal-trainee training-hours exception.",
                "policy_evidence_ids": citations(target_request, "policy_text"),
                "activation_predicates": [
                    {
                        "description": "The worker is a member of the named formal trainee programme.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    },
                    {
                        "description": "The claimed stopped-work time is formal training hours.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    },
                ],
                "override_predicates": [
                    {
                        "description": "The claimed work is separately contracted paid work.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    }
                ],
            }
        ],
        "other_conditions": [],
        "rationale": "Keep the ordinary rule, exception activators and override separate.",
        "evidence_ids": citations(target_request, "policy_text")
        + citations(target_request, "question"),
    }
    app_binding = A.validate_applicability_qualification(
        target_request, bound, app_request, raw(payload)
    )
    assert app_binding["status"] == "valid", app_binding
    bundle = P.prepare_proposal_bundle(
        target_request,
        bound,
        interp_request,
        interp_binding,
        app_request,
        app_binding,
        max_proposals=1,
    )
    return bundle, app_binding


def prepare(*, answer="yes", uncertainty=None, exact_interpretation_missing=False):
    bundle, binding = atomic_bundle(exact_interpretation_missing=exact_interpretation_missing)
    proposal = P.validate_proposal(
        bundle,
        "original",
        raw(answer_payload(bundle["requests"]["original"], answer, uncertainty=uncertainty)),
    )
    assert proposal["status"] == "valid", proposal
    request = P.prepare_review_request(bundle, proposal)
    return bundle, binding, proposal, request


def review_reply(request, *, decision="retain", truth="yes"):
    reply = literal_review_payload(request, decision=decision, truth=truth)
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    for row in request["fact_catalog"]:
        item = reply["fact_assessments"][row["fact_id"]]
        if row["origin"] == "source_applicability_condition":
            item.update(
                status="unknown",
                effect="answer_changes",
                role=row["source_role"],
                exception_id=row["source_exception_id"],
                source_fact_id=None,
                correspondence=None,
            )
        elif row["origin"] == "candidate_uncertainty":
            item.update(
                status="unknown",
                effect="answer_changes",
                role="candidate_uncertainty",
                exception_id=None,
                source_fact_id=None,
                correspondence=None,
            )
        else:
            item.update(
                role="interpretation_missing_fact",
                exception_id=None,
                source_fact_id=None,
                correspondence=None,
            )
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": ["a000", "a001"],
            "override_fact_ids": ["a002"],
            "default_rule": {
                "status": "supported",
                "reason": "The ordinary weather-pay rule is stated.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "The formal-trainee training-hours exception is stated.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                "a000": {
                    "status": "no_reported_activation",
                    "reason": "No passage reports membership in the named programme.",
                    "evidence_ids": context,
                },
                "a001": {
                    "status": "positive_partial_nonmatching",
                    "reason": "Learning under supervision is related context but does not establish formal training hours.",
                    "evidence_ids": context,
                },
            },
            "override_status": "unreported",
            "override_reason": "No separately contracted paid-work fact is reported.",
            "override_evidence_ids": policy + context,
        }
    }
    return reply


def test_atomic_source_frame_assigns_separate_code_owned_predicates():
    _, binding = atomic_bundle()
    conditions = binding["frame"]["conditions"]
    assert [row["condition_id"] for row in conditions] == ["c000", "c001", "c002"]
    assert [row["predicate_id"] for row in conditions] == ["p000", "p001", "p002"]
    assert [row["uncertainty_id"] for row in conditions] == ["a000", "a001", "a002"]
    assert [row["role"] for row in conditions] == [
        "exception_activation",
        "exception_activation",
        "exception_override",
    ]
    assert binding["frame"]["exceptions"][0]["activation_condition_ids"] == ["c000", "c001"]
    assert binding["frame"]["exceptions"][0]["override_condition_ids"] == ["c002"]


def test_proposal_bundle_preserves_atomic_source_roles_for_review():
    bundle, _, _, request = prepare()
    source_rows = [
        row for row in request["fact_catalog"] if row["origin"] == "source_applicability_condition"
    ]
    assert [row["source_role"] for row in source_rows] == [
        "exception_activation",
        "exception_activation",
        "exception_override",
    ]
    P.verify_proposal_bundle(bundle)


def test_generic_related_learning_does_not_activate_named_programme_exception():
    bundle, _, _, request = prepare()
    reply = review_reply(request)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"


def test_source_fact_role_cannot_be_retyped_by_final_reviewer():
    bundle, _, _, request = prepare()
    reply = review_reply(request)
    reply["fact_assessments"]["a000"]["role"] = "ordinary_prerequisite"
    reply["fact_assessments"]["a000"]["exception_id"] = None
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "code-owned" in result["error"]


def test_one_predicate_specific_positive_plus_one_unknown_is_ambiguous_and_blocks():
    bundle, _, _, request = prepare()
    reply = review_reply(request, decision="reject", truth="undetermined")
    reply["literal_target_truth"]["relation_to_selected_diagnostic"] = "not_equivalent"
    reply["fact_assessments"]["a000"]["status"] = "established_true"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a000"]["status"] = (
        "predicate_specific_true"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "abstain"


def test_conflicting_exception_specific_evidence_remains_blocking():
    bundle, _, _, request = prepare()
    reply = review_reply(request, decision="reject", truth="undetermined")
    reply["literal_target_truth"]["relation_to_selected_diagnostic"] = "not_equivalent"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a000"]["status"] = "conflicting"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "abstain"


def test_activated_exception_with_unknown_override_blocks():
    bundle, _, _, request = prepare()
    reply = review_reply(request, decision="reject", truth="undetermined")
    reply["literal_target_truth"]["relation_to_selected_diagnostic"] = "not_equivalent"
    for fact_id in ("a000", "a001"):
        reply["fact_assessments"][fact_id]["status"] = "established_true"
        reply["exception_assessments"]["e000"]["activation_evidence"][fact_id]["status"] = (
            "predicate_specific_true"
        )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "abstain"


def test_reported_override_can_be_assessed_separately_after_activation():
    bundle, _, proposal, request = prepare()
    reply = review_reply(request)
    for fact_id in ("a000", "a001"):
        reply["fact_assessments"][fact_id]["status"] = "established_true"
        reply["exception_assessments"]["e000"]["activation_evidence"][fact_id]["status"] = (
            "predicate_specific_true"
        )
    reply["fact_assessments"]["a002"]["status"] = "established_true"
    reply["exception_assessments"]["e000"]["override_status"] = "reported_true"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"
    resolved = P.resolve_lanes(bundle, {"original": proposal}, {"original": (request, result)})
    assert resolved["original_target_primary"]["answer"] == "yes"


def test_candidate_uncertainty_can_link_only_to_one_atomic_source_predicate():
    bundle, _, _, request = prepare(uncertainty="Whether these are formal training hours.")
    reply = review_reply(request)
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    reply["fact_assessments"]["u000"].update(
        source_fact_id="a001",
        correspondence={
            "status": "supported",
            "reason": "The candidate uncertainty is the same atomic formal-training-hours predicate.",
            "evidence_ids": policy + context,
        },
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"


def test_v345_protocol_remains_distinct_and_unchanged():
    assert V345.REVIEW_PROTOCOL == "answer-specific-defeasible-exception-revalidation-v3.4.5"
    assert P.REVIEW_PROTOCOL != V345.REVIEW_PROTOCOL
    assert P.MATERIALITY_POLICY == "atomic-exception-activation-v2"


def test_false_conjunct_makes_other_unknown_activations_nonblocking():
    bundle, _, _, request = prepare()
    reply = review_reply(request)
    reply["fact_assessments"]["a000"]["status"] = "established_false"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a000"]["status"] = (
        "predicate_specific_false"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid" and result["released_answer"] == "yes"


def test_duplicate_override_shares_only_the_inactive_exceptions_nonmateriality():
    bundle, _, _, request = prepare(uncertainty="Whether this is separately contracted paid work.")
    reply = review_reply(request)
    reply["fact_assessments"]["u000"].update(
        source_fact_id="a002",
        correspondence={
            "status": "supported",
            "reason": "Both name the same separately contracted-work predicate.",
            "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
        },
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid" and result["released_answer"] == "yes"
    for fid in ["a000", "a001"]:
        reply["fact_assessments"][fid]["status"] = "established_true"
        reply["exception_assessments"]["e000"]["activation_evidence"][fid]["status"] = (
            "predicate_specific_true"
        )
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_interpretation_only_unknown_cannot_borrow_a_source_exception():
    bundle, _, _, request = prepare(exact_interpretation_missing=True)
    reply = review_reply(request)
    reply["fact_assessments"]["i_r000_m000"].update(
        status="unknown", effect="answer_changes", role="exception_activation", exception_id="e000"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid" and "interpretation missing fact" in result["error"]


@pytest.mark.parametrize("field", ["prompt", "stage", "response_schema", "target_raw_sha256"])
def test_atomic_source_request_reconstruction_rejects_resealed_changes(field):
    bundle, _ = atomic_bundle()
    req = copy.deepcopy(bundle["applicability_request"])
    req[field] = {} if field == "response_schema" else "changed"
    req.pop("request_sha256")
    req = P.legacy._seal(req)
    with pytest.raises(ValueError):
        A.verify_applicability_request(req)


def test_published_review_schema_fixes_source_roles_and_exception_domains():
    _, _, _, request = prepare()
    schema = request["response_schema"]
    role = schema["properties"]["fact_assessments"]["properties"]["a000"]["allOf"][1]["properties"]
    assert role["role"] == {"const": "exception_activation"}
    assert role["exception_id"] == {"const": "e000"}
    e = schema["properties"]["exception_assessments"]["properties"]["e000"]["allOf"][1][
        "properties"
    ]
    assert e["activation_fact_ids"]["items"]["enum"] == ["a000", "a001"]
    assert e["activation_evidence"]["required"] == ["a000", "a001"]
