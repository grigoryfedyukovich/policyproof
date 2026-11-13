"""V3.5.0 target-time/layer anchoring through source authoring and proposal binding."""

import copy

from test_answer_specific_original_target_v343 import (
    answer_payload,
    bind_interpretation,
    citations,
    raw,
    reading,
)
from test_answer_specific_target_contract_v350 import frozen, qualify

from bench import answer_specific_applicability_qualification_v350 as A
from bench import answer_specific_original_target_v350 as P


def anchored_bundle(*, basis="unspecified_temporal_basis", mode="permission_to_apply"):
    target_request, bound = frozen(mode=mode)
    rows = [
        reading(
            target_request,
            fit="preferred_contextual",
            scope="The exact interrupted-period entitlement target.",
            mode=mode,
        )
    ]
    rows[0]["proposition"] = copy.deepcopy(bound["target"])
    interp_req, interp = bind_interpretation(
        target_request, bound, rows, ambiguous=False
    )
    anchor_req, anchor = qualify(target_request, bound, basis)
    app_req = A.prepare_applicability_request(
        target_request, bound, anchor_req, anchor
    )
    app_payload = {
        "ordinary_conditions": [],
        "exceptions": [
            {
                "description": "Covered training rule.",
                "policy_evidence_ids": citations(target_request, "policy_text"),
                "activation_predicates": [
                    {
                        "description": "The period is a covered training period.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    }
                ],
                "override_predicates": [],
            }
        ],
        "other_conditions": [],
        "rationale": "Author source predicates against the frozen target anchor.",
        "evidence_ids": citations(target_request, "policy_text")
        + citations(target_request, "question"),
    }
    app = A.validate_applicability_qualification(
        target_request,
        bound,
        anchor_req,
        anchor,
        app_req,
        raw(app_payload),
    )
    assert app["status"] == "valid", app
    bundle = P.prepare_proposal_bundle(
        target_request,
        bound,
        interp_req,
        interp,
        anchor_req,
        anchor,
        app_req,
        app,
        max_proposals=1,
    )
    return target_request, bound, anchor, app_req, app, bundle


def test_source_authoring_schema_no_longer_requests_claim_layer():
    target_request, bound = frozen()
    anchor_req, anchor = qualify(target_request, bound)
    app_req = A.prepare_applicability_request(target_request, bound, anchor_req, anchor)
    assert "claim_layer" not in app_req["response_schema"]["properties"]
    assert app_req["target_contract"]["claim_layer"] == "present_eligibility"


def test_source_frame_publishes_code_owned_layer_and_temporal_basis():
    _, _, anchor, _, app, _ = anchored_bundle(basis="cancelled_scheduled_hours")
    frame = app["frame"]
    assert frame["claim_layer"] == anchor["anchor"]["claim_layer"]
    assert frame["claim_layer_derivation"] == "target_answer_mode_code_owned"
    assert frame["temporal_basis"] == "cancelled_scheduled_hours"
    assert frame["target_contract_sha256"] == anchor["anchor_sha256"]


def test_original_proposal_lane_carries_exact_target_contract():
    _, bound, anchor, _, _, bundle = anchored_bundle()
    request = bundle["requests"]["original"]
    assert request["claim_layer"] == "present_eligibility"
    assert request["target_contract"] == anchor["anchor"]
    assert request["lane_literal_target"] == bound["target"]
    assert request["target_contract"]["temporal_basis"] == "unspecified_temporal_basis"
    P.verify_proposal_bundle(bundle)


def test_tampering_source_frame_layer_breaks_bundle_binding():
    _, _, _, _, _, bundle = anchored_bundle()
    bad = copy.deepcopy(bundle)
    bad["applicability_binding"]["frame"]["claim_layer"] = "conditional_route"
    try:
        P.verify_proposal_bundle(bad)
    except ValueError as error:
        assert "incomplete or foreign" in str(error)
    else:
        raise AssertionError("tampered layer unexpectedly verified")


def test_binary_proposal_is_bound_to_anchored_original_lane():
    _, _, anchor, _, _, bundle = anchored_bundle()
    proposal = P.validate_proposal(
        bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes"))
    )
    assert proposal["status"] == "valid", proposal
    assert proposal["target_contract_sha256"] == anchor["anchor_sha256"]


def test_applicability_response_with_claim_layer_is_rejected():
    target_request, bound = frozen()
    anchor_req, anchor = qualify(target_request, bound)
    app_req = A.prepare_applicability_request(target_request, bound, anchor_req, anchor)
    payload = {
        "claim_layer": "conditional_route",
        "ordinary_conditions": [],
        "exceptions": [],
        "other_conditions": [],
        "rationale": "Attempt to author the layer.",
        "evidence_ids": citations(target_request, "policy_text")
        + citations(target_request, "question"),
    }
    result = A.validate_applicability_qualification(
        target_request, bound, anchor_req, anchor, app_req, raw(payload)
    )
    assert result["status"] == "invalid"
