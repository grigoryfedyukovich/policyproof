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
    assert result["review"]["exception_assessments"]["e000"]["override_fact_ids"] == [
        "a001"
    ]
