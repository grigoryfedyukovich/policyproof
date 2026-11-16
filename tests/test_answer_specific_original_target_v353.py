"""V3.5.3 makes valid uncertainty encodings explicit without relaxing gates."""

import copy

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from test_answer_specific_original_target_v343 import (
    answer_payload,
    bind_interpretation,
    citations,
    raw,
    reading,
)
from test_answer_specific_original_target_v344 import review_payload as literal_review_payload
from test_answer_specific_original_target_v350 import frozen, qualify
from test_answer_specific_original_target_v352 import prepared as v352_prepared

from bench import answer_specific_applicability_qualification_v350 as A
from bench import answer_specific_original_target_v352 as V352
from bench import answer_specific_original_target_v353 as P


@pytest.mark.parametrize(
    "kind,ids,operator,exception,valid",
    [
        ("unmapped", [], "none", None, True),
        ("unmapped", ["a000"], "none", None, False),
        ("unmapped", [], "single", None, False),
        ("unmapped", [], "none", "e000", False),
        ("atomic", ["a000"], "single", None, True),
        ("atomic", [], "single", None, False),
        ("atomic", ["a000", "a001"], "single", None, False),
        ("atomic", ["a000"], "none", None, False),
        ("compound", ["a000", "a001"], "all_of", None, True),
        ("compound", ["a000", "a001"], "any_of", None, True),
        ("compound", ["a000", "a001"], "none", None, False),
        ("compound", ["a000", "a001"], "single", None, False),
        ("compound", ["a000"], "all_of", None, False),
        ("compound", ["a000", "a000"], "all_of", None, False),
    ],
)
def test_noncomplete_mapping_shape_agrees_between_published_schema_and_native_model(
    kind, ids, operator, exception, valid
):
    _, _, request = _custom_bundle(ordinary=3, uncertainty="Several source facts are unreported.")
    schema = request["response_schema"]["$defs"]["CandidateUncertaintyMapping"]
    value = {
        "mapping_kind": kind,
        "source_fact_ids": ids,
        "operator": operator,
        "exception_id": exception,
        "status": "partial",
        "residual_uncertainty": "The candidate uncertainty is not fully mapped.",
        "reason": "Keep non-complete mapping structure explicit.",
        "evidence_ids": _mapping_evidence(request),
    }
    assert (not list(Draft202012Validator(schema).iter_errors(value))) == valid
    if valid:
        P.compound.CandidateUncertaintyMapping.model_validate(value)
    else:
        with pytest.raises(ValidationError):
            P.compound.CandidateUncertaintyMapping.model_validate(value)


def test_mapping_defaults_remain_valid_only_for_unmapped_uncertainty():
    _, _, request = _custom_bundle(ordinary=1, uncertainty="One fact is unreported.")
    schema = request["response_schema"]["$defs"]["CandidateUncertaintyMapping"]
    validator = Draft202012Validator(schema)
    value = {
        "mapping_kind": "unmapped",
        "status": "unsupported",
        "reason": "No exact source correspondence is claimed.",
        "evidence_ids": _mapping_evidence(request),
    }
    validator.validate(value)
    P.compound.CandidateUncertaintyMapping.model_validate(value)
    for kind in ["atomic", "compound"]:
        bad = {**value, "mapping_kind": kind}
        assert list(validator.iter_errors(bad))
        with pytest.raises(ValidationError):
            P.compound.CandidateUncertaintyMapping.model_validate(bad)


def _custom_bundle(*, ordinary=0, activations=0, overrides=0, answer="yes", uncertainty=None):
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

    ordinary_conditions = [
        {
            "description": f"Ordinary source prerequisite {index} is satisfied.",
            "policy_evidence_ids": citations(target_request, "policy_text"),
            "context_evidence_ids": citations(target_request, "scenario"),
        }
        for index in range(ordinary)
    ]
    exceptions = []
    if activations:
        exceptions = [
            {
                "description": "A source-defined restriction applies only when every activator holds.",
                "policy_evidence_ids": citations(target_request, "policy_text"),
                "activation_predicates": [
                    {
                        "description": f"Restriction activation predicate {index} holds.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    }
                    for index in range(activations)
                ],
                "override_predicates": [
                    {
                        "description": f"Restriction override predicate {index} is granted.",
                        "policy_evidence_ids": citations(target_request, "policy_text"),
                        "context_evidence_ids": citations(target_request, "scenario"),
                    }
                    for index in range(overrides)
                ],
            }
        ]
    app_payload = {
        "ordinary_conditions": ordinary_conditions,
        "exceptions": exceptions,
        "other_conditions": [],
        "rationale": "Keep every source prerequisite, restriction activator and override distinct.",
        "evidence_ids": citations(target_request, "policy_text")
        + citations(target_request, "question"),
    }
    app = A.validate_applicability_qualification(
        target_request, bound, anchor_req, anchor, app_req, raw(app_payload)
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
    proposal = P.validate_proposal(
        bundle,
        "original",
        raw(answer_payload(bundle["requests"]["original"], answer, uncertainty=uncertainty)),
    )
    assert proposal["status"] == "valid", proposal
    request = P.prepare_review_request(bundle, proposal)
    return bundle, proposal, request


def _review_base(request, *, decision="retain", truth=None):
    candidate = request["frozen_candidate"]["answer"]
    reply = literal_review_payload(request, decision=decision, truth=truth or candidate)
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    old_truth = reply["literal_target_truth"]
    reply["literal_target_truth"] = {
        "value": truth or candidate,
        "reason": old_truth["reason"],
        "evidence_ids": old_truth["evidence_ids"],
    }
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
                effect="answer_invariant",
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
    reply["exception_assessments"] = {}
    reply["candidate_uncertainty_mappings"] = {}
    reply["decisive_negative_branch"] = None
    reply["branch_materiality"] = {}
    reply["diagnostic_semantics"] = {
        "selected_diagnostic": "individual_applicability",
        "comparability": "comparable",
        "reason": "The selected diagnostic matches the exact literal eligibility target.",
        "evidence_ids": policy + context,
    }
    return reply


def _mapping_evidence(request):
    return citations(request, "policy_text") + citations(request, "scenario")


def _inactive_exception_reply(request):
    reply = _review_base(request)
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    activation = [
        row["fact_id"]
        for row in request["fact_catalog"]
        if row.get("source_role") == "exception_activation"
    ]
    assert activation == ["a000", "a001"]
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": activation,
            "default_rule": {
                "status": "supported",
                "reason": "The source default rule is supported.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "The source restriction is supported.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                "a000": {
                    "status": "no_reported_activation",
                    "reason": "The first atomic activator remains unreported.",
                    "evidence_ids": context,
                },
                "a001": {
                    "status": "predicate_specific_false",
                    "reason": "The second required activator is explicitly false.",
                    "evidence_ids": context,
                },
            },
        }
    }
    reply["fact_assessments"]["a001"]["status"] = "established_false"
    reply["fact_assessments"]["u000"].update(status="unknown", effect="answer_invariant")
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "unmapped",
            "source_fact_ids": [],
            "operator": "none",
            "exception_id": None,
            "status": "unsupported",
            "residual_uncertainty": "The atomic uncertainty is not the whole restriction conjunction.",
            "reason": "Preserve the atomic unknown without claiming whole-expression identity.",
            "evidence_ids": _mapping_evidence(request),
        }
    }
    return reply


def _ordinary_partial_reply(request):
    reply = _review_base(request, truth="no")
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    ordinary = [
        row["fact_id"]
        for row in request["fact_catalog"]
        if row.get("source_role") == "ordinary_prerequisite"
    ]
    assert ordinary == ["a000", "a001", "a002"]
    reply["literal_target_truth"]["value"] = "no"
    reply["applicability"]["individual_applicability"] = "no"
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "compound",
            "source_fact_ids": ordinary,
            "operator": "all_of",
            "exception_id": None,
            "status": "partial",
            "residual_uncertainty": (
                "All three ordinary prerequisites remain individually unreported; "
                "the independent direct denial is assessed separately."
            ),
            "reason": "This is a non-complete ordinary correspondence, not exception delegation.",
            "evidence_ids": policy + context,
        }
    }
    reply["decisive_negative_branch"] = {
        "status": "supported",
        "route_kind": "direct_denial",
        "exception_id": None,
        "activation_fact_ids": [],
        "override_fact_ids": [],
        "reason": "A separately established source denial independently decides the negative answer.",
        "evidence_ids": policy + context,
    }
    reply["branch_materiality"] = {
        fact_id: {
            "if_true": "no_still_holds",
            "if_false": "no_still_holds",
            "reason": "Either value leaves the independently established denial decisive.",
            "evidence_ids": policy + context,
        }
        for fact_id in ordinary
    }
    return reply


def test_v353_is_opt_in_and_v352_protocol_identity_is_unchanged():
    bundle, proposal, old_request, old_reply = v352_prepared(established=True)
    request = P.prepare_review_request(bundle, proposal)
    assert P.REVIEW_PROTOCOL != V352.REVIEW_PROTOCOL
    assert V352.REVIEW_PROTOCOL == "answer-specific-source-correspondence-revalidation-v3.5.2"
    assert old_request["request_sha256"] != request["request_sha256"]
    assert P.validate_review(bundle, request, raw(old_reply))["status"] == "valid"


def test_partial_residual_is_required_nonnull_nonempty_in_published_schema_and_native_model():
    bundle, proposal, _, reply = v352_prepared()
    request = P.prepare_review_request(bundle, proposal)
    reply["candidate_uncertainty_mappings"]["u000"].update(status="partial")
    validator = Draft202012Validator(request["response_schema"])

    for value in (None, ""):
        bad = copy.deepcopy(reply)
        bad["candidate_uncertainty_mappings"]["u000"]["residual_uncertainty"] = value
        assert list(validator.iter_errors(bad))
        result = P.validate_review(bundle, request, raw(bad))
        assert result["status"] == "invalid"
        assert result["operational_reason"] == "v353_schema_invalid"

    good = copy.deepcopy(reply)
    good["candidate_uncertainty_mappings"]["u000"]["residual_uncertainty"] = (
        "The ordinary fact remains unreported and materially unresolved."
    )
    assert not list(validator.iter_errors(good))
    result = P.validate_review(bundle, request, raw(good))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "reject"


def test_inactive_exception_can_retain_yes_while_atomic_unknown_stays_visible_and_unmapped():
    bundle, _, request = _custom_bundle(
        activations=2,
        answer="yes",
        uncertainty="Whether the first restriction activator holds.",
    )
    reply = _inactive_exception_reply(request)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"
    assert result["review"]["fact_assessments"]["u000"]["status"] == "unknown"
    assert result["review"]["candidate_uncertainty_mappings"]["u000"]["status"] == "unsupported"


def test_false_conjunction_does_not_turn_unknown_atom_false_or_permit_false_complete_identity():
    bundle, _, request = _custom_bundle(
        activations=2,
        answer="yes",
        uncertainty="Whether the first restriction activator holds.",
    )
    reply = _inactive_exception_reply(request)
    reply["candidate_uncertainty_mappings"]["u000"] = {
        "mapping_kind": "compound",
        "source_fact_ids": ["a000", "a001"],
        "operator": "all_of",
        "exception_id": "e000",
        "status": "supported_complete",
        "residual_uncertainty": None,
        "reason": "Deliberately invalid whole-expression equivalence regression fixture.",
        "evidence_ids": _mapping_evidence(request),
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v353_contract_invalid"
    assert "complete correspondence disagrees with mapped expression status" in result["error"]
    assert reply["fact_assessments"]["u000"]["status"] == "unknown"


def test_material_unknown_in_active_restriction_cannot_be_hidden_by_forced_binary_yes():
    bundle, _, request = _custom_bundle(
        activations=2,
        answer="yes",
        uncertainty="Whether the first restriction activator holds.",
    )
    reply = _inactive_exception_reply(request)
    reply["fact_assessments"]["a001"]["status"] = "established_true"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a001"]["status"] = (
        "predicate_specific_true"
    )
    reply["fact_assessments"]["u000"]["effect"] = "answer_changes"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v353_gate_inconsistency"


def test_partial_multiordinary_mapping_with_independent_denial_can_retain_no():
    bundle, _, request = _custom_bundle(
        ordinary=3,
        answer="no",
        uncertainty="Whether the three ordinary compliance prerequisites are all satisfied.",
    )
    reply = _ordinary_partial_reply(request)
    validator = Draft202012Validator(request["response_schema"])
    assert not list(validator.iter_errors(reply))
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "no"
    assert result["review"]["candidate_uncertainty_mappings"]["u000"]["status"] == "partial"


def test_partial_multiordinary_null_residual_remains_invalid_in_schema_and_native_validation():
    bundle, _, request = _custom_bundle(
        ordinary=3,
        answer="no",
        uncertainty="Whether the three ordinary compliance prerequisites are all satisfied.",
    )
    reply = _ordinary_partial_reply(request)
    reply["candidate_uncertainty_mappings"]["u000"]["residual_uncertainty"] = None
    assert list(Draft202012Validator(request["response_schema"]).iter_errors(reply))
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v353_schema_invalid"


def test_partial_multiordinary_mapping_inherits_no_materiality_waiver():
    bundle, _, request = _custom_bundle(
        ordinary=3,
        answer="no",
        uncertainty="Whether the three ordinary compliance prerequisites are all satisfied.",
    )
    reply = _ordinary_partial_reply(request)
    reply["branch_materiality"]["a001"]["if_true"] = "could_change"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "v353_gate_inconsistency"


def test_supported_complete_ordinary_atomic_identity_path_is_preserved():
    bundle, proposal, _, reply = v352_prepared(established=True)
    request = P.prepare_review_request(bundle, proposal)
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"
    mapping = result["review"]["candidate_uncertainty_mappings"]["u000"]
    assert mapping["source_fact_ids"] == ["a000"]
    assert mapping["status"] == "supported_complete"


def test_supported_complete_ordinary_compound_substitution_stays_invalid():
    bundle, _, request = _custom_bundle(
        ordinary=3,
        answer="no",
        uncertainty="Whether the three ordinary compliance prerequisites are all satisfied.",
    )
    reply = _ordinary_partial_reply(request)
    reply["candidate_uncertainty_mappings"]["u000"].update(
        status="supported_complete", residual_uncertainty=None
    )
    assert list(Draft202012Validator(request["response_schema"]).iter_errors(reply))
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"


def test_inactive_restriction_with_unrelated_unreported_override_still_retains_yes():
    bundle, _, request = _custom_bundle(activations=1, overrides=1, answer="yes")
    reply = _review_base(request)
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    reply["fact_assessments"]["a000"]["status"] = "established_false"
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": ["a000"],
            "override_fact_ids": ["a001"],
            "default_rule": {
                "status": "supported",
                "reason": "The ordinary route is source-supported.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "The restriction is source-supported.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                "a000": {
                    "status": "predicate_specific_false",
                    "reason": "The restricted condition is explicitly absent.",
                    "evidence_ids": context,
                }
            },
            "override_status": "unreported",
            "override_reason": "The unrelated grant remains unreported.",
            "override_evidence_ids": policy + context,
        }
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"


def test_unknown_ordinary_identity_with_independent_denial_retains_no_without_waiver():
    bundle, _, request = _custom_bundle(
        ordinary=1,
        answer="no",
        uncertainty="Whether the ordinary purpose prerequisite holds.",
    )
    reply = _review_base(request, truth="no")
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    reply["literal_target_truth"]["value"] = "no"
    reply["applicability"]["individual_applicability"] = "no"
    reply["fact_assessments"]["a000"].update(status="unknown", effect="answer_invariant")
    reply["fact_assessments"]["u000"].update(status="unknown", effect="answer_invariant")
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "atomic",
            "source_fact_ids": ["a000"],
            "operator": "single",
            "exception_id": None,
            "status": "supported_complete",
            "residual_uncertainty": None,
            "reason": "The candidate uncertainty is exactly the one ordinary source prerequisite.",
            "evidence_ids": policy + context,
        }
    }
    reply["decisive_negative_branch"] = {
        "status": "supported",
        "route_kind": "direct_denial",
        "exception_id": None,
        "activation_fact_ids": [],
        "override_fact_ids": [],
        "reason": "A separately established denial decides the negative answer.",
        "evidence_ids": policy + context,
    }
    reply["branch_materiality"] = {
        "a000": {
            "if_true": "no_still_holds",
            "if_false": "no_still_holds",
            "reason": "Either purpose value leaves the independent denial decisive.",
            "evidence_ids": policy + context,
        }
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "no"


def test_unreported_override_on_activated_restriction_yields_valid_rejection_of_provisional_no():
    bundle, _, request = _custom_bundle(activations=1, overrides=1, answer="no")
    reply = _review_base(request, decision="reject", truth="undetermined")
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    reply["literal_target_truth"]["value"] = "undetermined"
    reply["applicability"]["individual_applicability"] = "undetermined"
    reply["fact_assessments"]["a000"]["status"] = "established_true"
    reply["exception_assessments"] = {
        "e000": {
            "activation_fact_ids": ["a000"],
            "override_fact_ids": ["a001"],
            "default_rule": {
                "status": "supported",
                "reason": "The ordinary route is source-supported.",
                "evidence_ids": policy,
            },
            "exception_rule": {
                "status": "supported",
                "reason": "The restriction is source-supported.",
                "evidence_ids": policy,
            },
            "activation_evidence": {
                "a000": {
                    "status": "predicate_specific_true",
                    "reason": "The restriction activation is explicit.",
                    "evidence_ids": context,
                }
            },
            "override_status": "unreported",
            "override_reason": "The grant/permission override is not reported either way.",
            "override_evidence_ids": policy + context,
        }
    }
    reply["decisive_negative_branch"] = {
        "status": "unresolved",
        "route_kind": "exception_denial",
        "exception_id": "e000",
        "activation_fact_ids": ["a000"],
        "override_fact_ids": ["a001"],
        "reason": "The restriction activates, but the unreported grant prevents a decisive denial.",
        "evidence_ids": policy + context,
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "reject"
    assert result["released_answer"] == "abstain"
    assert any(item["blocker_id"] == "negative_branch.unestablished" for item in result["blockers"])


def test_material_unknown_active_restriction_can_be_validly_rejected_to_abstention():
    bundle, _, request = _custom_bundle(
        activations=2,
        answer="yes",
        uncertainty="Whether the first restriction activator holds.",
    )
    reply = _inactive_exception_reply(request)
    reply["fact_assessments"]["a001"]["status"] = "established_true"
    reply["exception_assessments"]["e000"]["activation_evidence"]["a001"]["status"] = (
        "predicate_specific_true"
    )
    reply["fact_assessments"]["u000"]["effect"] = "answer_changes"
    reply["decision"] = "reject"
    reply["literal_target_truth"]["value"] = "undetermined"
    reply["applicability"]["individual_applicability"] = "undetermined"
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "reject"
    assert result["released_answer"] == "abstain"
    assert any(item["kind"] == "materiality" for item in result["blockers"])
