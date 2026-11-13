"""V3.5.1 derives empty-override N/A metadata in native code."""

import copy

import pytest
from test_answer_specific_original_target_v343 import answer_payload, citations, raw
from test_answer_specific_original_target_v344 import review_payload as literal_review_payload
from test_answer_specific_original_target_v350 import anchored_bundle

from bench import answer_specific_original_target_v351 as P


def prepared(*, with_override=False):
    if not with_override:
        _, _, _, _, _, bundle = anchored_bundle()
    else:
        # Start from the same anchored target and add one real source override before
        # rebuilding the applicability binding and proposal bundle.
        from test_answer_specific_original_target_v343 import bind_interpretation, reading
        from test_answer_specific_original_target_v350 import frozen, qualify

        from bench import answer_specific_applicability_qualification_v350 as A
        from bench import answer_specific_original_target_v350 as V350

        target_request, bound = frozen()
        rows = [
            reading(
                target_request,
                fit="preferred_contextual",
                scope="The exact interrupted-period entitlement target.",
            )
        ]
        rows[0]["proposition"] = copy.deepcopy(bound["target"])
        interp_req, interp = bind_interpretation(target_request, bound, rows, ambiguous=False)
        anchor_req, anchor = qualify(target_request, bound)
        app_req = A.prepare_applicability_request(target_request, bound, anchor_req, anchor)
        payload = {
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
                    "override_predicates": [
                        {
                            "description": "A separate paid-work override applies.",
                            "policy_evidence_ids": citations(target_request, "policy_text"),
                            "context_evidence_ids": citations(target_request, "scenario"),
                        }
                    ],
                }
            ],
            "other_conditions": [],
            "rationale": "Keep a real override distinct from the activation predicate.",
            "evidence_ids": citations(target_request, "policy_text")
            + citations(target_request, "question"),
        }
        app = A.validate_applicability_qualification(
            target_request, bound, anchor_req, anchor, app_req, raw(payload)
        )
        assert app["status"] == "valid", app
        bundle = V350.prepare_proposal_bundle(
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
    proposal = P.validate_proposal(
        bundle, "original", raw(answer_payload(bundle["requests"]["original"], "yes"))
    )
    assert proposal["status"] == "valid", proposal
    request = P.prepare_review_request(bundle, proposal)
    return bundle, proposal, request


def review_reply(request, *, with_override=False):
    reply = literal_review_payload(request, decision="retain", truth="yes")
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    old_truth = reply["literal_target_truth"]
    reply["literal_target_truth"] = {
        "value": "yes",
        "reason": old_truth["reason"],
        "evidence_ids": old_truth["evidence_ids"],
    }
    source_rows = [
        row for row in request["fact_catalog"] if row["origin"] == "source_applicability_condition"
    ]
    activation_ids = [
        row["fact_id"] for row in source_rows if row["source_role"] == "exception_activation"
    ]
    override_ids = [
        row["fact_id"] for row in source_rows if row["source_role"] == "exception_override"
    ]
    for row in source_rows:
        fact = reply["fact_assessments"][row["fact_id"]]
        fact.update(
            status="unknown",
            effect="answer_changes",
            role=row["source_role"],
            exception_id=row["source_exception_id"],
            source_fact_id=None,
            correspondence=None,
        )
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": activation_ids,
            "default_rule": {
                "status": "supported",
                "reason": "The ordinary covered-pay rule is source-supported.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "The source-defined training rule is supported.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                fact_id: {
                    "status": "no_reported_activation",
                    "reason": "The scenario does not establish the exact source activation predicate.",
                    "evidence_ids": context,
                }
                for fact_id in activation_ids
            },
        }
    }
    if with_override:
        reply["exception_assessments"]["e000"].update(
            override_fact_ids=override_ids,
            override_status="unreported",
            override_reason="The real override predicate is not established.",
            override_evidence_ids=policy + context,
        )
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply["diagnostic_semantics"] = {
        "selected_diagnostic": "individual_applicability",
        "comparability": "comparable",
        "reason": "The code-selected individual applicability diagnostic matches the literal eligibility layer.",
        "evidence_ids": policy + context,
    }
    return reply


def test_zero_override_response_schema_no_longer_requires_authored_na_fields():
    _, _, request = prepared()
    exc = request["response_schema"]["properties"]["exception_assessments"]["properties"]["e000"]
    constraints = exc["allOf"][-1]["properties"]
    assert constraints["override_status"] is False
    assert constraints["override_evidence_ids"] is False


def test_zero_override_fields_are_derived_and_need_no_scenario_citation():
    bundle, _, request = prepared()
    reply = review_reply(request)
    authored = reply["exception_assessments"]["e000"]
    assert not any(key.startswith("override_") for key in authored)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    derived = result["review"]["exception_assessments"]["e000"]
    assert derived["override_fact_ids"] == []
    assert derived["override_status"] == "not_applicable"
    assert derived["override_reason"].startswith("No override predicates exist")
    assert all(
        next(row for row in request["citation_catalog"] if row["citation_id"] == cid)["source"]
        == "policy_text"
        for cid in derived["override_evidence_ids"]
    )
    assert result["diagnostics"]["code_owned_not_applicable_overrides"] == ["e000"]


def test_model_authored_na_bookkeeping_is_rejected_for_zero_override_exception():
    bundle, _, request = prepared()
    reply = review_reply(request)
    reply["exception_assessments"]["e000"].update(
        override_fact_ids=[],
        override_status="not_applicable",
        override_reason="Reviewer supplied N/A bookkeeping.",
        override_evidence_ids=citations(request, "policy_text"),
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "must be omitted" in result["error"]


def test_real_override_still_requires_complete_source_and_context_assessment():
    bundle, _, request = prepared(with_override=True)
    reply = review_reply(request, with_override=True)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["diagnostics"]["code_owned_not_applicable_overrides"] == []

    missing = review_reply(request, with_override=True)
    missing["exception_assessments"]["e000"].pop("override_evidence_ids")
    failed = P.validate_review(bundle, request, raw(missing))
    assert failed["status"] == "invalid"
    assert "real override predicates require complete reviewer assessment" in failed["error"]


def test_v349_protocol_remains_distinct_and_historical_validator_unchanged():
    from bench import answer_specific_original_target_v349 as old

    assert P.REVIEW_PROTOCOL != old.REVIEW_PROTOCOL
    assert old.REVIEW_PROTOCOL == "answer-specific-clear-diagnostics-revalidation-v3.4.9"


@pytest.mark.parametrize(
    "field", ["override_fact_ids", "override_status", "override_reason", "override_evidence_ids"]
)
def test_explicit_null_is_not_omission(field):
    bundle, _, request = prepared()
    reply = review_reply(request)
    reply["exception_assessments"]["e000"][field] = None
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "must be omitted" in result["error"]


@pytest.mark.parametrize(
    "field,domain",
    [
        ("target_layer", "scenario"),
        ("diagnostic_semantics", "scenario"),
        ("reported_facts", "policy_text"),
        ("decisive_rule", "scenario"),
    ],
)
def test_direct_structural_validation_keeps_citation_guards(field, domain):
    bundle, _, request = prepared()
    reply = review_reply(request)
    reply[field]["evidence_ids"] = citations(request, domain)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "requires" in result["error"]


def test_real_override_cannot_lose_context_evidence():
    bundle, _, request = prepared(with_override=True)
    reply = review_reply(request, with_override=True)
    reply["exception_assessments"]["e000"]["override_evidence_ids"] = citations(
        request, "policy_text"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "exception override requires question/scenario evidence" in result["error"]


def test_fact_roles_remain_code_owned_with_derived_overrides():
    bundle, _, request = prepared()
    reply = review_reply(request)
    reply["fact_assessments"]["a000"]["role"] = "ordinary_prerequisite"
    reply["fact_assessments"]["a000"]["exception_id"] = None
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "role/exception identity is code-owned" in result["error"]
