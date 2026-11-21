"""Authored offline boundaries, not live evidence of improved model performance."""

import copy
import hashlib
import json

import pytest
from jsonschema import Draft202012Validator
from test_answer_specific_fact_completion import (
    AT,
    context_spec,
    evidence_spec,
    make_original,
    query,
    raw,
    reply_for,
)

from bench import answer_specific_document_records as R
from bench import answer_specific_fact_completion as V1
from bench import answer_specific_fact_completion_v2 as V2
from bench import answer_specific_reported_premise as P
from bench import answer_specific_review as L


def basis_spec(b, plan, **changes):
    return {
        "original_public_sha256": plan["original_public_sha256"],
        "literal_target_sha256": L.digest(V1._meaning(plan["literal_target"])),
        "basis": "supplied_snapshot",
        "status": "supported",
        "evidence_ids": [
            r["citation_id"]
            for r in b["requests"]["original"]["citation_catalog"]
            if r["source"] == "question"
        ],
        "reason": "The reviewed question asks permission on the supplied policy and case snapshots, not a guarantee of external issuer authentication.",
        "reviewer_id": "offline-basis-reviewer",
        "review_record_id": "basis-review-1",
        "reviewed_at": AT,
        **changes,
    }


def prepared(value="true", *, basis_changes=None, user_report=False):
    b, p = make_original()
    q = query(b)
    q.update(
        true_statement="OPERATOR POSITIVE VERDICT SHOULD NOT REPLACE DOCUMENT",
        false_statement="OPERATOR NEGATIVE VERDICT SHOULD NOT REPLACE DOCUMENT",
    )
    plan = V2.prepare_plan(b, p, q)
    spec = basis_spec(b, plan, **(basis_changes or {}))
    basis = V2.prepare_basis(b, p, plan, spec)
    document = raw({"title_id": "title-1", "home_access": value == "true"})
    quote = '"home_access":' + ("true" if value == "true" else "false")
    start = document.decode().index(quote)
    es = evidence_spec(plan, value=value)
    if not user_report:
        es.update(
            origin="source_document",
            document_id="https://publisher.example/title-1",
            document_sha256=hashlib.sha256(document).hexdigest(),
            citations=[dict(start=start, end=start + len(quote), quote=quote)],
        )
    ev = V2.record_evidence(plan, es, document=None if user_report else document)
    cs = context_spec(b, plan, ev)
    cr = V2.record_context_review(b, p, plan, ev, cs)
    d = V2.prepare_draft(b, p, plan, ev, cr, basis)
    return b, p, plan, basis, ev, cr, d


def envelope(
    stage, request, *, answer="yes", uncertainty_kind=None, material=False, force_retain=False
):
    response = reply_for(stage, request, answer=answer)
    if uncertainty_kind and stage == "generation" and answer != "abstain":
        response["uncertainties"] = [
            {
                "kind": uncertainty_kind,
                "description": "Independent issuer authenticity is not established; the case task uses the supplied document snapshot.",
                "evidence_ids": [
                    r["citation_id"]
                    for r in request["citation_catalog"]
                    if r["source"] == "scenario"
                ],
                "affected_ground_indices": [1],
            }
        ]
    if uncertainty_kind and stage == "review":
        response["fact_assessments"]["u000"].update(
            status="unknown",
            effect="answer_changes" if material else "answer_invariant",
            reason="This authentication caveat is assessed against the frozen task basis, with no truth or materiality exemption from polarity or kind.",
        )
        response["candidate_uncertainty_mappings"] = {
            "u000": {
                "mapping_kind": "unmapped",
                "status": "unsupported",
                "operator": "none",
                "source_fact_ids": [],
                "exception_id": None,
                "residual_uncertainty": "External authentication is not established by a quote or hash.",
                "reason": "No complete identity to a policy predicate is claimed.",
                "evidence_ids": [r["citation_id"] for r in request["citation_catalog"]],
            }
        }
        response["branch_materiality"].pop("u000", None)
        if material and not force_retain:
            response["decision"] = "reject"
    return {
        "assessment_basis": request["assessment_basis"]["basis"],
        "response": response,
    }


def advance(d, captures, *, until=None, **kwargs):
    while True:
        out = V2.evaluate_continuation(d, captures)
        stage = out["next_stage"]
        if stage is None or stage == until:
            return out
        req = out["next_request"]
        body = envelope(stage, req, **kwargs)
        assert not list(Draft202012Validator(req["response_schema"]).iter_errors(body))
        captures[stage] = V2.capture_response(
            stage, req, raw(body), capture_id="fixture-" + stage, captured_at=AT
        )


@pytest.mark.parametrize("value,answer", [("true", "yes"), ("false", "no")])
@pytest.mark.parametrize("kind", ["other", "missing_source"])
def test_quotes_reach_all_native_stages_and_unknown_authentication_is_not_erased(
    value, answer, kind
):
    b, p, plan, basis, ev, cr, d = prepared(value)
    assert d["new_public"]["scenario"].startswith(
        b["target_request"]["public"]["scenario"] + "\n\n"
    )
    assert d["new_public"]["policy_text"] == b["target_request"]["public"]["policy_text"]
    assert d["new_public"]["question"] == b["target_request"]["public"]["question"]
    assert "OPERATOR POSITIVE" not in d["new_public"]["scenario"]
    assert "OPERATOR NEGATIVE" not in d["new_public"]["scenario"]
    captures = {}
    for stage in V2.STAGES:
        out = V2.evaluate_continuation(d, captures)
        assert out["next_stage"] == stage, out
        req = out["next_request"]
        ctx = req["evidence_context"]
        assert ctx["document_id"] == ev["specification"]["document_id"]
        assert (
            ctx["document_sha256"]
            == hashlib.sha256(bytes.fromhex(ev["document_raw_hex"])).hexdigest()
        )
        assert ctx["citations"] == ev["specification"]["citations"]
        assert ctx["source_authenticity_verified"] is False
        assert ctx["semantic_truth_verified"] is False
        assert ctx["observed_at"] == AT and ctx["recorded_at"] == AT
        body = envelope(stage, req, answer=answer, uncertainty_kind=kind)
        assert not list(Draft202012Validator(req["response_schema"]).iter_errors(body))
        captures[stage] = V2.capture_response(
            stage, req, raw(body), capture_id=stage, captured_at=AT
        )
    out = V2.evaluate_continuation(d, captures)
    assert out["continuation"]["answer"] == answer, out
    assert out["original"]["answer"] == "abstain"
    assert out["counts"]["recorded_stage_attempts"] == 6
    assert out["assessment_basis"] == "supplied_snapshot"
    assert out["semantic_truth_verified"] is False and out["publication_authority"] == "none"
    native = V1._json(bytes.fromhex(captures["review"]["specification"]["raw_hex"]))["response"]
    assert native["fact_assessments"]["u000"]["status"] == "unknown"
    for entry in out["stages"]:
        assert entry["native_response_sha256"] != entry["raw_sha256"]
        assert entry["validation_request_sha256"] != entry["request_sha256"]


def test_subject_bound_premise_profile_is_opt_in_and_default_request_hashes_stay_frozen():
    expected = {
        "target": "6d389669a53e73e3b10dbe6a03a06b244fbf0cf2b5a6498b04f96a565f7aa8f1",
        "interpretation": "260465b585c2c087e7536423522747000f87b56ff99d955a5e9ffa0080bdfea5",
        "anchor": "a946940abfbfd91a9056242262a9a05287358a212a2bca02c40aed983db96915",
        "source": "e849ad4e6542d7ac92a69339c654a5cd613fc8afdbb5dfa8ff42f291510e34a8",
        "generation": "e91f43bd1c8defe56bcfb08c832483082888f2b3ff438a1c3a039efca621c24a",
        # The default review includes the explicit uncertainty mapping shapes.
        "review": "7762a30251554a08983ac48553cf2485d897aeb1510fb7464f4f6a1ecff0e5b1",
    }
    d = prepared()[-1]
    assert "premise_presentation_profile" not in d["assessment_basis"]["specification"]
    captures = {}
    for stage in V2.STAGES:
        out = V2.evaluate_continuation(d, captures)
        request = out["next_request"]
        assert request["request_sha256"] == expected[stage]
        assert "premise_presentation_profile" not in request
        assert "reviewed_subject_bound_premise" not in request
        if stage == "review":
            shapes = request["response_schema"]["$defs"]["CandidateUncertaintyMapping"]["oneOf"]
            assert [variant["properties"]["mapping_kind"]["const"] for variant in shapes] == [
                "unmapped",
                "atomic",
                "compound",
            ]
        captures[stage] = V2.capture_response(
            stage,
            request,
            raw(envelope(stage, request)),
            capture_id="frozen-default-" + stage,
            captured_at=AT,
        )


def test_subject_bound_premise_profile_keeps_material_unknown_release_gate_closed():
    d = prepared(basis_changes={"premise_presentation_profile": P.PROFILE})[-1]
    out = advance(
        d,
        {},
        answer="yes",
        uncertainty_kind="missing_source",
        material=True,
    )
    assert out["continuation"]["status"] == "review_rejected"
    assert out["continuation"]["answer"] not in {"yes", "no"}


@pytest.mark.parametrize("answer,value", [("yes", "true"), ("no", "false")])
@pytest.mark.parametrize("force_retain", [False, True])
def test_material_unknown_blocks_either_polarity_without_a_kind_waiver(answer, value, force_retain):
    d = prepared(value)[-1]
    out = advance(
        d,
        {},
        answer=answer,
        uncertainty_kind="missing_source",
        material=True,
        force_retain=force_retain,
    )
    assert out["continuation"]["answer"] not in {"yes", "no"}
    assert out["continuation"]["status"] == (
        "review_invalid" if force_retain else "review_rejected"
    )
    assert out["original"]["answer"] == "abstain"


@pytest.mark.parametrize("stage", V2.STAGES)
def test_changing_the_basis_acknowledgment_is_a_counted_failure(stage):
    d = prepared()[-1]
    captures = {}
    out = advance(d, captures, until=stage)
    req = out["next_request"]
    body = envelope(stage, req)
    body["assessment_basis"] = "external_verification"
    literal = raw(body)
    captures[stage] = V2.capture_response(
        stage, req, literal, capture_id="wrong-basis", captured_at=AT
    )
    failed = V2.evaluate_continuation(d, captures)
    assert failed["continuation"]["status"] == stage + "_invalid"
    assert failed["counts"]["recorded_stage_attempts"] == V2.STAGES.index(stage) + 1
    assert bytes.fromhex(captures[stage]["specification"]["raw_hex"]) == literal


@pytest.mark.parametrize("value", ["true", "false"])
def test_external_verification_is_not_satisfied_by_hashes_documents_or_reports(value):
    for reported in [False, True]:
        d = prepared(value, basis_changes={"basis": "external_verification"}, user_report=reported)[
            -1
        ]
        out = V2.evaluate_continuation(d, {})
        assert out["continuation"]["status"] == "external_verification_required"
        assert out["continuation"]["answer"] == "abstain"
        assert out["next_request"] is None
        assert out["counts"]["recorded_stage_attempts"] == 0


def test_basis_binding_and_review_status_are_required():
    b, p, plan, basis, ev, cr, d = prepared(basis_changes={"status": "unresolved"})
    assert (
        V2.evaluate_continuation(d, {})["continuation"]["status"]
        == "assessment_basis_review_required"
    )
    for key in ["original_public_sha256", "literal_target_sha256"]:
        with pytest.raises(ValueError):
            V2.prepare_basis(b, p, plan, basis_spec(b, plan, **{key: "0" * 64}))
    with pytest.raises(ValueError):
        V2.prepare_basis(b, p, plan, basis_spec(b, plan, evidence_ids=["foreign"]))
    changed = copy.deepcopy(d)
    changed["assessment_basis"]["specification"]["basis"] = "external_verification"
    with pytest.raises(ValueError):
        V2.evaluate_continuation(changed, {})


def test_document_tampering_and_resealing_does_not_bypass_replay():
    d = copy.deepcopy(prepared()[-1])
    d["evidence"]["document_raw_hex"] += b"changed".hex()
    with pytest.raises(ValueError):
        V2.evaluate_continuation(d, {})
    d = copy.deepcopy(prepared()[-1])
    d["evidence_context"]["document_id"] = "https://forged.example/"
    d = V2._record("draft", **{k: v for k, v in d.items() if k not in {"format", "record_sha256"}})
    with pytest.raises(ValueError):
        V2.evaluate_continuation(d, {})


def institutional_draft(
    *, record_id=123, target_id=123, add_parser=True, origin="source_document", observed="CC0"
):
    b, p, plan, _, _, _, _ = prepared()
    basis = V2.prepare_basis(
        b, p, plan, basis_spec(b, plan, record_target={"issuer": "cma", "object_id": target_id})
    )
    document = raw(
        {
            "data": {"id": record_id, "share_license_status": observed},
            "license_text": "all METADATA CC0",
        }
    )
    quote = '"share_license_status":' + json.dumps(observed)
    start = document.decode().index(quote)
    es = evidence_spec(plan, origin=origin)
    if origin == "source_document":
        es.update(
            document_id=f"https://openaccess-api.clevelandart.org/api/artworks/{record_id}",
            document_sha256=hashlib.sha256(document).hexdigest(),
            citations=[dict(start=start, end=start + len(quote), quote=quote)],
        )
    ev = V2.record_evidence(plan, es, document=document if origin == "source_document" else None)
    cr = V2.record_context_review(b, p, plan, ev, context_spec(b, plan, ev))
    parsed = (
        R.parse_record(
            {
                "issuer": "cma",
                "object_id": record_id,
                "source_url": f"https://openaccess-api.clevelandart.org/api/artworks/{record_id}",
                "snapshot_sha256": hashlib.sha256(document).hexdigest(),
            },
            document,
        )
        if add_parser
        else None
    )
    return b, p, plan, ev, cr, basis, parsed


def test_record_selector_parsing_and_exact_identity_cannot_be_bypassed():
    args = institutional_draft()
    d = V2.prepare_draft(*args[:6], parsed_record=args[6])
    assert d["status"] == "ready_for_fresh_qualification"
    assert d["evidence_context"]["field_observations"][1]["value"] == "CC0"
    for kwargs, status in [
        ({"target_id": 124}, "record_identity_mismatch"),
        ({"add_parser": False}, "record_identity_review_required"),
        ({"observed": "unrecognized"}, "record_evidence_unresolved"),
    ]:
        args = institutional_draft(**kwargs)
        d = V2.prepare_draft(*args[:6], parsed_record=args[6])
        assert V2.evaluate_continuation(d, {})["continuation"]["status"] == status
    args = list(institutional_draft())
    args[5] = V2.prepare_basis(args[0], args[1], args[2], basis_spec(args[0], args[2]))
    assert (
        V2.prepare_draft(*args[:6], parsed_record=args[6])["status"]
        == "record_identity_review_required"
    )
    args = institutional_draft(origin="user_report")
    with pytest.raises(ValueError):
        V2.prepare_draft(*args[:6], parsed_record=args[6])


@pytest.mark.parametrize(
    "mutation", ["extra", "foreign-hash", "bare-native", "response-list", "duplicate"]
)
def test_new_envelope_is_strict_and_is_not_a_legacy_transport_adapter(mutation):
    d = prepared()[-1]
    req = V2.evaluate_continuation(d, {})["next_request"]
    body = envelope("target", req)
    if mutation == "extra":
        body["response_attempts"] = 1
    elif mutation == "foreign-hash":
        body["basis_record_sha256"] = "0" * 64
    elif mutation == "bare-native":
        body = body["response"]
    elif mutation == "response-list":
        body["response"] = []
    literal = raw(body)
    if mutation == "duplicate":
        literal = literal[:-1] + b',"assessment_basis":"supplied_snapshot"}'
    capture = V2.capture_response(
        "target", req, literal, capture_id="invalid-envelope", captured_at=AT
    )
    out = V2.evaluate_continuation(d, {"target": capture})
    assert out["continuation"]["status"] == "target_invalid"
    assert out["counts"]["received_model_responses"] == 1


def test_cli_preserves_first_envelope_and_basis_then_replays_end_to_end(tmp_path):
    b, p, plan, basis, ev, cr, d = prepared()
    root = tmp_path / "session"

    def file(name, value):
        path = tmp_path / name
        path.write_bytes(raw(value))
        return str(path)

    def cli(command, *args):
        return V2.main([command, "--session", str(root), *args])

    assert (
        cli(
            "start",
            "--bundle",
            file("bundle.json", b),
            "--proposal",
            file("proposal.json", p),
            "--spec",
            file("query.json", plan["specification"]),
            "--basis-spec",
            file("basis.json", basis["specification"]),
        )
        == 0
    )
    assert cli("status") == 0
    doc = tmp_path / "document.json"
    doc.write_bytes(bytes.fromhex(ev["document_raw_hex"]))
    assert (
        cli(
            "evidence", "--spec", file("evidence.json", ev["specification"]), "--document", str(doc)
        )
        == 0
    )
    assert cli("context", "--spec", file("context.json", cr["specification"])) == 0
    assert cli("draft") == 0
    for stage in V2.STAGES:
        assert cli("next") == 0
        req = V1._read(root / f"request-{stage}.json")
        literal = raw(envelope(stage, req))
        reply = tmp_path / f"{stage}.bin"
        reply.write_bytes(literal)
        args = ("--stage", stage, "--reply", str(reply), "--capture-id", stage, "--at", AT)
        assert cli("capture", *args) == 0
        assert cli("capture", *args) == 2
        assert (
            bytes.fromhex(V1._read(root / f"capture-{stage}.json")["specification"]["raw_hex"])
            == literal
        )
    assert V2.session_outcome(root)["continuation"]["answer"] == "yes"
    assert cli("export", "--output", str(tmp_path / "outcome.json")) == 0
    changed = V1._read(root / "basis.json")
    changed["specification"]["basis"] = "external_verification"
    changed = V2.prepare_basis(b, p, plan, changed["specification"])
    (root / "basis.json").write_bytes(raw(changed))
    assert cli("status") == 2


def test_v1_presentation_and_records_remain_explicitly_separate():
    b, p, plan, basis, ev, cr, d = prepared()
    old = V1.prepare_draft(b, p, plan, ev, cr)
    assert old["format"] == "answer-specific-fact-completion-v1/draft"
    assert "OPERATOR POSITIVE VERDICT" in old["new_public"]["scenario"]
    assert "OPERATOR POSITIVE VERDICT" not in d["new_public"]["scenario"]
    oldreq = V1.evaluate_continuation(old, {})["next_request"]
    assert "assessment_basis" not in oldreq
    assert "response" not in oldreq["response_schema"]["properties"]
    with pytest.raises(ValueError):
        V1.evaluate_continuation(d, {})
    with pytest.raises(ValueError):
        V2.evaluate_continuation(old, {})


def test_parser_success_cannot_satisfy_external_basis_or_promote_a_report():
    args = list(institutional_draft())
    args[5] = V2.prepare_basis(
        args[0],
        args[1],
        args[2],
        basis_spec(
            args[0],
            args[2],
            basis="external_verification",
            record_target={"issuer": "cma", "object_id": 123},
        ),
    )
    d = V2.prepare_draft(*args[:6], parsed_record=args[6])
    out = V2.evaluate_continuation(d, {})
    assert out["continuation"]["status"] == "external_verification_required"
    assert out["counts"]["recorded_stage_attempts"] == 0
    b, p, plan, basis, ev, cr, d = prepared(user_report=True)
    context = V2.evaluate_continuation(d, {})["next_request"]["evidence_context"]
    assert context["origin"] == "user_report"
    assert "document_id" not in context and "document_sha256" not in context
    assert "field_observations" not in context
    assert context["source_authenticity_verified"] is False


def test_copyrighted_image_fields_survive_even_when_operator_boolean_is_positive():
    args = institutional_draft(observed="Copyrighted")
    d = V2.prepare_draft(*args[:6], parsed_record=args[6])
    request = V2.evaluate_continuation(d, {})["next_request"]
    assert args[3]["specification"]["value"] == "true"
    assert request["evidence_context"]["field_observations"][1]["value"] == "Copyrighted"
    assert "OPERATOR POSITIVE VERDICT" not in request["public"]["scenario"]
    assert "reported_value" not in request["evidence_context"]


def test_missing_v2_reply_is_one_failed_attempt_not_a_received_response():
    d = prepared()[-1]
    req = V2.evaluate_continuation(d, {})["next_request"]
    capture = V2.capture_response("target", req, None, capture_id="missing", captured_at=AT)
    out = V2.evaluate_continuation(d, {"target": capture})
    assert out["continuation"]["status"] == "target_missing"
    assert out["counts"]["recorded_stage_attempts"] == 1
    assert out["counts"]["received_model_responses"] == 0
    assert out["original"]["answer"] == "abstain"


def test_request_binding_prevents_cross_basis_capture_without_a_hash_echo():
    d = prepared()[-1]
    b, p, plan, basis, ev, cr, _ = prepared()
    spec = basis["specification"]
    spec["review_record_id"] = "a-different-reviewed-basis"
    other = V2.prepare_basis(b, p, plan, spec)
    other_draft = V2.prepare_draft(b, p, plan, ev, cr, other)
    request = V2.evaluate_continuation(d, {})["next_request"]
    other_request = V2.evaluate_continuation(other_draft, {})["next_request"]
    assert request["request_sha256"] != other_request["request_sha256"]
    body = envelope("target", request)
    assert set(body) == {"assessment_basis", "response"}
    capture = V2.capture_response(
        "target", request, raw(body), capture_id="bound-first-reply", captured_at=AT
    )
    with pytest.raises(ValueError):
        V2.evaluate_continuation(other_draft, {"target": capture})
