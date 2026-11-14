"""Authored offline controls; these responses are fixtures, not model performance."""

import copy
import hashlib

import pytest
from test_answer_specific_original_target_v343 import (
    answer_payload,
    bind_interpretation,
    citations,
    freeze,
    raw,
    reading,
)
from test_answer_specific_original_target_v353 import _review_base
from test_answer_specific_target_contract_v350 import qualify

from bench import answer_specific_applicability_qualification_v350 as A
from bench import answer_specific_fact_completion as F
from bench import answer_specific_original_target_v353 as P

AT = "2026-11-13T12:00:00-05:00"
CONDITIONS = ("The person is a member.", "This title's licence permits home use.")


def source_reply(request, conditions=CONDITIONS):
    return {
        "ordinary_conditions": [
            {
                "description": condition,
                "policy_evidence_ids": citations(request, "policy_text"),
                "context_evidence_ids": citations(request, "scenario"),
            }
            for condition in conditions
        ],
        "exceptions": [],
        "other_conditions": [],
        "rationale": "Membership and title-specific authorization are substantive prerequisites.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "question"),
    }


def make_original(*, operational=False, broad_compliance=False):
    public = {
        "id": "fact-completion-original",
        "policy_text": "Members may read a title at home only if its licence permits home use. "
        "An onsite-only title must not be read at home. Service outages affect delivery, "
        "not policy permission.",
        "question": "May this member read this title at home under this policy?",
        "scenario": "The person is a member. The title licence is unreported. "
        "Whether the technical service is online is unreported.",
    }
    conditions = CONDITIONS
    mode = "permission"
    if operational:
        public["policy_text"] += " Successful online reading now also requires the service online."
        public["question"] = (
            "Can this member successfully read this title online at home right now?"
        )
        conditions += ("The technical service is online now.",)
        mode = "fact"
    if broad_compliance:
        public["scenario"] += (
            " All licence conditions for this exact home use have been complied with."
        )
    tr, bound = freeze(public, mode=mode)
    rows = [reading(tr, fit="preferred_contextual", scope="Exact original target", mode=mode)]
    rows[0]["proposition"] = copy.deepcopy(bound["target"])
    ir, ib = bind_interpretation(tr, bound, rows, ambiguous=False)
    ar, ab = qualify(tr, bound)
    sr = A.prepare_applicability_request(tr, bound, ar, ab)
    sb = A.validate_applicability_qualification(
        tr, bound, ar, ab, sr, raw(source_reply(sr, conditions))
    )
    assert sb["status"] == "valid", sb
    bundle = P.prepare_proposal_bundle(tr, bound, ir, ib, ar, ab, sr, sb, max_proposals=1)
    req = bundle["requests"]["original"]
    wire = answer_payload(req, "abstain")
    wire["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": text,
            "evidence_ids": citations(req, "scenario"),
            "affected_ground_indices": [],
        }
        for text in ("Whether this title permits home access.", "Whether the service is online.")
    ]
    proposal = P.validate_proposal(bundle, "original", raw(wire))
    assert proposal["status"] == "valid", proposal
    return bundle, proposal


@pytest.fixture
def original():
    return make_original()


def query(bundle, **changes):
    req = bundle["requests"]["original"]
    return {
        "uncertainty_indices": [0],
        "source_fact_ids": ["a001"],
        "evidence_ids": citations(req, "policy_text") + citations(req, "scenario"),
        "kind": "substantive_fact",
        "relevance": "answer_changing",
        "link_status": "supported",
        "question": "Does this title's licence permit reading at home?",
        "evidence_needed": "The title identifier and its home-access licence clause.",
        "true_statement": "This title's licence permits this member to read it at home.",
        "false_statement": "This title is onsite-only; its licence prohibits home use.",
        "reason": "Reviewed correspondence to the title-specific prerequisite, not uptime.",
        "reviewer_id": "offline-query-reviewer",
        "review_record_id": "query-review-1",
        "reviewed_at": AT,
        **changes,
    }


def evidence_spec(plan, **changes):
    return {
        "plan_sha256": plan["record_sha256"],
        "value": "true",
        "origin": "user_report",
        "status": "supported",
        "record_id": "reported-title-licence-1",
        "reporter_id": "offline-user",
        "recorded_at": AT,
        "observed_at": AT,
        "reviewer_id": "offline-evidence-reviewer",
        "review_record_id": "evidence-review-1",
        "reason": "Explicit scenario premise, not authenticated publisher evidence.",
        **changes,
    }


def context_spec(bundle, plan, evidence, **changes):
    return {
        "plan_sha256": plan["record_sha256"],
        "evidence_sha256": evidence["record_sha256"],
        "original_public_sha256": plan["original_public_sha256"],
        "status": "compatible",
        "evidence_ids": citations(bundle["requests"]["original"], "scenario"),
        "reviewer_id": "offline-context-reviewer",
        "review_record_id": "context-review-1",
        "reviewed_at": AT,
        "reason": "The old scenario reports no licence permission or denial.",
        **changes,
    }


def draft(original, *, q=None, e=None, c=None):
    bundle, proposal = original
    plan = F.prepare_plan(bundle, proposal, query(bundle, **(q or {})))
    evidence = F.record_evidence(plan, evidence_spec(plan, **(e or {})))
    context = F.record_context_review(
        bundle, proposal, plan, evidence, context_spec(bundle, plan, evidence, **(c or {}))
    )
    return F.prepare_draft(bundle, proposal, plan, evidence, context)


def reply_for(stage, request, *, answer="yes", reject=False):
    """Author a new fixture against each newly prepared citation namespace."""
    if stage == "target":
        return {
            "target": {
                **request["frozen_target"],
                "question_evidence_ids": citations(request, "question"),
                "context_evidence_ids": citations(request, "scenario"),
            },
            "source_justification": "Fresh qualification preserves the exact original permission.",
            "policy_evidence_ids": citations(request, "policy_text"),
            "limitations": [],
        }
    if stage == "interpretation":
        row = reading(
            request, fit="preferred_contextual", scope="Home permission", mode="permission"
        )
        row["proposition"] = copy.deepcopy(request["original_literal_target"])
        return {
            "preference_status": "unique_preference",
            "preference_reason": "The same permission question remains unambiguous.",
            "preference_evidence_ids": citations(request, "question"),
            "readings": [row],
        }
    if stage == "anchor":
        return {
            "temporal_basis": "unspecified_temporal_basis",
            "reason": "The unchanged target does not select attended or cancelled hours.",
            "evidence_ids": citations(request, "question") + citations(request, "scenario"),
        }
    if stage == "source":
        return source_reply(request)
    if stage == "generation":
        return answer_payload(request, answer)
    reply = _review_base(request, decision="reject" if reject else "retain", truth=answer)
    for row in reply["fact_assessments"].values():
        row.update(status="established_true", effect="answer_invariant")
    if answer == "no":
        reply["fact_assessments"]["a001"]["status"] = "established_false"
        reply["decisive_negative_branch"] = {
            "status": "supported",
            "route_kind": "direct_denial",
            "exception_id": None,
            "activation_fact_ids": [],
            "override_fact_ids": [],
            "reason": "The onsite-only clause expressly prohibits home use.",
            "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
        }
        reply["branch_materiality"] = {
            fact_id: {
                "if_true": "not_applicable",
                "if_false": "not_applicable",
                "reason": "This ordinary fact has an established value, not an unknown value.",
                "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
            }
            for fact_id in reply["fact_assessments"]
        }
    if reject:
        reply["reported_facts"]["status"] = "defective"
    return reply


def advance(d, captures, *, answer="yes", reject=False, until=None):
    while True:
        out = F.evaluate_continuation(d, captures)
        stage = out["next_stage"]
        if stage is None or stage == until:
            return out
        request = out["next_request"]
        captures[stage] = F.capture_response(
            stage,
            request,
            raw(reply_for(stage, request, answer=answer, reject=reject)),
            capture_id="authored-" + stage,
            captured_at=AT,
        )


@pytest.mark.parametrize("value,answer", [("true", "yes"), ("false", "no")])
def test_fresh_qualified_yes_and_no_preserve_original_and_budget(original, value, answer):
    before = raw(original)
    d = draft(original, e={"value": value})
    old = original[0]["target_request"]["public"]
    assert d["new_public"]["scenario"].startswith(old["scenario"] + "\n\n")
    assert d["new_public"]["question"] == old["question"]
    assert d["new_public"]["policy_text"] == old["policy_text"]
    assert d["new_public"]["id"] != old["id"]
    captures = {}
    out = advance(d, captures, answer=answer)
    assert out["continuation"]["answer"] == answer, out
    assert out["continuation"]["status"] == "binary"
    assert out["original"]["answer"] == "abstain"
    assert out["counts"] == dict(
        original_cases=1,
        continuation_attempts=1,
        prepared_new_cases=1,
        recorded_stage_attempts=6,
        received_model_responses=6,
        binary_continuations=1,
    )
    assert out["publication_authority"] == "none"
    assert out["semantic_truth_verified"] is False
    assert out["historical_score_modified"] is False
    assert raw(original) == before
    assert (
        captures["generation"]["specification"]["request_sha256"] != original[1]["request_sha256"]
    )


@pytest.mark.parametrize(
    "e,c,status",
    [
        ({"value": "unknown"}, {}, "evidence_unresolved"),
        ({"status": "unsupported"}, {}, "evidence_unresolved"),
        ({"status": "conflicting"}, {}, "evidence_unresolved"),
        ({"status": "unverifiable"}, {}, "evidence_unresolved"),
        ({"value": "false"}, {"status": "contradictory"}, "context_review_required"),
        ({}, {"status": "unresolved"}, "context_review_required"),
    ],
)
def test_unresolved_or_conflicting_evidence_cannot_prepare_generation(original, e, c, status):
    d = draft(original, e=e, c=c)
    out = F.evaluate_continuation(d, {})
    assert d["new_public"] is None
    assert out["continuation"] == {"case_id": None, "answer": "abstain", "status": status}
    assert out["next_request"] is None
    assert out["counts"]["recorded_stage_attempts"] == 0


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"kind": "source_meaning"}, "interpretation_review_required"),
        ({"kind": "target_meaning"}, "interpretation_review_required"),
        ({"link_status": "unsupported"}, "unresolved_query"),
        ({"relevance": "unresolved"}, "unresolved_query"),
        (
            {
                "kind": "operational_status",
                "uncertainty_indices": [1],
                "relevance": "answer_invariant",
            },
            "irrelevant_to_bound_target",
        ),
        (
            {
                "kind": "operational_status",
                "uncertainty_indices": [1],
                "relevance": "answer_changing",
            },
            "clarification_ready",
        ),
    ],
)
def test_reviewed_relevance_controls_queries_without_word_heuristics(original, changes, status):
    b, p = original
    plan = F.prepare_plan(b, p, query(b, **changes))
    assert plan["status"] == status
    assert plan["publication_authority"] == "none"
    assert not plan["semantic_truth_verified"]


def test_operational_unknown_is_material_under_an_actual_delivery_target(original):
    permission, p = original
    invariant = F.prepare_plan(
        permission,
        p,
        query(
            permission,
            kind="operational_status",
            uncertainty_indices=[1],
            relevance="answer_invariant",
        ),
    )
    delivery, d = make_original(operational=True)
    material = F.prepare_plan(
        delivery,
        d,
        query(
            delivery,
            kind="operational_status",
            uncertainty_indices=[1],
            source_fact_ids=["a002"],
            relevance="answer_changing",
            question="Is this technical service online right now?",
            true_statement="The service is online now.",
            false_statement="The service is offline now.",
        ),
    )
    assert invariant["status"] == "irrelevant_to_bound_target"
    assert material["status"] == "clarification_ready"
    assert material["claim_layer"] != invariant["claim_layer"]
    assert (
        material["selected_source_facts"][0]["description"]
        == "The technical service is online now."
    )


def test_broad_compliance_conflict_is_deferred_without_rewriting_context():
    original = make_original(broad_compliance=True)
    before = raw(original)
    d = draft(
        original,
        e={"value": "false"},
        c={
            "status": "contradictory",
            "reason": "An onsite-only denial contradicts compliance for this exact home use.",
        },
    )
    assert d["status"] == "context_review_required"
    assert d["new_public"] is None
    assert raw(original) == before


@pytest.mark.parametrize(
    "changes",
    [
        {"uncertainty_indices": [99]},
        {"uncertainty_indices": [-1]},
        {"uncertainty_indices": [True]},
        {"uncertainty_indices": [0, 0]},
        {"source_fact_ids": ["u000"]},
        {"source_fact_ids": ["a999"]},
        {"source_fact_ids": []},
        {"evidence_ids": ["foreign-citation"]},
        {"reviewed_at": "2026-11-13"},
        {"reviewer_id": ""},
        {"extra": "field"},
    ],
)
def test_query_rejects_foreign_or_unreviewed_bindings(original, changes):
    b, p = original
    with pytest.raises(ValueError):
        F.prepare_plan(b, p, query(b, **changes))


def test_no_binary_parent_no_source_dispute_and_no_contextless_link(original):
    b, p = original
    binary = P.validate_proposal(b, "original", raw(answer_payload(b["requests"]["original"])))
    with pytest.raises(ValueError, match="abstention"):
        F.prepare_plan(b, binary, query(b))
    with pytest.raises(ValueError):
        F.prepare_plan(
            b, p, query(b, evidence_ids=citations(b["requests"]["original"], "policy_text"))
        )
    changed = copy.deepcopy(p)
    changed["wire_answer"]["uncertainties"][0]["description"] = "changed"
    with pytest.raises(ValueError):
        F.prepare_plan(b, changed, query(b))


def test_document_bytes_spans_and_trust_are_preserved(original):
    b, p = original
    plan = F.prepare_plan(b, p, query(b))
    document = b"Publisher clause: home use permitted.\n"
    spec = evidence_spec(
        plan,
        origin="source_document",
        document_id="licence-1",
        document_sha256=hashlib.sha256(document).hexdigest(),
        citations=[dict(start=0, end=len(document), quote=document.decode())],
    )
    ev = F.record_evidence(plan, spec, document=document)
    assert bytes.fromhex(ev["document_raw_hex"]) == document
    assert ev["trust_origin"] == "source_document"
    assert ev["source_authenticity_verified"] is False
    for bad in (None, document + b"changed"):
        with pytest.raises(ValueError):
            F.record_evidence(plan, spec, document=bad)
    bad = copy.deepcopy(spec)
    bad["citations"][0]["end"] += 1
    with pytest.raises(ValueError):
        F.record_evidence(plan, bad, document=document)
    bad = {**spec, "origin": "user_report"}
    with pytest.raises(ValueError):
        F.record_evidence(plan, bad, document=document)


@pytest.mark.parametrize(
    "changes",
    [
        {"plan_sha256": "0" * 64},
        {"value": False},
        {"value": None},
        {"observed_at": "2026-11-14T00:00:00Z"},
        {"recorded_at": "2026-11-13"},
        {"origin": "source_document"},
        {"reporter_id": 12},
        {"record_id": ""},
    ],
)
def test_evidence_rejects_unsupported_types_provenance_or_foreign_plan(original, changes):
    b, p = original
    plan = F.prepare_plan(b, p, query(b))
    with pytest.raises(ValueError):
        F.record_evidence(plan, evidence_spec(plan, **changes))


@pytest.mark.parametrize("stage", F.STAGES)
@pytest.mark.parametrize("response", [None, b"{malformed", b'{"a":1,"a":2}', b'{"a":NaN}'])
def test_every_failed_or_missing_first_response_is_terminal_and_counted(original, stage, response):
    d = draft(original)
    captures = {}
    out = advance(d, captures, until=stage)
    captures[stage] = F.capture_response(
        stage, out["next_request"], response, capture_id="failure-" + stage, captured_at=AT
    )
    out = F.evaluate_continuation(d, captures)
    assert out["next_request"] is None
    assert out["continuation"]["answer"] is None
    assert out["continuation"]["status"] == stage + ("_missing" if response is None else "_invalid")
    assert out["original"]["answer"] == "abstain"
    assert out["counts"]["recorded_stage_attempts"] == F.STAGES.index(stage) + 1
    assert captures[stage]["specification"]["raw_hex"] == (response.hex() if response else None)


def test_generation_abstention_stops_and_review_rejection_preserves_a(original):
    d = draft(original)
    abstain = advance(d, {}, answer="abstain")
    assert abstain["continuation"]["answer"] == "abstain"
    assert abstain["counts"]["recorded_stage_attempts"] == 5
    rejected = advance(d, {}, reject=True)
    assert rejected["continuation"]["status"] == "review_rejected", rejected
    assert rejected["continuation"]["answer"] == "abstain"
    assert rejected["stages"][-1]["blockers"]


def test_target_rewrite_foreign_capture_and_stage_skipping_are_not_accepted(original):
    d = draft(original)
    out = F.evaluate_continuation(d, {})
    req = out["next_request"]
    reply = reply_for("target", req)
    reply["target"]["scope"] = "A different and narrower question."
    capture = F.capture_response("target", req, raw(reply), capture_id="rewrite", captured_at=AT)
    failed = F.evaluate_continuation(d, {"target": capture})
    assert failed["continuation"]["status"] == "target_invalid"
    assert "meaning changed" in failed["stages"][0]["error"]
    with pytest.raises(ValueError):
        F.evaluate_continuation(d, {"source": capture})
    altered = copy.deepcopy(d)
    altered["new_public"]["question"] = "A new target?"
    with pytest.raises(ValueError):
        F.evaluate_continuation(altered, {})
    wrong = copy.deepcopy(capture)
    wrong["specification"]["request_sha256"] = "0" * 64
    wrong = F._record(
        "capture", specification=wrong["specification"], raw_sha256=wrong["raw_sha256"]
    )
    with pytest.raises(ValueError):
        F.evaluate_continuation(d, {"target": wrong})


def test_capture_ids_and_attempts_cannot_be_reused(original):
    d = draft(original)
    captures = {}
    out = advance(d, captures, until="interpretation")
    req = out["next_request"]
    captures["interpretation"] = F.capture_response(
        "interpretation",
        req,
        raw(reply_for("interpretation", req)),
        capture_id="authored-target",
        captured_at=AT,
    )
    with pytest.raises(ValueError, match="identity"):
        F.evaluate_continuation(d, captures)
    for attempt in (True, "1", 2):
        with pytest.raises(ValueError):
            F.FirstResponse.model_validate(
                {**captures["target"]["specification"], "attempt": attempt}
            )


@pytest.mark.parametrize("field", ["plan_sha256", "evidence_sha256", "original_public_sha256"])
def test_context_review_cannot_cross_bind_inputs(original, field):
    b, p = original
    plan = F.prepare_plan(b, p, query(b))
    ev = F.record_evidence(plan, evidence_spec(plan))
    spec = context_spec(b, plan, ev, **{field: "0" * 64})
    with pytest.raises(ValueError, match="foreign"):
        F.record_context_review(b, p, plan, ev, spec)
    with pytest.raises(ValueError):
        F.record_context_review(
            b,
            p,
            plan,
            ev,
            context_spec(
                b, plan, ev, evidence_ids=citations(b["requests"]["original"], "policy_text")
            ),
        )


@pytest.mark.parametrize("field", ["question", "policy_text", "scenario"])
def test_resealing_an_edited_draft_does_not_bypass_derived_input_checks(original, field):
    d = copy.deepcopy(draft(original))
    d["new_public"][field] += " An unauthorized edit."
    d = F._record("draft", **{k: v for k, v in d.items() if k not in {"format", "record_sha256"}})
    with pytest.raises(ValueError):
        F.evaluate_continuation(d, {})


def test_fresh_anchor_cannot_shift_time_and_missing_does_not_count_received_bytes(original):
    d = draft(original)
    captures = {}
    out = advance(d, captures, until="anchor")
    req = out["next_request"]
    changed = reply_for("anchor", req)
    changed["temporal_basis"] = "attended_or_completed_hours"
    captures["anchor"] = F.capture_response(
        "anchor", req, raw(changed), capture_id="changed-time", captured_at=AT
    )
    failed = F.evaluate_continuation(d, captures)
    assert failed["continuation"]["status"] == "anchor_invalid"
    assert "target time" in failed["stages"][-1]["error"]
    missing = F.capture_response(
        "target",
        F.evaluate_continuation(d, {})["next_request"],
        None,
        capture_id="missing",
        captured_at=AT,
    )
    failed = F.evaluate_continuation(d, {"target": missing})
    assert failed["counts"]["recorded_stage_attempts"] == 1
    assert failed["counts"]["received_model_responses"] == 0


def test_cli_append_only_capture_replay_export_and_tamper_detection(original, tmp_path):
    b, p = original
    root = tmp_path / "session"

    def file(name, value):
        path = tmp_path / name
        path.write_bytes(raw(value))
        return str(path)

    def cli(command, *args):
        return F.main([command, "--session", str(root), *args])

    assert (
        cli(
            "start",
            "--bundle",
            file("bundle.json", b),
            "--proposal",
            file("proposal.json", p),
            "--spec",
            file("query.json", query(b)),
        )
        == 0
    )
    assert (
        cli(
            "start",
            "--bundle",
            str(tmp_path / "bundle.json"),
            "--proposal",
            str(tmp_path / "proposal.json"),
            "--spec",
            str(tmp_path / "query.json"),
        )
        == 2
    )
    plan = F._read(root / "plan.json")
    assert F.session_outcome(root)["continuation"]["status"] == "awaiting_evidence"
    assert cli("evidence", "--spec", file("fact.json", evidence_spec(plan))) == 0
    assert F.session_outcome(root)["continuation"]["status"] == "awaiting_context_review"
    assert cli("evidence", "--spec", str(tmp_path / "fact.json")) == 2
    ev = F._read(root / "evidence.json")
    assert cli("context", "--spec", file("context.json", context_spec(b, plan, ev))) == 0
    assert F.session_outcome(root)["continuation"]["status"] == "awaiting_draft"
    assert cli("draft") == 0
    for stage in F.STAGES:
        assert cli("next") == 0
        request = F._read(root / ("request-" + stage + ".json"))
        reply_path = file("reply-" + stage + ".json", reply_for(stage, request))
        arguments = (
            "--stage",
            stage,
            "--reply",
            reply_path,
            "--capture-id",
            "cli-" + stage,
            "--at",
            AT,
        )
        assert cli("capture", *arguments) == 0
        captured = (root / ("capture-" + stage + ".json")).read_bytes()
        assert cli("capture", *arguments) == 2
        assert (root / ("capture-" + stage + ".json")).read_bytes() == captured
    export = tmp_path / "outcome.json"
    assert cli("export", "--output", str(export)) == 0
    assert F._read(export)["continuation"]["answer"] == "yes"
    assert cli("export", "--output", str(export)) == 2
    request_path = root / "request-target.json"
    request = F._read(request_path)
    request["prompt"] += "changed"
    request_path.write_bytes(raw(request))
    assert cli("status") == 2


def test_cli_rejects_duplicate_json_keys_and_symlink_artifacts(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_bytes(b'{"value":true,"value":false}')
    with pytest.raises(ValueError, match="duplicate"):
        F._read(bad)
    alias = tmp_path / "alias.json"
    alias.symlink_to(bad)
    with pytest.raises(ValueError, match="regular"):
        F._read(alias)


def test_nonactionable_query_status_never_asks_for_evidence(original, tmp_path):
    b, p = original
    root = tmp_path / "deferred"
    F.start_session(root, b, p, query(b, kind="source_meaning"))
    out = F.session_outcome(root)
    assert out["continuation"]["status"] == "interpretation_review_required"
    assert out["original"]["answer"] == "abstain"
    assert out["next_request"] is None
