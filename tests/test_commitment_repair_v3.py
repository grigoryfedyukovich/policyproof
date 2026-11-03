"""Quote location, operator bookkeeping and prospective nonempty-cohort gates."""

import copy
import json

import pytest
import test_commitment_repair as fixture
import test_commitment_repair_v2 as previous

from bench import commitment_repair_v3 as repair


def quote(source, text=None):
    return dict(source=source, quote=text or fixture.PUBLIC[source])


def authored(raw):
    raw = copy.deepcopy(raw)
    raw.pop("parent_sha256")
    raw.pop("prior_disposition")
    raw["unresolved"] = False

    def walk(value, path=""):
        if isinstance(value, dict):
            if {"start", "end", "quote"} <= set(value):
                source = value.get("source") or ("policy_text" if ".rules" in path else "question")
                return dict(source=source, quote=value["quote"])
            return {k: walk(v, path + "." + k) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, path) for v in value]
        return value

    return walk(raw)


def proposal(old=None):
    return authored(previous.proposal(old))


def check(raw, old=None, **kwargs):
    return repair.assess(fixture.PUBLIC, fixture.parent() if old is None else old, raw, **kwargs)


def test_quote_location_unicode_and_no_input_mutation():
    public = dict(fixture.PUBLIC, question="May José enter? 😀")
    raw = quote("question", "José")
    old = copy.deepcopy((public, raw))
    result = repair.locate(public, raw)
    assert result == dict(source="question", quote="José", start=4, end=8)
    assert (public, raw) == old


@pytest.mark.parametrize("text,selected", [("abc", "absent"), ("abc abc", "abc"), ("aaa", "aa")])
def test_absent_repeated_and_overlapping_quotes_fail(text, selected):
    with pytest.raises(ValueError):
        repair.locate(dict(fixture.PUBLIC, scenario=text), quote("scenario", selected))


def test_model_offsets_are_forbidden():
    raw = proposal()
    raw["observations"][0]["evidence"][0]["start"] = 0
    result = check(raw)
    assert not result["applied"] and result["errors"]
    assert result["after"]["answer"] == "yes"  # Diagnostic executes first.


def test_retention_uses_operator_hash_coordinates_and_transition():
    raw = proposal()
    before = copy.deepcopy(raw)
    result = check(raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["transition_receipt"]["prior_disposition"] == "retained"
    assert result["parent_sha256"] == repair.digest(repair.v1._formula(fixture.parent()))
    assert all(c["end"] > c["start"] for c in result["quote_receipts"])
    assert raw == before


@pytest.mark.parametrize(
    "extra",
    ["provider", "model", "settings", "request_sha256", "parent_sha256", "prior_disposition"],
)
def test_model_cannot_author_operator_fields(extra):
    raw = proposal()
    raw[extra] = "invented"
    result = check(raw)
    assert not result["applied"] and result["answer"] == "abstain"


def test_open_to_decisive_is_new_without_model_guessing():
    old = fixture.parent()
    old["premise"] = fixture.ref("member")
    raw = proposal(old)
    raw["formula"]["premise"] = fixture.parent()["premise"]
    result = check(raw, old)
    assert result["applied"] and result["answer"] == "yes"
    assert result["transition_receipt"]["prior_disposition"] == "new"


def test_query_meaning_change_is_corrected_even_from_open_parent():
    old = fixture.parent()
    old["premise"] = fixture.ref("member")
    v2raw = previous.proposal(old)
    v2raw["formula"]["premise"] = fixture.parent()["premise"]
    v2raw["formula"]["declarations"][2]["description"] = "Literal booking permission."
    fixture.correct(v2raw)
    v2raw["rationales"] = [previous.rationale("symbol", "query")]
    result = check(authored(v2raw), old)
    assert result["applied"] and result["answer"] == "yes"
    assert result["transition_receipt"]["prior_disposition"] == "corrected"


def test_rule_reversal_is_not_hidden_in_a_retention_tag():
    old = fixture.parent()
    old["rules"][0]["assertion"]["consequent"] = fixture.neg(fixture.ref("can_book"))
    v2raw = previous.proposal(old)
    v2raw["formula"]["rules"] = fixture.parent()["rules"]
    fixture.correct(v2raw, kind="source_semantics")
    v2raw["rationales"] = [previous.rationale("rule")]
    result = check(authored(v2raw), old)
    assert result["applied"] and result["before"]["answer"] == "no" and result["answer"] == "yes"
    assert result["transition_receipt"]["prior_disposition"] == "corrected"


def test_semantic_uncertainty_withholds_decisive_formula():
    raw = proposal()
    raw["unresolved"] = True
    result = check(raw)
    assert result["disposition"] == "NEEDS_SOURCE_REVIEW"
    assert result["after"]["answer"] == "yes" and result["answer"] == "abstain"
    assert not result["newly_validated"]


def test_false_flag_cannot_override_structured_target_uncertainty():
    raw = proposal()
    raw["target"]["alignment"] = "ambiguous"
    result = check(raw)
    assert result["disposition"] == "NEEDS_TARGET_REVIEW"
    assert result["transition_receipt"]["prior_disposition"] == "unresolved"


def test_factual_branches_compute_unresolved_transition():
    v2raw = previous.proposal()
    v2raw["factual_readings"] = [previous.branch(v2raw)]
    result = check(authored(v2raw))
    assert result["disposition"] == "NEEDS_FACT_REVIEW" and result["answer"] == "abstain"
    assert result["transition_receipt"]["fact_review"]


def test_silent_fact_loss_still_rejects_and_explicit_withdrawal_is_required():
    v2raw = previous.proposal()
    v2raw["formula"]["premise"] = fixture.ref("member")
    v2raw["observations"] = v2raw["observations"][:1]
    assert not check(authored(v2raw))["applied"]
    fixture.correct(v2raw, "unresolved", "observation_support")
    v2raw["withdrawals"] = [previous.withdrawal(fixture.ref("current"))]
    result = check(authored(v2raw))
    assert result["applied"] and result["answer"] == "abstain"
    assert result["parent_answer"] == "yes" and result["parent_preserved"]


def test_bad_quote_never_activates_executable_candidate():
    raw = proposal()
    raw["observations"][0]["evidence"][0]["quote"] = "invented membership"
    result = check(raw)
    assert result["after"]["answer"] == "yes"
    assert not result["applied"] and result["answer"] == "abstain"


def test_policy_rule_cannot_quote_scenario_instead():
    raw = proposal()
    raw["formula"]["rules"][0]["evidence"] = [quote("scenario")]
    assert not check(raw)["applied"]


def test_global_inconsistency_cannot_be_released():
    raw = proposal()
    raw["formula"]["premise"] = fixture.both(
        fixture.ref("member"), fixture.neg(fixture.ref("member"))
    )
    result = check(raw)
    assert not result["applied"] and result["answer"] == "abstain"


def test_explicit_withdrawal_is_classified_by_operator():
    raw = proposal()
    raw.update(action="withdraw", defect_kind="source_scope", evidence=[quote("policy_text")])
    result = check(raw)
    assert result["disposition"] == "WITHDRAWN" and result["answer"] == "abstain"
    assert result["transition_receipt"]["prior_disposition"] == "withdrawn"


def review(answer="yes", status="resolved"):
    selected = dict(
        meaning="Booking permission for this member and card.",
        mode="permission",
        actor="questioner",
        scope="room booking",
        evidence=[quote("question")],
    )
    return dict(
        target=dict(
            status=status,
            selected=selected,
            alternatives=[] if status == "resolved" else [{**selected, "mode": "guidance"}],
            rationale="Read the literal question.",
        ),
        reference=dict(
            status="unconditional_binary",
            answer=answer,
            rationale="The policy grants booking to the stated member with a current card.",
            evidence=[
                quote("question"),
                quote("policy_text", "Members with a current card may book a room."),
            ],
            missing_facts=[],
        ),
    )


def paths(tmp_path):
    public, parent = tmp_path / "public.json", tmp_path / "parent.json"
    public.write_text(json.dumps(fixture.PUBLIC))
    parent.write_text(json.dumps(fixture.parent()))
    return public, parent


def review_job(tmp_path, name, body=None, reviewer=None):
    public, _ = paths(tmp_path)
    job = tmp_path / name
    repair.prepare(public, job, reviewer_id=reviewer or name, independent=True)
    (job / "response.json").write_text(json.dumps(review() if body is None else body))
    repair.collect(job)
    return job


def test_schema_roots_resolve_and_dangling_refs_fail():
    for model in (repair.RepairReply, repair.ReviewReply, repair.Formula):
        repair.check_schema(model.model_json_schema())
    with pytest.raises(ValueError, match="dangling"):
        repair.check_schema({"properties": {"x": {"$ref": "#/$defs/absent"}}})


def test_direct_semantic_collection_keeps_raw_and_operator_provenance(tmp_path, monkeypatch):
    public, parent = paths(tmp_path)
    job = tmp_path / "job"
    repair.prepare(
        public, job, parent_path=parent, requested_model="synthetic-no-model-call", development=True
    )
    blob = json.dumps(proposal()).encode()
    (job / "response.json").write_bytes(blob)
    result = repair.collect(job)
    assert (
        result["applied"]
        and result["operator_metadata"]["requested_model"] == "synthetic-no-model-call"
    )
    assert (job / "captured-response.json").read_bytes() == blob

    def fail(*args, **kwargs):
        raise AssertionError("must not execute a sealed completion again")

    monkeypatch.setattr(repair, "assess", fail)
    assert repair.collect(job) == result
    (job / "response.json").write_bytes(blob + b" ")
    with pytest.raises(ValueError, match="immutable"):
        repair.collect(job)


@pytest.mark.parametrize("bad", ["envelope", "duplicate", "trailer"])
def test_body_is_not_a_flexible_legacy_envelope(tmp_path, bad):
    public, parent = paths(tmp_path)
    job = tmp_path / "job"
    repair.prepare(public, job, parent_path=parent, development=True)
    raw = json.dumps(proposal()).encode()
    if bad == "envelope":
        raw = json.dumps(dict(response=proposal(), provider="invented")).encode()
    if bad == "duplicate":
        raw = b'{"action":"retain",' + raw[1:]
    if bad == "trailer":
        raw += b"\\n"
    (job / "response.json").write_bytes(raw)
    result = repair.collect(job)
    assert not result["applied"] and result["answer"] == "abstain"
    assert (job / "captured-response.json").read_bytes() == raw


def test_source_only_review_has_no_metadata_or_labels_in_schema(tmp_path):
    public, _ = paths(tmp_path)
    job = tmp_path / "review"
    repair.prepare(public, job, reviewer_id="independent", independent=True)
    request = json.loads((job / "request.json").read_bytes())
    assert request["payload"] == {"public": fixture.PUBLIC}
    assert set(request["schema"]["properties"]) == {"target", "reference"}
    assert not {"provider", "model", "settings", "prior_disposition"} & set(
        repair.RepairReply.model_json_schema()["properties"]
    )


def test_independence_attestation_is_required(tmp_path):
    public, _ = paths(tmp_path)
    with pytest.raises(ValueError, match="attestation"):
        repair.prepare(public, tmp_path / "review", reviewer_id="unattested")


@pytest.mark.parametrize("reason", ["ambiguous", "disagree", "invalid"])
def test_empty_cohort_never_freezes_or_allows_generation(tmp_path, reason):
    a = review_job(tmp_path, "a")
    body = review(
        answer="no" if reason == "disagree" else "yes",
        status="ambiguous" if reason == "ambiguous" else "resolved",
    )
    if reason == "invalid":
        body["reference"]["evidence"][0]["quote"] = "not in question"
    b = review_job(tmp_path, "b", body)
    out = tmp_path / "cohort"
    with pytest.raises(ValueError, match="0 eligible"):
        repair.freeze_cohort([a, b], out)
    assert not out.exists()


def test_two_agreeing_source_reviewers_freeze_labels_before_generation(tmp_path):
    a, b = review_job(tmp_path, "a"), review_job(tmp_path, "b")
    out = tmp_path / "cohort"
    result = repair.freeze_cohort([a, b], out)
    assert result["eligible"][fixture.PUBLIC["id"]]["reference"] == "yes"
    job = tmp_path / "initial"
    repair.prepare_generation(out, fixture.PUBLIC["id"], job)
    request = json.loads((job / "request.json").read_bytes())
    assert set(request["payload"]) == {"public", "cohort_sha256"}
    assert request["payload"]["public"] == fixture.PUBLIC
    assert "reference" not in request["payload"] and "reviews" not in request["payload"]
    (job / "response.json").write_text(json.dumps(proposal()["formula"]))
    initial = repair.collect(job)
    assert initial["disposition"] == "INITIAL_RECORDED"
    assert repair.collect(job) == initial
    formula = json.loads((job / "formula.json").read_bytes())
    assert repair.v1.probe(formula, timeout_ms=2000, support=False)["answer"] == "yes"


def test_duplicate_reviewer_and_incomplete_reviews_cannot_form_consensus(tmp_path):
    a = review_job(tmp_path, "a", reviewer="same")
    b = review_job(tmp_path, "b", reviewer="same")
    with pytest.raises(ValueError, match="distinct"):
        repair.freeze_cohort([a, b], tmp_path / "cohort")
    with pytest.raises(ValueError, match="duplicate review job"):
        repair.freeze_cohort([a, a], tmp_path / "cohort")


def test_tampered_review_and_cohort_seals_stop_generation(tmp_path):
    a, b = review_job(tmp_path, "a"), review_job(tmp_path, "b")
    out = tmp_path / "cohort"
    repair.freeze_cohort([a, b], out)
    (a / "result.json").write_text("{}")
    with pytest.raises(ValueError):
        repair.prepare_generation(out, fixture.PUBLIC["id"], tmp_path / "initial")


def test_repair_requires_admission_or_explicit_development_mode(tmp_path):
    public, parent = paths(tmp_path)
    with pytest.raises(ValueError, match="frozen cohort"):
        repair.prepare(public, tmp_path / "repair", parent_path=parent)


def test_nonempty_minimum_is_a_real_gate(tmp_path):
    a, b = review_job(tmp_path, "a"), review_job(tmp_path, "b")
    with pytest.raises(ValueError, match="below required 2"):
        repair.freeze_cohort([a, b], tmp_path / "cohort", minimum_cases=2)


def test_resealed_label_edit_does_not_override_review_evidence(tmp_path):
    a, b = review_job(tmp_path, "a"), review_job(tmp_path, "b")
    out = tmp_path / "cohort"
    repair.freeze_cohort([a, b], out)
    record = json.loads((out / "cohort.json").read_bytes())
    record["eligible"][fixture.PUBLIC["id"]]["reference"] = "no"
    (out / "cohort.json").write_bytes(repair.canonical(record))
    (out / "done.json").write_bytes(repair.canonical(dict(cohort_sha256=repair.digest(record))))
    with pytest.raises(ValueError, match="source reviews"):
        repair.prepare_generation(out, fixture.PUBLIC["id"], tmp_path / "initial")


def test_mode_disagreement_cannot_be_hidden_by_same_answer(tmp_path):
    a = review_job(tmp_path, "a")
    body = review()
    body["target"]["selected"]["mode"] = "guidance"
    b = review_job(tmp_path, "b", body)
    with pytest.raises(ValueError, match="0 eligible"):
        repair.freeze_cohort([a, b], tmp_path / "cohort")


def test_source_changes_prevent_collection(tmp_path, monkeypatch):
    public, parent = paths(tmp_path)
    job = tmp_path / "job"
    repair.prepare(public, job, parent_path=parent, development=True)
    (job / "response.json").write_text(json.dumps(proposal()))
    monkeypatch.setattr(repair, "source_identity", lambda: {})
    with pytest.raises(ValueError, match="source/environment changed"):
        repair.collect(job)


def test_artifact_symlink_cannot_write_through_to_source(tmp_path):
    public, parent = paths(tmp_path)
    job = tmp_path / "job"
    repair.prepare(public, job, parent_path=parent, development=True)
    victim = tmp_path / "victim"
    victim.write_text("preserve")
    (job / "response.json").symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        repair.collect(job)
    assert victim.read_text() == "preserve"
