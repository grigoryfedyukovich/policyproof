"""Successor controls for the focused pilot's observed failure classes."""

import copy
import json

import pytest
import test_commitment_repair as fixture

from bench import commitment_repair_v2 as repair


def proposal(old=None):
    raw = fixture.proposal(old)
    raw.pop("changes")
    raw.update(rationales=[], withdrawals=[], factual_readings=[])
    return raw


def rationale(*kinds):
    return dict(
        components=kinds,
        reason="Correct the cited interpretation.",
        evidence=[fixture.cite(s) for s in ("question", "scenario", "policy_text")],
    )


def withdrawal(assertion):
    return dict(
        assertion=assertion,
        reason="Alternative attachment of the question's condition.",
        evidence=[fixture.cite("question")],
    )


def check(raw, old=None, **kwargs):
    return repair.assess(fixture.PUBLIC, fixture.parent() if old is None else old, raw, **kwargs)


def test_retention_keeps_question_fact_and_inputs():
    raw = proposal()
    before = copy.deepcopy(raw)
    result = check(raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["change_receipts"] == [] and raw == before
    assert result["newly_validated"] and result["answer_origin"] == "validated_candidate"


def test_rejected_premise_loss_preserves_artifact_but_withholds_answer():
    raw = proposal()
    raw["formula"]["premise"] = fixture.ref("member")
    raw["observations"] = raw["observations"][:1]
    result = check(raw)
    assert result["disposition"] == "REJECTED_PARENT_PRESERVED"
    assert result["parent_answer"] == "yes" and result["answer"] == "abstain"
    assert result["after"]["answer"] == "abstain"
    assert not result["newly_validated"] and result["parent_preserved"]


def test_supported_addition_needs_ledger_not_an_exact_new_fact_delta():
    old = fixture.parent()
    old["premise"] = fixture.ref("member")
    raw = proposal(old)
    raw["formula"]["premise"] = fixture.parent()["premise"]
    raw["prior_disposition"] = "new"
    result = check(raw, old)
    assert result["applied"] and result["answer"] == "yes"
    assert result["change_receipts"] == []


def test_old_symbol_description_receipt_is_computed_not_guessed():
    raw = proposal()
    raw["formula"]["declarations"][2]["description"] = "Literal booking permission."
    fixture.correct(raw)
    raw["rationales"] = [rationale("symbol", "query", "rule")]
    result = check(raw)
    assert result["applied"]
    assert {(r["component"], r["component_id"]) for r in result["change_receipts"]} == {
        ("symbol", "can_book"),
        ("query", "query"),
    }
    assert result["semantic_rationales"][0]["components"] == ["symbol", "query", "rule"]


def test_cited_rule_correction_still_requires_semantic_rationale():
    old = fixture.parent()
    old["rules"][0]["assertion"]["consequent"] = fixture.neg(fixture.ref("can_book"))
    raw = proposal(old)
    raw["formula"]["rules"] = fixture.parent()["rules"]
    fixture.correct(raw, kind="source_semantics")
    assert not check(raw, old)["applied"]
    raw["rationales"] = [rationale("rule")]
    result = check(raw, old)
    assert result["applied"] and result["before"]["answer"] == "no" and result["answer"] == "yes"


@pytest.mark.parametrize("bad", ["missing", "duplicate", "extra", "bad_quote"])
def test_withdrawals_remain_explicit_and_source_checked(bad):
    raw = proposal()
    raw["formula"]["premise"] = fixture.ref("member")
    raw["observations"] = raw["observations"][:1]
    fixture.correct(raw, "unresolved", "observation_support")
    w = withdrawal(fixture.ref("current"))
    raw["withdrawals"] = {
        "missing": [],
        "duplicate": [w, w],
        "extra": [w, withdrawal(fixture.ref("member"))],
        "bad_quote": [copy.deepcopy(w)],
    }[bad]
    if bad == "bad_quote":
        raw["withdrawals"][0]["evidence"][0]["quote"] = "invented"
    assert not check(raw)["applied"]


def test_explicit_withdrawal_is_not_union_backed_into_a_yes():
    raw = proposal()
    raw["formula"]["premise"] = fixture.ref("member")
    raw["observations"] = raw["observations"][:1]
    fixture.correct(raw, "unresolved", "observation_support")
    raw["withdrawals"] = [withdrawal(fixture.ref("current"))]
    result = check(raw)
    assert result["applied"] and result["answer"] == "abstain"
    assert result["change_receipts"][0]["component_id"] == repair.v1.fact_id(fixture.ref("current"))


def branch(raw):
    return dict(
        meaning="The card's currency is not asserted under this attachment.",
        premise=fixture.ref("member"),
        observations=raw["observations"][:1],
        withdrawals=[withdrawal(fixture.ref("current"))],
        evidence=[fixture.cite("question")],
        unresolved=True,
    )


def test_distinct_factual_branch_changes_premise_and_withholds_decision():
    raw = proposal()
    raw["prior_disposition"] = "unresolved"
    raw["factual_readings"] = [branch(raw)]
    result = check(raw)
    assert result["disposition"] == "NEEDS_FACT_REVIEW" and result["answer"] == "abstain"
    assert result["after"]["answer"] == "yes" and not result["applied"]
    assert result["factual_readings"][0]["diagnostic"]["answer"] == "abstain"


@pytest.mark.parametrize(
    "bad",
    ["same_premise", "missing_withdrawal", "decision_fact", "bad_quote", "silent_uncertainty"],
)
def test_invalid_factual_branches_cannot_release_main_answer(bad):
    raw = proposal()
    raw["prior_disposition"] = "unresolved"
    b = branch(raw)
    if bad == "same_premise":
        b["premise"] = raw["formula"]["premise"]
    if bad == "missing_withdrawal":
        b["withdrawals"] = []
    if bad == "decision_fact":
        b["observations"][0] = fixture.fact(fixture.ref("can_book"), "question", "my current card")
    if bad == "bad_quote":
        b["evidence"][0]["quote"] = "not in source"
    if bad == "silent_uncertainty":
        raw["prior_disposition"] = "retained"
    raw["factual_readings"] = [b]
    result = check(raw)
    assert result["errors"] and result["answer"] == "abstain" and not result["applied"]


def test_target_alternatives_still_require_actual_question_citation():
    raw = proposal()
    raw["target"]["alternatives"] = [fixture.alternative(fixture.neg(fixture.ref("can_book")))]
    raw["target"]["alternatives"][0]["evidence"] = [fixture.cite("policy_text")]
    raw["prior_disposition"] = "unresolved"
    result = check(raw)
    assert result["errors"] and result["answer"] == "abstain"
    assert "QUESTION citation" in repair.PROMPT


def test_distinct_target_query_remains_separate_from_factual_readings():
    raw = proposal()
    raw["target"]["alternatives"] = [fixture.alternative(fixture.neg(fixture.ref("can_book")))]
    raw["prior_disposition"] = "unresolved"
    result = check(raw)
    assert result["disposition"] == "NEEDS_TARGET_REVIEW" and not result["factual_readings"]


def test_target_preparation_has_no_parent_or_diagnostics(tmp_path):
    path = tmp_path / "public.json"
    path.write_text(json.dumps(fixture.PUBLIC))
    job = tmp_path / "job"
    repair.prepare_target(path, job)
    request = json.loads((job / "request.json").read_bytes())
    assert request["payload"] == {"public": fixture.PUBLIC}
    assert "parent" not in request["payload"] and "diagnostics" not in request["payload"]
    response = dict(
        reviewer="independent synthetic reviewer",
        parent_and_reference_unseen=True,
        status="resolved",
        selected=dict(
            meaning="Booking permission",
            mode="permission",
            actor="questioner",
            scope="room booking",
            evidence=[fixture.cite("question")],
        ),
        rationale="Literal question.",
    )
    envelope = dict(
        request_sha256=request["request_sha256"],
        provider="synthetic",
        model="synthetic",
        settings="no model call",
        response=response,
    )
    (job / "response.json").write_text(json.dumps(envelope))
    result = repair.collect(job)
    assert result["disposition"] == "TARGET_RECORDED" and result["answer"] == "abstain"
    assert repair.collect(job) == result


def test_exposed_reviewer_cannot_certify_independence():
    with pytest.raises(ValueError):
        repair.assess_target(
            fixture.PUBLIC, dict(reviewer="exposed", parent_and_reference_unseen=False)
        )


def prepare_job(tmp_path):
    for name, value in (("public", fixture.PUBLIC), ("parent", fixture.parent())):
        (tmp_path / (name + ".json")).write_text(json.dumps(value))
    job = tmp_path / "job"
    repair.prepare(tmp_path / "public.json", tmp_path / "parent.json", job)
    request = json.loads((job / "request.json").read_bytes())
    envelope = dict(
        request_sha256=request["request_sha256"],
        provider="synthetic",
        model="synthetic",
        settings="no model call",
        response=proposal(),
    )
    return job, envelope


def test_repair_collection_seals_first_reply_and_does_not_recompute(tmp_path, monkeypatch):
    job, envelope = prepare_job(tmp_path)
    blob = json.dumps(envelope).encode()
    (job / "response.json").write_bytes(blob)
    result = repair.collect(job)
    assert result["applied"] and result["answer"] == "yes"
    assert (job / "captured-response.json").read_bytes() == blob

    def fail(*args, **kwargs):
        raise AssertionError("completed collection must not execute again")

    monkeypatch.setattr(repair, "assess", fail)
    assert repair.collect(job) == result
    (job / "response.json").write_bytes(blob + b" ")
    with pytest.raises(ValueError, match="immutable file differs"):
        repair.collect(job)


@pytest.mark.parametrize("bad", ["outer_field", "wrong_request", "duplicate_key", "trailer"])
def test_strict_transport_still_captures_and_rejects_first_bytes(tmp_path, bad):
    job, envelope = prepare_job(tmp_path)
    if bad == "outer_field":
        envelope["response_attempts"] = 1
    if bad == "wrong_request":
        envelope["request_sha256"] = "0" * 64
    blob = json.dumps(envelope).encode()
    if bad == "duplicate_key":
        blob = b'{"model":"duplicate",' + blob[1:]
    if bad == "trailer":
        blob += b"\\n"
    (job / "response.json").write_bytes(blob)
    result = repair.collect(job)
    assert result["disposition"] == "TRANSPORT_REJECTED" and result["answer"] == "abstain"
    assert (job / "captured-response.json").read_bytes() == blob


def test_changed_source_refuses_collection(tmp_path, monkeypatch):
    job, envelope = prepare_job(tmp_path)
    (job / "response.json").write_text(json.dumps(envelope))
    monkeypatch.setattr(repair, "source_identity", lambda: {})
    with pytest.raises(ValueError, match="source/environment changed"):
        repair.collect(job)


def test_global_inconsistency_is_not_rescued_by_receipts():
    raw = proposal()
    raw["formula"]["premise"] = fixture.both(
        fixture.ref("member"), fixture.neg(fixture.ref("member"))
    )
    result = check(raw)
    assert not result["applied"] and result["answer"] == "abstain"


def test_rule_rationale_cannot_substitute_question_for_policy_citation():
    old = fixture.parent()
    old["rules"][0]["assertion"]["consequent"] = fixture.neg(fixture.ref("can_book"))
    raw = proposal(old)
    raw["formula"]["rules"] = fixture.parent()["rules"]
    fixture.correct(raw, kind="source_semantics")
    r = rationale("rule")
    r["evidence"] = [fixture.cite("question")]
    raw["rationales"] = [r]
    assert not check(raw, old)["applied"]


def adjudication(raw=None, status="resolved"):
    raw = proposal() if raw is None else raw
    return dict(
        reviewer="unexposed synthetic reviewer",
        parent_and_reference_unseen=True,
        status=status,
        selected={
            **{k: raw["target"][k] for k in ("meaning", "mode", "actor", "scope")},
            "evidence": [fixture.cite("question")],
        },
        alternatives=[],
        rationale="Literal question.",
    )


def test_v1_reply_cannot_escape_v2_rejection_through_diagnostic_fallback():
    # It passes v1, but its obsolete changes field is forbidden by v2.
    result = check(fixture.proposal())
    assert result["errors"] and not result["applied"] and result["answer"] == "abstain"
    assert result["parent_preserved"] and not result["newly_validated"]


def test_independent_target_is_binding_not_optional_prose():
    raw = proposal()
    bound = adjudication(raw)
    assert check(raw, target_adjudication=bound)["independent_target_bound"]
    raw["target"]["mode"] = "guidance"
    result = check(raw, target_adjudication=bound)
    assert not result["applied"] and result["answer"] == "abstain"


def test_independently_ambiguous_target_cannot_be_claimed_exact():
    raw = proposal()
    bound = adjudication(raw, "ambiguous")
    bound["alternatives"] = [{**bound["selected"], "mode": "guidance"}]
    assert check(raw, target_adjudication=bound)["errors"]
    raw["target"]["alignment"] = "ambiguous"
    raw["prior_disposition"] = "unresolved"
    assert check(raw, target_adjudication=bound)["disposition"] == "NEEDS_TARGET_REVIEW"


def test_prepare_binds_only_completed_source_only_adjudication(tmp_path):
    source = tmp_path / "public.json"
    source.write_text(json.dumps(fixture.PUBLIC))
    target_job = tmp_path / "target"
    repair.prepare_target(source, target_job)
    request = json.loads((target_job / "request.json").read_bytes())
    envelope = dict(
        request_sha256=request["request_sha256"],
        provider="synthetic",
        model="synthetic",
        settings="no model call",
        response=adjudication(),
    )
    (target_job / "response.json").write_text(json.dumps(envelope))
    repair.collect(target_job)
    parent_path = tmp_path / "parent.json"
    parent_path.write_text(json.dumps(fixture.parent()))
    job = tmp_path / "repair"
    repair.prepare(source, parent_path, job, adjudication_job=target_job)
    bound = json.loads((job / "request.json").read_bytes())["payload"]
    assert bound["target_adjudication"] == repair.collect(target_job)["adjudication"]
    assert bound["adjudication_binding"]["request_sha256"] == request["request_sha256"]
    changed = dict(fixture.PUBLIC, id="other")
    source.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="exact public input"):
        repair.prepare(source, parent_path, tmp_path / "other", adjudication_job=target_job)
