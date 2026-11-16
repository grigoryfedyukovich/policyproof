"""Source-gap judgments bind to the frozen target; citations are not truth proofs."""

import copy

import pytest
from jsonschema import Draft202012Validator
from test_answer_specific_caveat_review_v1 import _scope_denial_case
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _custom_bundle

from bench import answer_specific_caveat_review_v1 as C
from bench import answer_specific_source_gap_review_v1 as G


def finding(req):
    return {
        "description": "An unreported helper or different route might exist.",
        "policy_evidence_ids": citations(req, "policy_text"),
        "context_evidence_ids": citations(req, "question") + citations(req, "scenario"),
    }


def cited(req):
    return {
        "reason": "Compare the exact question to the cited rule and reported facts.",
        "policy_evidence_ids": citations(req, "policy_text"),
        "context_evidence_ids": citations(req, "question") + citations(req, "scenario"),
    }


def reply(req, *, kind="unsupported_alternative", relation="faithful"):
    gap = {
        **cited(req),
        "kind": kind,
        "minimal_proposition": "Whether an unreported alternative is necessary to answer.",
    }
    reject = (
        kind in {"material_case_fact", "missing_necessary_rule", "unresolved"}
        or relation != "faithful"
    )
    if kind == "missing_necessary_rule":
        gap["needed_rule"] = "The source rule governing the deadline for this exact application."
    elif kind == "material_case_fact":
        gap["completions"] = [
            {
                **cited(req),
                "additional_facts": [f"The material condition is {v}."],
                "compatibility_reason": "This unreported condition does not contradict stated observations.",
                "answer": answer,
            }
            for v, answer in [("true", "yes"), ("false", "no")]
        ]
    return {
        "scope": {
            **cited(req),
            "assessed_proposition": req["lane_literal_target"]["yes_means"],
            "relation": relation,
        },
        "literal_truth": {**cited(req), "value": req["frozen_candidate"]["answer"]},
        "gaps": {k: copy.deepcopy(gap) for k in req["proposed_gaps"]},
        "decision": "reject" if reject else "retain",
    }


def prepared():
    bundle, prop, base = _custom_bundle()
    return bundle, prop, G.prepare_review_request(bundle, prop, [finding(base)])


@pytest.mark.parametrize(
    "kind",
    ["unsupported_alternative", "irrelevant_condition", "target_expansion", "resolved_by_source"],
)
def test_source_supported_nonmaterial_finding_can_retain_but_has_no_standalone_release(kind):
    bundle, prop, req = prepared()
    value = reply(req, kind=kind)
    Draft202012Validator(req["response_schema"]).validate(value)
    result = G.validate_review(bundle, prop, req, raw(value))
    assert result["status"] == "valid" and result["decision"] == "retain"
    assert result["release_authority"] is False
    G.verify_review_result(bundle, prop, req, result)
    changed = copy.deepcopy(result)
    changed["decision"] = "reject"
    with pytest.raises(ValueError, match="changed"):
        G.verify_review_result(bundle, prop, req, changed)


@pytest.mark.parametrize("relation", ["strengthened", "weakened", "ambiguous"])
def test_changed_assessed_target_blocks_even_when_gap_is_called_unsupported(relation):
    bundle, prop, req = prepared()
    result = G.validate_review(bundle, prop, req, raw(reply(req, relation=relation)))
    assert result["status"] == "valid" and result["decision"] == "reject"
    assert "scope." + relation in result["blockers"]


@pytest.mark.parametrize("kind", ["material_case_fact", "missing_necessary_rule", "unresolved"])
def test_genuine_information_gaps_block_and_opposite_completion_shape_is_required(kind):
    bundle, prop, req = prepared()
    value = reply(req, kind=kind)
    validator = Draft202012Validator(req["response_schema"])
    validator.validate(value)
    result = G.validate_review(bundle, prop, req, raw(value))
    assert result["status"] == "valid" and result["decision"] == "reject"
    value["decision"] = "retain"
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"
    if kind == "material_case_fact":
        value["gaps"]["g000"]["completions"][1]["answer"] = "yes"
        assert list(validator.iter_errors(value))
        assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"


@pytest.mark.parametrize(
    "mutation",
    ["omitted_gap", "extra_gap", "foreign_citation", "case_only_rule", "replacement_answer"],
)
def test_inventory_evidence_and_extra_fields_are_strict(mutation):
    bundle, prop, req = prepared()
    value = reply(req)
    if mutation == "omitted_gap":
        value["gaps"] = {}
    elif mutation == "extra_gap":
        value["gaps"]["g999"] = copy.deepcopy(value["gaps"]["g000"])
    elif mutation == "foreign_citation":
        value["scope"]["policy_evidence_ids"] = ["foreign"]
    elif mutation == "case_only_rule":
        value["gaps"]["g000"]["policy_evidence_ids"] = citations(req, "question")
    else:
        value["replacement_answer"] = "no"
    assert list(Draft202012Validator(req["response_schema"]).iter_errors(value))
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"


def test_request_reconstruction_rejects_resealed_target_scope_tampering():
    bundle, prop, req = prepared()
    changed = copy.deepcopy(req)
    changed["lane_literal_target"]["scope"] += " every imaginable future workaround"
    changed = G.legacy._seal({k: v for k, v in changed.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        G.verify_review_request(bundle, prop, changed)


def test_independent_branch_requires_the_exact_verified_native_witness():
    bundle, prop, native_req, value = _scope_denial_case()
    nv = C.validate_review(bundle, native_req, raw(value))
    assert nv["status"] == "valid", nv
    req = G.prepare_review_request(bundle, prop, [finding(native_req)])
    value = reply(req)
    value["gaps"]["g000"].update(kind="independent_decisive_branch", native_fact_ids=["a000"])
    Draft202012Validator(req["response_schema"]).validate(value)
    result = G.validate_review(bundle, prop, req, raw(value), native_review=(native_req, nv))
    assert result["status"] == "valid" and result["decision"] == "retain"
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"
    value["gaps"]["g000"]["native_fact_ids"] = ["a001"]
    assert (
        G.validate_review(bundle, prop, req, raw(value), native_review=(native_req, nv))["status"]
        == "invalid"
    )
