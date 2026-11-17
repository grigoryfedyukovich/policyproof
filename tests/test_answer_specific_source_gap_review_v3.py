"""Primitive gap proofs preserve raw capture and all existing release blockers."""

import copy

import pytest
from jsonschema import Draft202012Validator
from test_answer_specific_materiality_witness_v1 import context as context
from test_answer_specific_materiality_witness_v1 import graph, witness
from test_answer_specific_original_target_v343 import raw
from test_answer_specific_source_gap_review_v1 import cited, finding
from test_answer_specific_source_gap_review_v1 import reply as old_reply
from test_answer_specific_source_gap_review_v2 import _with_v2_fields

from bench import answer_specific_materiality_witness_v1 as W
from bench import answer_specific_source_gap_review_v3 as G


def prepared(context, *, registered=True):
    bundle, prop, req, nv = context
    model = W.freeze_model(bundle, graph(req)) if registered else None
    binding = None if model is None else (model, model["model_sha256"])
    request = G.prepare_review_request(bundle, prop, [finding(req)], materiality_binding=binding)
    return bundle, prop, request, binding, (req, nv)


def material_reply(request, binding):
    value = _with_v2_fields(request, old_reply(request, kind="unresolved"))
    value["gaps"]["g000"] = {
        **cited(request),
        "minimal_proposition": "The source-required primitive remains unreported.",
        "kind": "material_case_fact",
        "witness": witness(binding[0]),
    }
    return value


def test_source_bound_primitive_proof_stays_blocking_and_preserves_exact_raw_bytes(context):
    bundle, prop, req, binding, native = prepared(context)
    value = material_reply(req, binding)
    Draft202012Validator(req["response_schema"]).validate(value)
    reply = raw(value)
    result = G.validate_review(
        bundle, prop, req, reply, materiality_binding=binding, native_review=native
    )
    assert result["status"] == "valid", result
    assert result["decision"] == "reject" and result["blockers"] == ["g000.material_case_fact"]
    assert result["materiality_witnesses"]["g000"]["status"] == "valid"
    assert result["raw_hex"] == reply.hex()
    assert not result["release_authority"]
    G.verify_review_result(
        bundle, prop, req, result, materiality_binding=binding, native_review=native
    )
    changed = copy.deepcopy(result)
    changed["materiality_witnesses"] = {}
    with pytest.raises(ValueError, match="changed"):
        G.verify_review_result(
            bundle, prop, req, changed, materiality_binding=binding, native_review=native
        )


def test_old_answer_as_fact_completion_is_not_adapted_into_a_primitive_proof(context):
    bundle, prop, req, binding, native = prepared(context)
    value = _with_v2_fields(req, old_reply(req, kind="material_case_fact"))
    value["gaps"]["g000"]["completions"][0]["additional_facts"] = ["The literal target is true."]
    original = raw(value)
    assert list(Draft202012Validator(req["response_schema"]).iter_errors(value))
    result = G.validate_review(
        bundle, prop, req, original, materiality_binding=binding, native_review=native
    )
    assert result["status"] == "invalid" and result["raw_hex"] == original.hex()


def test_missing_graph_is_explicitly_unavailable_but_unresolved_can_still_be_reported(context):
    bundle, prop, req, binding, native = prepared(context, registered=False)
    assert req["primitive_materiality"]["available"] is False
    assert req["response_schema"]["$defs"]["MaterialFact"] is False
    value = _with_v2_fields(req, old_reply(req, kind="unresolved"))
    Draft202012Validator(req["response_schema"]).validate(value)
    result = G.validate_review(bundle, prop, req, raw(value), native_review=native)
    assert result["status"] == "valid" and result["decision"] == "reject"
    assert "g000.unresolved" in result["blockers"]


def test_nonmaterial_findings_keep_existing_no_standalone_release_authority(context):
    bundle, prop, req, _, native = prepared(context, registered=False)
    value = _with_v2_fields(req, old_reply(req))
    result = G.validate_review(bundle, prop, req, raw(value), native_review=native)
    assert result["status"] == "valid" and result["decision"] == "retain"
    assert not result["release_authority"]


def test_model_supplied_in_request_is_not_its_own_trusted_registration(context):
    bundle, prop, req, binding, native = prepared(context)
    value = material_reply(req, binding)
    with pytest.raises(ValueError, match="trusted registration"):
        G.validate_review(bundle, prop, req, raw(value), native_review=native)


@pytest.mark.parametrize("mutation", ["new_assignment", "unsupported_answer", "native_tamper"])
def test_runtime_checks_cannot_be_bypassed_with_a_valid_outer_gap_shape(context, mutation):
    bundle, prop, req, binding, native = prepared(context)
    value = material_reply(req, binding)
    if mutation == "new_assignment":
        value["gaps"]["g000"]["witness"]["completions"][0]["assignments"]["accepted_outcome"] = True
    elif mutation == "unsupported_answer":
        for completion in value["gaps"]["g000"]["witness"]["completions"]:
            completion["assignments"]["a000"] = False
    else:
        native = (native[0], copy.deepcopy(native[1]))
        native[1]["review"]["fact_assessments"]["a001"]["status"] = "established_true"
    result = G.validate_review(
        bundle, prop, req, raw(value), materiality_binding=binding, native_review=native
    )
    assert result["status"] == "invalid" and not result["release_authority"]


@pytest.mark.parametrize("nested", [False, True])
def test_duplicate_keys_are_rejected_without_rewriting_raw_evidence(context, nested):
    bundle, prop, req, binding, native = prepared(context)
    encoded = raw(material_reply(req, binding))
    key = b'"a001":true' if nested else b'"decision":"reject"'
    assert key in encoded
    malformed = encoded.replace(key, key + b"," + key, 1)
    result = G.validate_review(
        bundle, prop, req, malformed, materiality_binding=binding, native_review=native
    )
    assert result["status"] == "invalid" and "duplicate" in result["error"]
    assert result["raw_hex"] == malformed.hex()
