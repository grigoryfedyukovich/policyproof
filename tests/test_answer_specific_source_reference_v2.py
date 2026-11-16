"""Provider-free V2 source-reference basis and reported-observation controls."""

import copy
import hashlib

import pytest
from test_answer_specific_fact_completion import (
    context_spec,
    evidence_spec,
    make_original,
    query,
    raw,
)
from test_answer_specific_fact_completion_v2 import basis_spec, envelope, prepared

from bench import answer_specific_fact_completion_v2 as V2
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_reported_premise as P
from bench import answer_specific_review as L
from bench import answer_specific_source_reference_v2 as S


def source_request(draft):
    public = copy.deepcopy(draft["new_public"])
    target_request = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    old = draft["plan"]["literal_target"]
    target = {
        **V2.base._meaning(old),
        "question_evidence_ids": [
            row["citation_id"]
            for row in target_request["citation_catalog"]
            if row["source"] == "question"
        ],
        "context_evidence_ids": [
            row["citation_id"]
            for row in target_request["citation_catalog"]
            if row["source"] == "scenario"
        ],
    }
    return L._seal(
        {
            "public": public,
            "literal_target": target,
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "prompt": "Independently determine the source-grounded literal reference.",
            "response_schema": {
                "type": "object",
                "properties": {"value": {"enum": ["yes", "no", "undetermined"]}},
                "required": ["value"],
                "additionalProperties": False,
            },
        }
    )


def conflicting_draft():
    bundle, proposal = make_original()
    plan = V2.prepare_plan(bundle, proposal, query(bundle))
    basis = V2.prepare_basis(bundle, proposal, plan, basis_spec(bundle, plan))
    document = raw({"title_id": "title-1", "home_access": True})
    quote = '"home_access":true'
    start = document.decode().index(quote)
    spec = evidence_spec(plan, value="true")
    spec.update(
        origin="source_document",
        status="conflicting",
        document_id="https://publisher.example/title-1",
        document_sha256=hashlib.sha256(document).hexdigest(),
        citations=[dict(start=start, end=start + len(quote), quote=quote)],
    )
    evidence = V2.record_evidence(plan, spec, document=document)
    context = V2.record_context_review(
        bundle,
        proposal,
        plan,
        evidence,
        context_spec(bundle, plan, evidence),
    )
    return V2.prepare_draft(bundle, proposal, plan, evidence, context, basis)


def test_opt_in_source_reference_binds_native_basis_without_changing_base_request():
    draft = prepared()[-1]
    base_request = source_request(draft)
    frozen = copy.deepcopy(base_request)
    presented = S.prepare_reference_request(base_request, draft)

    assert base_request == frozen
    assert presented["base_source_request_sha256"] == base_request["request_sha256"]
    assert presented["public"] == base_request["public"]
    assert presented["literal_target"] == base_request["literal_target"]
    assert presented["citation_catalog"] == base_request["citation_catalog"]
    assert presented["response_schema"] == base_request["response_schema"]
    assert presented["assessment_basis"] == V2.assessment_basis_view(draft)
    assert presented["assessment_basis"]["basis"] == "supplied_snapshot"
    assert (
        presented["assessment_basis"]["basis_record_sha256"]
        == draft["assessment_basis"]["record_sha256"]
    )
    S.verify_reference_request(presented, base_request, draft)


def test_default_source_reference_request_hash_is_unchanged_without_premise_profile():
    draft = prepared()[-1]
    base_request = source_request(draft)
    presented = S.prepare_reference_request(base_request, draft)
    assert presented["request_sha256"] == (
        "fa8d7cfa6b7ceab39df89a1086eafc6c85d8afd52b756bba39642e0d94ed2d94"
    )
    assert "premise_presentation_profile" not in presented
    assert "reviewed_subject_bound_premise" not in presented


def test_profile_shares_one_subject_bound_premise_across_source_and_every_native_stage():
    draft = prepared(basis_changes={"premise_presentation_profile": P.PROFILE})[-1]
    source = S.prepare_reference_request(source_request(draft), draft)
    shared = source["reviewed_subject_bound_premise"]

    assert source["premise_presentation_profile"] == P.PROFILE
    assert source["protocol"] == S.PROTOCOL + "/" + P.PROFILE
    assert shared["profile"] == P.PROFILE
    assert shared["reviewed_reported_observation"] == source["reviewed_reported_observation"]
    assert shared["binding"] == {
        "original_public_sha256": draft["plan"]["original_public_sha256"],
        "literal_target_sha256": draft["assessment_basis"]["specification"][
            "literal_target_sha256"
        ],
        "plan_sha256": draft["plan"]["record_sha256"],
        "evidence_sha256": draft["evidence"]["record_sha256"],
        "context_review_sha256": draft["context_review"]["record_sha256"],
        "basis_record_sha256": draft["assessment_basis"]["record_sha256"],
        "new_public_sha256": draft["new_public_sha256"],
    }
    assert (
        shared["context_review_provenance"]["review_record_id"]
        == (draft["context_review"]["specification"]["review_record_id"])
    )
    assert shared["clarification_semantics"] == {
        "reported_value_scope": "clarification_query_only",
        "source_fact_truth_assigned": False,
        "policy_predicate_truth_assigned": False,
        "final_answer_truth_assigned": False,
    }

    support = shared["subject_value_quote_support"]
    assert support["available"] is True
    assert support["document_sha256"] == draft["evidence"]["specification"]["document_sha256"]
    exact_document = bytes.fromhex(draft["evidence"]["document_raw_hex"]).decode("utf-8")
    assert support["contexts"][0]["context_quote"] == exact_document
    assert '"title_id":"title-1"' in support["contexts"][0]["context_quote"]
    assert '"home_access":true' in support["contexts"][0]["context_quote"]
    assert support["institutional_parser_claimed"] is False

    captures = {}
    for stage in V2.STAGES:
        out = V2.evaluate_continuation(draft, captures)
        request = out["next_request"]
        assert request["premise_presentation_profile"] == P.PROFILE
        assert request["reviewed_subject_bound_premise"] == shared
        assert P.GUIDANCE in request["prompt"]
        captures[stage] = V2.capture_response(
            stage,
            request,
            raw(envelope(stage, request)),
            capture_id="shared-premise-" + stage,
            captured_at=draft["evidence"]["specification"]["recorded_at"],
        )
    assert V2.evaluate_continuation(draft, captures)["continuation"]["answer"] == "yes"


def test_profiled_source_request_rejects_tampered_subject_scope_and_quote_context():
    draft = prepared(basis_changes={"premise_presentation_profile": P.PROFILE})[-1]
    base_request = source_request(draft)
    presented = S.prepare_reference_request(base_request, draft)
    for path in ("subject", "quote"):
        changed = copy.deepcopy(presented)
        if path == "subject":
            changed["reviewed_subject_bound_premise"]["reviewed_subject_scope"][
                "source_fact_bindings"
            ][0]["description"] += " wrong subject"
        else:
            changed["reviewed_subject_bound_premise"]["subject_value_quote_support"]["contexts"][0][
                "context_quote"
            ] += " changed"
        with pytest.raises(ValueError):
            S.verify_reference_request(changed, base_request, draft)


def test_generic_quote_only_evidence_is_subject_bound_without_claiming_typed_truth():
    draft = prepared()[-1]
    assert draft["parsed_record"] is None
    assert draft["evidence_context"]["field_observations"] == []
    presented = S.prepare_reference_request(source_request(draft), draft)
    observation = presented["reviewed_reported_observation"]

    assert observation["reported_value"] == "true"
    assert observation["reported_statement"] == draft["plan"]["specification"]["true_statement"]
    assert observation["source_fact_bindings"][0]["fact_id"] == "a001"
    assert observation["source_fact_bindings"][0]["description"]
    assert observation["quoted_evidence"] == draft["evidence"]["specification"]["citations"]
    assert observation["quote_integrity_verified"] is True
    assert observation["reviewed_subject_binding"] is True
    assert observation["typed_field_observations_present"] is False
    assert observation["typed_field_verification_required"] is False
    assert observation["source_authenticity_verified"] is False
    assert observation["semantic_truth_verified"] is False
    assert presented["evidence_context"]["field_observations"] == []
    assert V2.ASSESSMENT_BASIS_GUIDANCE in presented["prompt"]
    assert "Empty typed field observations" in presented["prompt"]
    assert "real applicant" in " ".join(presented["prompt"].split())
    assert "expected YES/NO" in presented["prompt"]


@pytest.mark.parametrize("mutation", ["public", "target", "catalog", "quote"])
def test_misbound_public_target_catalog_or_quote_is_rejected(mutation):
    draft = prepared()[-1]
    request = source_request(draft)
    if mutation == "public":
        request["public"]["scenario"] += " changed"
        request = L._seal({k: v for k, v in request.items() if k != "request_sha256"})
    elif mutation == "target":
        request["literal_target"]["yes_means"] += " changed"
        request = L._seal({k: v for k, v in request.items() if k != "request_sha256"})
    elif mutation == "catalog":
        request["citation_catalog"][0]["quote"] += " changed"
        request = L._seal({k: v for k, v in request.items() if k != "request_sha256"})
    else:
        changed = copy.deepcopy(draft)
        changed["evidence"]["specification"]["citations"][0]["quote"] += " changed"
        changed = V2._record(
            "draft",
            **{k: v for k, v in changed.items() if k not in {"format", "record_sha256"}},
        )
        draft = changed
    with pytest.raises(ValueError):
        S.prepare_reference_request(request, draft)


def test_external_verification_and_conflicting_evidence_never_become_supplied_snapshot_facts():
    external = prepared(basis_changes={"basis": "external_verification"})[-1]
    with pytest.raises(ValueError, match="external verification"):
        S.prepare_reference_request({}, external)

    conflict = conflicting_draft()
    assert conflict["status"] == "evidence_unresolved"
    with pytest.raises(ValueError, match="ready supplied-snapshot"):
        S.prepare_reference_request({}, conflict)


def test_presented_request_is_sealed_and_cannot_be_represented_or_rebound():
    draft = prepared()[-1]
    base_request = source_request(draft)
    presented = S.prepare_reference_request(base_request, draft)
    with pytest.raises(ValueError, match="already basis-presented"):
        S.prepare_reference_request(presented, draft)
    changed = copy.deepcopy(presented)
    changed["reviewed_reported_observation"]["reported_statement"] += " changed"
    with pytest.raises(ValueError):
        S.verify_reference_request(changed, base_request, draft)
