"""Ordinary correspondence is admissible but grants no uncertainty waiver."""

import copy

import pytest
from test_answer_specific_original_target_v343 import answer_payload, citations, raw
from test_answer_specific_original_target_v350 import anchored_bundle
from test_answer_specific_original_target_v351 import review_reply

from bench import answer_specific_applicability_qualification_v350 as A
from bench import answer_specific_original_target_v351 as old
from bench import answer_specific_original_target_v352 as P


def prepared(*, established=False):
    _, _, _, _, _, base = anchored_bundle()
    src = {
        k: base[k]
        for k in [
            "target_request",
            "bound_target",
            "interpretation_request",
            "interpretation_binding",
        ]
    }
    src["anchor_request"] = base["target_contract_request"]
    src["anchor_binding"] = base["target_contract_binding"]
    app_req = A.prepare_applicability_request(
        src["target_request"], src["bound_target"], src["anchor_request"], src["anchor_binding"]
    )
    authored = copy.deepcopy(base["applicability_binding"]["qualification"])
    authored["ordinary_conditions"] = [
        {
            "description": "Employment requires covered work during the claimed period.",
            "policy_evidence_ids": citations(app_req, "policy_text"),
            "context_evidence_ids": citations(app_req, "scenario"),
        }
    ]
    app = A.validate_applicability_qualification(
        src["target_request"],
        src["bound_target"],
        src["anchor_request"],
        src["anchor_binding"],
        app_req,
        raw(authored),
    )
    assert app["status"] == "valid"
    bundle = P.prepare_proposal_bundle(
        **src, applicability_request=app_req, applicability_binding=app, max_proposals=1
    )
    req = bundle["requests"]["original"]
    candidate = answer_payload(req, "yes")
    candidate["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": "Whether employment requires covered work during the claimed period.",
            "evidence_ids": citations(req, "scenario"),
            "affected_ground_indices": [1],
        }
    ]
    prop = P.validate_proposal(bundle, "original", raw(candidate))
    assert prop["status"] == "valid", prop
    request = P.prepare_review_request(bundle, prop)
    reply = review_reply(request)
    status = "established_true" if established else "unknown"
    reply["fact_assessments"]["a000"].update(status=status, effect="answer_changes")
    reply["fact_assessments"]["u000"].update(
        status=status,
        effect="answer_changes",
        role="candidate_uncertainty",
        exception_id=None,
        source_fact_id=None,
        correspondence=None,
    )
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "atomic",
            "source_fact_ids": ["a000"],
            "operator": "single",
            "exception_id": None,
            "status": "supported_complete",
            "residual_uncertainty": None,
            "reason": "Exact identity with the ordinary source prerequisite, not an exception waiver.",
            "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
        }
    }
    if not established:
        reply["decision"] = "reject"
        reply["literal_target_truth"]["value"] = "undetermined"
        reply["applicability"]["individual_applicability"] = "undetermined"
    return bundle, prop, request, reply


def test_complete_ordinary_mapping_is_valid_rejection_without_waiver():
    bundle, prop, request, reply = prepared()
    v = P.validate_review(bundle, request, raw(reply))
    assert v["status"] == "valid", v
    assert v["review_disposition"] == "reject"
    assert {x["fact_id"] for x in v["blockers"]} >= {"a000", "u000"}
    res = P.resolve_lanes(bundle, {"original": prop}, {"original": (request, v)})
    assert res["original_target_primary"]["answer"] == "abstain"
    assert res["operational_failure_count"] == 0


def test_ordinary_unknown_still_prevents_retention():
    bundle, _, request, reply = prepared()
    reply["decision"] = "retain"
    reply["literal_target_truth"]["value"] = "yes"
    reply["applicability"]["individual_applicability"] = "yes"
    v = P.validate_review(bundle, request, raw(reply))
    assert v["status"] == "invalid" and v["operational_reason"] == "v352_gate_inconsistency"


def test_established_ordinary_identity_can_be_retained():
    bundle, _, request, reply = prepared(established=True)
    v = P.validate_review(bundle, request, raw(reply))
    assert v["status"] == "valid", v
    assert v["released_answer"] == "yes" and v["raw_hex"] == raw(reply).hex()


@pytest.mark.parametrize("change", ["status", "effect", "exception_atom", "bogus_id", "multiple"])
def test_complete_ordinary_identity_rejects_mismatch_and_substitution(change):
    bundle, _, req, reply = prepared()
    m = reply["candidate_uncertainty_mappings"]["u000"]
    if change == "status":
        reply["fact_assessments"]["u000"]["status"] = "established_true"
    elif change == "effect":
        reply["fact_assessments"]["u000"]["effect"] = "answer_invariant"
    elif change == "exception_atom":
        m["source_fact_ids"] = ["a001"]
    elif change == "bogus_id":
        m["source_fact_ids"] = ["a999"]
    else:
        m.update(mapping_kind="compound", operator="all_of", source_fact_ids=["a000", "a001"])
    v = P.validate_review(bundle, req, raw(reply))
    assert v["status"] == "invalid"


def test_earlier_protocol_remains_strict_and_raw_is_not_adapted():
    bundle, prop, request, reply = prepared()
    oldreq = old.prepare_review_request(bundle, prop)
    data = raw(reply)
    before = old.validate_review(bundle, oldreq, data)
    after = P.validate_review(bundle, request, data)
    assert before["status"] == "invalid" and "requires exception identity" in before["error"]
    assert after["status"] == "valid" and after["review_disposition"] == "reject"
    assert before["raw_hex"] == after["raw_hex"] == data.hex()


@pytest.mark.parametrize("change", ["schema", "candidate"])
def test_request_and_result_binding_stays_strict(change):
    bundle, _, request, reply = prepared()
    bad = copy.deepcopy(request)
    if change == "schema":
        bad["response_schema"]["$defs"]["CandidateUncertaintyMapping"].pop("allOf")
    else:
        bad["frozen_candidate"]["answer"] = "no"
    bad.pop("request_sha256")
    bad = P.legacy._seal(bad)
    with pytest.raises(ValueError):
        P.verify_review_request(bundle, bad)
    v = P.validate_review(bundle, request, raw(reply))
    v["review_disposition"] = "retain"
    with pytest.raises(ValueError):
        P.verify_review_result(bundle, request, v)


@pytest.mark.parametrize("change", ["omitted", "and_or", "override", "mixed"])
def test_exception_expression_constraints_remain_strict(change):
    from test_answer_specific_original_target_v347 import _evidence, _mapped, _mapping

    from bench import answer_specific_original_target_v347 as C

    _, _, req, reply = _mapped()
    m = _mapping()
    m["evidence_ids"] = _evidence(req)
    if change == "omitted":
        m.update(mapping_kind="atomic", operator="single", source_fact_ids=["a000"])
    elif change == "and_or":
        m["operator"] = "any_of"
    elif change == "override":
        m["source_fact_ids"] = ["a000", "a002"]
    else:
        m["exception_id"] = "e999"
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    parsed = C.CompoundExceptionLiteralTruthRevalidation.model_validate(reply)
    with pytest.raises(ValueError):
        P._validate_mappings(req, parsed)


def test_complete_exception_expression_still_validates():
    from test_answer_specific_original_target_v347 import _evidence, _mapped, _mapping

    from bench import answer_specific_original_target_v347 as C

    _, _, req, reply = _mapped()
    m = _mapping()
    m["evidence_ids"] = _evidence(req)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    P._validate_mappings(req, C.CompoundExceptionLiteralTruthRevalidation.model_validate(reply))
