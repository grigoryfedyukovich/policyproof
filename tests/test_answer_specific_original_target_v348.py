"""V3.4.8 branch-specific materiality controls."""

import copy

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
from bench import answer_specific_original_target_v348 as P


def negative_bundle():
    target_request, bound = freeze(
        {
            "id": "v348-negative-branch",
            "policy_text": (
                "Ordinary agricultural workers are paid for weather-stopped work. "
                "Members of a named formal trainee programme are not paid for formal training hours. "
                "Separately contracted paid work remains paid."
            ),
            "question": "Is this worker entitled to pay for these stopped hours?",
            "scenario": "The worker is in the named programme and these are formal training hours. The hours are not separately contracted paid work.",
        },
        mode="permission_to_apply",
    )
    rows = [
        reading(
            target_request,
            fit="preferred_contextual",
            scope="Exact pay target.",
            mode="permission_to_apply",
        )
    ]
    rows[0]["proposition"] = copy.deepcopy(bound["target"])
    interp_req, interp = bind_interpretation(target_request, bound, rows, ambiguous=False)
    app_req = A.prepare_applicability_request(target_request, bound)
    app_payload = {
        "claim_layer": "present_eligibility",
        "ordinary_conditions": [
            {
                "description": "The worker otherwise satisfies the ordinary agricultural-worker pay prerequisites.",
                "policy_evidence_ids": citations(target_request, "policy_text"),
                "context_evidence_ids": citations(target_request, "scenario"),
            }
        ],
        "exceptions": [
            {
                "description": "Formal-programme training-hours exclusion.",
                "policy_evidence_ids": citations(target_request, "policy_text"),
                "activation_predicates": [
                    {
                        "description": "The worker is a member of the named formal trainee programme.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    },
                    {
                        "description": "The claimed hours are formal training hours.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    },
                ],
                "override_predicates": [
                    {
                        "description": "The claimed hours are separately contracted paid work.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    }
                ],
            }
        ],
        "other_conditions": [],
        "rationale": "Separate ordinary positive prerequisites from the independently activated denial route.",
        "evidence_ids": citations(target_request, "policy_text")
        + citations(target_request, "question"),
    }
    app = A.validate_applicability_qualification(target_request, bound, app_req, raw(app_payload))
    assert app["status"] == "valid", app
    bundle = P.prepare_proposal_bundle(
        target_request, bound, interp_req, interp, app_req, app, max_proposals=1
    )
    proposal = P.validate_proposal(
        bundle, "original", raw(answer_payload(bundle["requests"]["original"], "no"))
    )
    assert proposal["status"] == "valid"
    request = P.prepare_review_request(bundle, proposal)
    return bundle, proposal, request


def reply_for(request, *, decision="retain"):
    reply = literal_review_payload(request, decision=decision, truth="no")
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    # a000 ordinary; a001/a002 exception activation; a003 override.
    for row in request["fact_catalog"]:
        item = reply["fact_assessments"][row["fact_id"]]
        if row["origin"] == "source_applicability_condition":
            role = row["source_role"]
            status = "unknown"
            if role == "exception_activation":
                status = "established_true"
            elif role == "exception_override":
                status = "established_false"
            item.update(
                status=status,
                effect="answer_changes",
                role=role,
                exception_id=row["source_exception_id"],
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
    reply["candidate_uncertainty_mappings"] = {}
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": ["a001", "a002"],
            "override_fact_ids": ["a003"],
            "default_rule": {
                "status": "supported",
                "reason": "Ordinary pay rule exists.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "Training-hours exclusion exists.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                "a001": {
                    "status": "predicate_specific_true",
                    "reason": "Programme membership is explicit.",
                    "evidence_ids": context,
                },
                "a002": {
                    "status": "predicate_specific_true",
                    "reason": "Training hours are explicit.",
                    "evidence_ids": context,
                },
            },
            "override_status": "reported_false",
            "override_reason": "Separate-contract override is expressly false.",
            "override_evidence_ids": policy + context,
        }
    }
    reply["decisive_negative_branch"] = {
        "status": "supported",
        "route_kind": "exception_denial",
        "exception_id": "e000",
        "activation_fact_ids": ["a001", "a002"],
        "override_fact_ids": ["a003"],
        "reason": "The specific training-hours exclusion is activated and the pay override is false.",
        "evidence_ids": policy + context,
    }
    reply["branch_materiality"] = {
        "a000": {
            "if_true": "no_still_holds",
            "if_false": "no_still_holds",
            "reason": "Either value of the ordinary positive-route prerequisite leaves the activated exclusion decisive.",
            "evidence_ids": policy + context,
        }
    }
    return reply


def test_decisive_negative_branch_can_make_unknown_ordinary_fact_invariant():
    bundle, proposal, request = negative_bundle()
    result = P.validate_review(bundle, request, raw(reply_for(request)))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "retain"
    resolved = P.resolve_lanes(bundle, {"original": proposal}, {"original": (request, result)})
    assert resolved["original_target_primary"]["answer"] == "no"


def test_branch_does_not_relax_unestablished_activation():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["fact_assessments"]["a002"]["status"] = "unknown"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a002"]["status"] = (
        "no_reported_activation"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_branch_counterfactual_must_be_invariant_on_both_values():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["branch_materiality"]["a000"]["if_true"] = "could_change"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_unknown_override_still_blocks_even_with_branch_claim():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["fact_assessments"]["a003"]["status"] = "unknown"
    reply["exception_assessments"]["e000"]["override_status"] = "unreported"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_generic_invariant_label_cannot_override_counterfactual_change():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["fact_assessments"]["a000"]["effect"] = "answer_invariant"
    reply["branch_materiality"]["a000"]["if_true"] = "could_change"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_branch_counterfactual_requires_policy_and_context_evidence():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["branch_materiality"]["a000"]["evidence_ids"] = citations(request, "scenario")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "requires policy evidence" in result["error"]


def test_unresolved_alternative_entitlement_still_blocks():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["alternative_bases"]["status"] = "unresolved"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_positive_candidate_cannot_use_negative_branch_fields():
    from test_answer_specific_original_target_v346 import prepare, review_reply

    bundle, _, proposal, _ = prepare()
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request)
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result


def test_branch_materiality_must_cover_exact_ordinary_fact_inventory():
    bundle, _, request = negative_bundle()
    reply = reply_for(request)
    reply["branch_materiality"] = {}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"


def test_v347_protocol_remains_distinct():
    from bench import answer_specific_original_target_v347 as old

    assert P.REVIEW_PROTOCOL != old.REVIEW_PROTOCOL


def test_schema_advertises_code_owned_branch_predicate_domains():
    _, _, request = negative_bundle()
    props = request["response_schema"]["$defs"]["DecisiveNegativeBranch"]["properties"]
    assert props["activation_fact_ids"]["items"] == {"enum": ["a001", "a002"]}
    assert props["override_fact_ids"]["items"] == {"enum": ["a003"]}
    assert props["exception_id"]["anyOf"] == [{"enum": ["e000"]}, {"type": "null"}]
