"""Predicate-specific caveat materiality controls layered on V3.5.3."""

import copy

import pytest
from jsonschema import Draft202012Validator
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v351 import review_reply as v351_review_reply
from test_answer_specific_original_target_v353 import _custom_bundle, _review_base

from bench import answer_specific_caveat_review_v1 as C
from bench import answer_specific_original_target_v353 as V353
from bench import answer_specific_review as legacy


def _assessment(request, fact_id, role, *, invariance=False):
    notice = next(
        row
        for row in request["source_caveat_presentation"]["notices"]
        if row["notice_id"] == fact_id
    )
    substantive = role in {
        "explicit_prerequisite",
        "explicit_exception",
        "explicit_scope_restriction",
    }
    result = {
        "role": role,
        "predicate_id": notice["code_owned_predicate_id"] if substantive else None,
        "predicate_link_evidence_ids": (
            list(notice["policy_evidence_ids"]) + list(notice["context_evidence_ids"])
            if substantive
            else []
        ),
        "role_evidence_ids": list(notice["policy_evidence_ids"]),
        "invariance_basis": "independent_decisive_branch" if invariance else None,
        "invariance_evidence_ids": (
            list(notice["policy_evidence_ids"]) + list(notice["context_evidence_ids"])
            if invariance
            else []
        ),
        "reason": "Classify the notice from its exact cited source role and questioned predicate.",
    }
    return result


def _one_ordinary(*, answer="yes"):
    bundle, proposal, base = _custom_bundle(ordinary=1, answer=answer)
    request = C.prepare_review_request(bundle, proposal)
    return bundle, proposal, base, request


def test_opt_in_wrapper_leaves_current_v353_request_and_hash_unchanged():
    bundle, proposal, base, request = _one_ordinary()
    rebuilt = V353.prepare_review_request(bundle, proposal)

    assert rebuilt == base
    assert request["base_v353_request_sha256"] == base["request_sha256"]
    assert request["request_sha256"] != base["request_sha256"]
    assert request["source_caveat_profile"]
    C.verify_review_request(bundle, request)


def test_contextual_procedural_caveat_can_retain_only_with_positive_invariance_justification():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request)
    reply["fact_assessments"]["a000"]["effect"] = "answer_invariant"
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "contextual_procedural_note", invariance=True)
    }

    validator = Draft202012Validator(request["response_schema"])
    assert not list(validator.iter_errors(reply))
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "yes"
    assert result["blockers"] == []

    missing_basis = copy.deepcopy(reply)
    missing_basis["source_caveat_assessments"]["a000"]["invariance_basis"] = None
    missing_basis["source_caveat_assessments"]["a000"]["invariance_evidence_ids"] = []
    result = C.validate_review(bundle, request, raw(missing_basis))
    assert result["status"] == "invalid"
    assert "positive invariance basis" in result["error"]


def test_contextual_warning_cannot_manufacture_a_substantive_unknown_prerequisite():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request, decision="reject")
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "contextual_procedural_note")
    }

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result["operational_reason"] == "caveat_contract_invalid"
    assert "cannot manufacture" in result["error"]


@pytest.mark.parametrize("role", ["contextual_procedural_note", "unresolved_source_role"])
@pytest.mark.parametrize("field", ["predicate_id", "predicate_link_evidence_ids"])
def test_published_schema_rejects_non_substantive_predicate_links(role, field):
    bundle, _, _, request = _one_ordinary()
    reply = _review_base(request, decision="reject")
    assessment = _assessment(request, "a000", role)
    notice = request["source_caveat_presentation"]["notices"][0]
    assessment[field] = (
        notice["code_owned_predicate_id"]
        if field == "predicate_id"
        else list(notice["policy_evidence_ids"])
    )
    reply["source_caveat_assessments"] = {"a000": assessment}
    assert list(Draft202012Validator(request["response_schema"]).iter_errors(reply))
    assert C.validate_review(bundle, request, raw(reply))["status"] == "invalid"


def test_explicit_jurisdiction_scope_restriction_with_unknown_applicability_stays_abstain():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request, decision="reject")
    reply["fact_assessments"]["a000"]["effect"] = "answer_changes"
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "explicit_scope_restriction")
    }

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "abstain"
    assert any(item["fact_id"] == "a000" for item in result["blockers"])

    unsafe = copy.deepcopy(reply)
    unsafe["fact_assessments"]["a000"]["effect"] = "procedure_only"
    unsafe["decision"] = "retain"
    result = C.validate_review(bundle, request, raw(unsafe))
    assert result["status"] == "invalid"
    assert "scope restriction" in result["error"]


def test_missing_case_fact_or_unresolved_source_role_remains_unknown_and_blocks():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request, decision="reject")
    reply["fact_assessments"]["a000"]["status"] = "unknown"
    reply["fact_assessments"]["a000"]["effect"] = "unresolved"
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "unresolved_source_role")
    }

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "abstain"

    guessed = copy.deepcopy(reply)
    guessed["fact_assessments"]["a000"]["status"] = "established_false"
    result = C.validate_review(bundle, request, raw(guessed))
    assert result["status"] == "invalid"
    assert "must remain unknown" in result["error"]


def test_substantive_role_requires_exact_predicate_specific_source_and_context_link():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request, decision="reject")
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "explicit_prerequisite")
    }

    changed = copy.deepcopy(reply)
    changed["source_caveat_assessments"]["a000"]["predicate_id"] = "different-predicate"
    assert list(Draft202012Validator(request["response_schema"]).iter_errors(changed))
    result = C.validate_review(bundle, request, raw(changed))
    assert result["status"] == "invalid"

    changed = copy.deepcopy(reply)
    changed["source_caveat_assessments"]["a000"]["predicate_link_evidence_ids"] = list(
        request["source_caveat_presentation"]["notices"][0]["policy_evidence_ids"]
    )
    assert list(Draft202012Validator(request["response_schema"]).iter_errors(changed))
    result = C.validate_review(bundle, request, raw(changed))
    assert result["status"] == "invalid"


def test_scope_reinterpretation_and_presentation_tampering_fail_before_review():
    bundle, _, _, request = _one_ordinary(answer="yes")

    changed = copy.deepcopy(request)
    changed["lane_literal_target"]["scope"] += " widened"
    changed = legacy._seal({k: v for k, v in changed.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        C.verify_review_request(bundle, changed)

    changed = copy.deepcopy(request)
    changed["source_caveat_presentation"]["notices"][0]["description"] += " changed"
    changed = legacy._seal({k: v for k, v in changed.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        C.verify_review_request(bundle, changed)


def _exception_caveat_assessments(request):
    return {
        notice["notice_id"]: _assessment(
            request,
            notice["notice_id"],
            "explicit_exception"
            if notice["compiler_role"] in {"exception_activation", "exception_override"}
            else "explicit_prerequisite",
        )
        for notice in request["source_caveat_presentation"]["notices"]
    }


def _wrapped_exception_case(*, ordinary=0, overrides=0):
    bundle, proposal, _ = _custom_bundle(
        ordinary=ordinary, activations=1, overrides=overrides, answer="yes"
    )
    request = C.prepare_review_request(bundle, proposal)
    reply = v351_review_reply(request, with_override=bool(overrides))
    reply["source_caveat_assessments"] = _exception_caveat_assessments(request)
    return bundle, proposal, request, reply


def test_zero_override_exception_canonicalization_retains_verifies_and_resolves():
    bundle, proposal, request, reply = _wrapped_exception_case()
    authored = reply["exception_assessments"]["e000"]
    assert not any(key.startswith("override_") for key in authored)

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "retain"
    assert result["released_answer"] == "yes"
    derived = result["review"]["exception_assessments"]["e000"]
    assert derived["override_fact_ids"] == []
    assert derived["override_status"] == "not_applicable"
    assert derived["override_reason"].startswith("No override predicates exist")
    assert result["diagnostics"]["code_owned_not_applicable_overrides"] == ["e000"]

    C.verify_review_result(bundle, request, result)
    resolved = C.resolve_lanes(
        bundle,
        {"original": proposal},
        {"original": (request, result)},
    )
    assert resolved["original_target_primary"]["status"] == "binary"
    assert resolved["original_target_primary"]["answer"] == "yes"
    assert resolved["lanes"][0]["review_state"] == "retained"


def test_zero_override_exception_canonicalization_preserves_valid_rejection():
    bundle, proposal, request, reply = _wrapped_exception_case(ordinary=1)
    reply["decision"] = "reject"
    reply["literal_target_truth"]["value"] = "undetermined"
    reply["applicability"]["individual_applicability"] = "undetermined"

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "reject"
    assert result["released_answer"] == "abstain"
    assert result["review"]["exception_assessments"]["e000"]["override_status"] == (
        "not_applicable"
    )
    C.verify_review_result(bundle, request, result)

    resolved = C.resolve_lanes(
        bundle,
        {"original": proposal},
        {"original": (request, result)},
    )
    assert resolved["original_target_primary"]["status"] == "review_rejected"
    assert resolved["lanes"][0]["review_state"] == "rejected"


def test_zero_override_exception_still_rejects_authored_na_bookkeeping():
    bundle, _, request, reply = _wrapped_exception_case()
    reply["exception_assessments"]["e000"].update(
        override_fact_ids=[],
        override_status="not_applicable",
        override_reason="Reviewer supplied N/A bookkeeping.",
        override_evidence_ids=citations(request, "policy_text"),
    )
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "must be omitted" in result["error"]


def test_real_override_exception_remains_reviewer_authored_and_valid():
    bundle, _, request, reply = _wrapped_exception_case(overrides=1)
    authored = reply["exception_assessments"]["e000"]
    assert authored["override_fact_ids"] == ["a001"]
    assert authored["override_status"] == "unreported"

    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["diagnostics"]["code_owned_not_applicable_overrides"] == []
    assert result["review"]["exception_assessments"]["e000"]["override_fact_ids"] == ["a001"]


def _scope_denial_case(*, overrides=1):
    bundle, proposal, _ = _custom_bundle(
        ordinary=1, activations=1, overrides=overrides, answer="no"
    )
    request = C.prepare_review_request(bundle, proposal)
    reply = v351_review_reply(request, with_override=bool(overrides))
    policy = citations(request, "policy_text")
    evidence = policy + citations(request, "scenario")
    reply["literal_target_truth"]["value"] = "no"
    reply["applicability"]["individual_applicability"] = "no"
    reply["fact_assessments"]["a000"].update(status="unknown", effect="answer_invariant")
    reply["fact_assessments"]["a001"]["status"] = "established_true"
    profile = reply["exception_assessments"]["e000"]
    profile["activation_evidence"]["a001"]["status"] = "predicate_specific_true"
    if overrides:
        reply["fact_assessments"]["a002"]["status"] = "established_false"
        profile["override_status"] = "reported_false"
    reply["alternative_bases"] = {
        "status": "covered",
        "reason": "The independently active restriction denies the exact use under either scope value.",
        "evidence_ids": evidence,
    }
    reply["decisive_negative_branch"] = {
        "status": "supported",
        "route_kind": "exception_denial",
        "reason": "The restriction is active and no override applies.",
        "evidence_ids": evidence,
        "exception_id": "e000",
        "activation_fact_ids": ["a001"],
        "override_fact_ids": ["a002"] if overrides else [],
    }
    reply["branch_materiality"] = {
        "a000": {
            "if_true": "no_still_holds",
            "if_false": "no_still_holds",
            "reason": "The independent restriction denies the use under both values.",
            "evidence_ids": evidence,
        }
    }
    reply["source_caveat_assessments"] = _exception_caveat_assessments(request)
    reply["source_caveat_assessments"]["a000"] = _assessment(
        request, "a000", "explicit_scope_restriction", invariance=True
    )
    return bundle, proposal, request, reply


@pytest.mark.parametrize("overrides", [0, 1])
def test_unknown_ordinary_scope_retains_no_only_under_established_independent_exception(overrides):
    bundle, proposal, request, reply = _scope_denial_case(overrides=overrides)
    Draft202012Validator(request["response_schema"]).validate(reply)
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["released_answer"] == "no"
    assert result["blockers"] == []
    assert result["review"]["fact_assessments"]["a000"]["status"] == "unknown"
    assert result["review"]["source_caveat_assessments"]["a000"]["role"] == (
        "explicit_scope_restriction"
    )
    C.verify_review_result(bundle, request, result)
    resolution = C.resolve_lanes(bundle, {"original": proposal}, {"original": (request, result)})
    assert resolution["original_target_primary"]["answer"] == "no"


@pytest.mark.parametrize(
    "mutation",
    [
        "activation_unknown",
        "override_unknown",
        "override_granted",
        "route_unresolved",
        "direct_denial",
        "missing_branch",
        "counterfactual_changes",
        "counterfactual_unresolved",
        "wrong_fact",
        "missing_basis",
        "different_basis",
        "missing_policy_evidence",
        "alternatives_unresolved",
        "procedure_only",
    ],
)
def test_scope_invariance_cannot_bypass_an_unestablished_or_incomplete_denial(mutation):
    bundle, _, request, reply = _scope_denial_case()
    branch = reply["decisive_negative_branch"]
    caveat = reply["source_caveat_assessments"]["a000"]
    profile = reply["exception_assessments"]["e000"]
    if mutation == "activation_unknown":
        reply["fact_assessments"]["a001"]["status"] = "unknown"
        profile["activation_evidence"]["a001"]["status"] = "no_reported_activation"
    elif mutation in {"override_unknown", "override_granted"}:
        reply["fact_assessments"]["a002"]["status"] = (
            "unknown" if mutation == "override_unknown" else "established_true"
        )
        profile["override_status"] = (
            "unreported" if mutation == "override_unknown" else "reported_true"
        )
    elif mutation == "route_unresolved":
        branch["status"] = "unresolved"
    elif mutation == "direct_denial":
        branch.update(
            route_kind="direct_denial",
            exception_id=None,
            activation_fact_ids=[],
            override_fact_ids=[],
        )
    elif mutation == "missing_branch":
        reply["decisive_negative_branch"] = None
    elif mutation == "counterfactual_changes":
        reply["branch_materiality"]["a000"]["if_true"] = "could_change"
    elif mutation == "counterfactual_unresolved":
        reply["branch_materiality"]["a000"]["if_false"] = "unresolved"
    elif mutation == "wrong_fact":
        reply["branch_materiality"]["a001"] = reply["branch_materiality"].pop("a000")
    elif mutation == "missing_basis":
        caveat.update(invariance_basis=None, invariance_evidence_ids=[])
    elif mutation == "different_basis":
        caveat["invariance_basis"] = "scope_nonapplicability"
    elif mutation == "missing_policy_evidence":
        caveat["invariance_evidence_ids"] = citations(request, "scenario")
    elif mutation == "alternatives_unresolved":
        reply["alternative_bases"]["status"] = "unresolved"
    elif mutation == "procedure_only":
        reply["fact_assessments"]["a000"]["effect"] = "procedure_only"
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid", result
    assert result.get("released_answer") not in {"yes", "no"}


def test_unknown_scope_of_selected_exception_cannot_borrow_ordinary_invariance():
    bundle, _, request, reply = _scope_denial_case()
    reply["fact_assessments"]["a001"].update(status="unknown", effect="answer_invariant")
    reply["exception_assessments"]["e000"]["activation_evidence"]["a001"]["status"] = (
        "no_reported_activation"
    )
    reply["source_caveat_assessments"]["a001"] = _assessment(
        request, "a001", "explicit_scope_restriction", invariance=True
    )
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert result.get("released_answer") not in {"yes", "no"}


def test_unknown_scope_cannot_use_no_witness_for_yes():
    bundle, _, _, request = _one_ordinary(answer="yes")
    reply = _review_base(request)
    reply["fact_assessments"]["a000"]["effect"] = "answer_invariant"
    reply["source_caveat_assessments"] = {
        "a000": _assessment(request, "a000", "explicit_scope_restriction", invariance=True)
    }
    result = C.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "scope restriction" in result["error"]
