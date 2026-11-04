"""Regression controls for target-bound scoring and native collection seals."""

import copy
import json

import pytest
import test_commitment_repair as fixture
import test_commitment_repair_v33 as repair_fixture
import test_repair_evaluation as old_fixture

from bench import commitment_repair_v34 as native
from bench import repair_evaluation_v2 as evaluation


def public(case_id="a"):
    return dict(fixture.PUBLIC, id=case_id)


def target(case_id="a"):
    return evaluation.seal_target(public(case_id), old_fixture.target())


def reference(case_id="a", answerability="determined_yes", certified=True):
    return evaluation.bind_reference(
        public(case_id),
        target(case_id),
        answerability=answerability,
        certified=certified,
        adjudication_id="source-only-review",
    )


def release(case_id="a", answer="yes"):
    return evaluation.bind_release(public(case_id), target(case_id), answer)


def test_same_anchors_do_not_hide_different_target_interpretations():
    a, b = old_fixture.review(), old_fixture.review()
    b["target"].update(meaning="Only the card condition, excluding suspension.")
    result = evaluation.reconcile(fixture.PUBLIC, [a, b])
    assert result["status"] == "needs_adjudication"
    assert result["differences"] == ["target_interpretation"]
    assert not result["certified"]


def test_reviewed_rephrasing_equivalence_binds_both_exact_targets_and_public():
    a, b = old_fixture.review(), old_fixture.review()
    b["target"].update(meaning="Different prose for the same reviewed permission.")
    equivalence = dict(
        public_sha256=evaluation.digest(fixture.PUBLIC),
        target_spec_sha256=[evaluation.digest(r["target"]) for r in (a, b)],
        adjudication_id="reviewed-equivalence",
        semantic_identity="booking-permission",
    )
    result = evaluation.reconcile(fixture.PUBLIC, [a, b], equivalence=equivalence)
    assert result["status"] == "agreement" and not result["certified"]
    b["target"]["scope_description"] = "A materially different interpretation."
    with pytest.raises(ValueError, match="equivalence binding"):
        evaluation.reconcile(fixture.PUBLIC, [a, b], equivalence=equivalence)
    with pytest.raises(ValueError, match="equivalence binding"):
        evaluation.reconcile(dict(fixture.PUBLIC, id="foreign"), [a, a], equivalence=equivalence)


def test_approval_and_available_route_are_distinct_even_with_same_quotes():
    a, b = old_fixture.review(), old_fixture.review()
    a["target"]["identity"]["parts"][0]["mode"] = "available_route"
    b["target"]["identity"]["parts"][0]["mode"] = "approved_outcome"
    result = evaluation.reconcile(fixture.PUBLIC, [a, b])
    assert "target_identity" in result["differences"]


def test_score_rejects_naked_answers_foreign_targets_and_foreign_public():
    with pytest.raises(ValueError):
        evaluation.score([reference()], {"a": "yes"})
    wrong_target = release()
    wrong_target["target_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="binding differs"):
        evaluation.score([reference()], {"a": wrong_target})
    wrong_public = release()
    wrong_public["public_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="binding differs"):
        evaluation.score([reference()], {"a": wrong_public})
    with pytest.raises(ValueError, match="binding differs"):
        evaluation.score([reference()], {"a": release()}, before={"a": wrong_public})
    with pytest.raises(ValueError, match="binding differs"):
        evaluation.score([reference(certified=False)], {"a": release()}, before={"a": wrong_public})


def test_all_release_risk_null_metrics_and_nine_transitions_remain_visible():
    refs = [reference(), reference("b", "conditional"), reference("c", certified=False)]
    scored = evaluation.score(
        refs,
        {"a": release(answer="abstain"), "b": release("b", "yes"), "c": release("c")},
        before={"a": release(), "b": release("b", "abstain"), "c": release("c", "abstain")},
        diagnostics={"a": "yes", "b": "no", "c": "abstain"},
    )
    assert scored["counts"] == dict(correct=0, wrong=1, abstain=1, unresolved=1)
    assert scored["precision_bounds"] == [0, 0.5]
    assert scored["selective_precision"] is None
    assert scored["transitions"]["correct_to_abstain"] == 1
    assert scored["transitions"]["abstain_to_wrong"] == 1
    assert len(scored["transitions"]) == 9
    assert evaluation.score([], {})["known_correct_yield"] is None


def jobs(tmp_path, case_ids=("a", "b", "c")):
    prepared = []
    for i, case_id in enumerate(case_ids):
        public_path, target_path = tmp_path / f"public{i}.json", tmp_path / f"target{i}.json"
        public_path.write_text(json.dumps(public(case_id)))
        target_path.write_text(json.dumps(target(case_id)))
        directory = tmp_path / f"job{i}"
        native.prepare(public_path, None, target_path, directory, development=True)
        args = tmp_path / f"args{i}.json"
        args.write_text(json.dumps(dict(model="synthetic-no-model-call", i=i)))
        prepared.append(dict(tag=f"t{i}", request=directory / "request.json", args=args))
    return prepared


def collect(job):
    raw = repair_fixture.proposal()
    initial = {k: raw[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    initial.update(action="initial", declarations=fixture.parent()["declarations"])
    directory = job["request"].parent
    (directory / "response.json").write_text(json.dumps(initial))
    return native.collect(directory)


def test_unrelated_references_cannot_fill_dispatched_binary_readiness(tmp_path):
    prepared = jobs(tmp_path, ("a",))
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    refs = [reference(f"unrelated{i}") for i in range(20)] + [reference(certified=False)]
    with pytest.raises(ValueError, match="inventory must equal"):
        ledger.create(prepared, native.source_identity(), references=refs)
    assert not ledger.directory.exists()
    with pytest.raises(ValueError, match="readiness"):
        ledger.create(
            prepared,
            native.source_identity(),
            references=[reference(certified=False)],
            minimum_binary=1,
        )


def test_multiple_arms_count_one_reference_and_must_share_public_target(tmp_path):
    prepared = jobs(tmp_path, ("a", "a"))
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    with pytest.raises(ValueError, match="readiness"):
        ledger.create(
            prepared, native.source_identity(), references=[reference()], minimum_binary=2
        )
    ledger.create(prepared, native.source_identity(), references=[reference()], minimum_binary=1)
    plan = json.loads((ledger.directory / "plan.json").read_bytes())
    assert plan["certified_binary_cases"] == 1


@pytest.mark.parametrize("field", ["public_sha256", "target_sha256"])
def test_request_reference_binding_checked_before_directory_creation(tmp_path, field):
    prepared = jobs(tmp_path, ("a",))
    wrong = reference()
    wrong[field] = "f" * 64
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    with pytest.raises(ValueError, match="binding differs"):
        ledger.create(prepared, native.source_identity(), references=[wrong], minimum_binary=1)
    assert not ledger.directory.exists()


def test_capture_without_verified_native_collection_cannot_seal(tmp_path):
    prepared = jobs(tmp_path, ("a",))
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), diagnostic=True)
    ledger.reserve("t0", native.source_identity())
    response = tmp_path / "raw.json"
    response.write_text("{}")
    ledger.finish("t0", response)
    with pytest.raises(ValueError, match="no verified native collection"):
        ledger.complete()
    with pytest.raises(FileNotFoundError):
        ledger.verify_collection("t0", {})


def test_native_collection_verification_is_persisted_idempotent_and_tamper_checked(tmp_path):
    prepared = jobs(tmp_path, ("a",))
    job = prepared[0]
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), references=[reference()], minimum_binary=1)
    ledger.reserve("t0", native.source_identity())
    result = collect(job)
    ledger.finish("t0", job["request"].with_name("response.json"))
    assert result["answer"] == "yes"
    foreign = dict(result, answer="no")
    with pytest.raises(ValueError, match="supplied result differs"):
        ledger.verify_collection("t0", foreign)
    assert ledger.verify_collection("t0", result)
    assert ledger.verify_collection("t0", copy.deepcopy(result))
    state = json.loads((ledger.directory / "state.json").read_bytes())
    assert len([e for e in state["events"] if e["kind"] == "collection_verified"]) == 1
    complete = ledger.complete()
    assert complete["evaluation_complete"] and complete["verified_collections"] == 1
    assert not complete["missing_tags"]
    job["request"].with_name("done.json").write_text("{}")
    with pytest.raises(ValueError, match="completion receipt differs"):
        ledger.complete()


@pytest.mark.parametrize("name", ["result.json", "captured-response.json", "parsed-response.json"])
def test_completion_rereads_verified_result_and_native_intermediates(tmp_path, name):
    prepared = jobs(tmp_path, ("a",))
    job = prepared[0]
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), diagnostic=True)
    ledger.reserve("t0", native.source_identity())
    result = collect(job)
    ledger.finish("t0", job["request"].with_name("response.json"))
    ledger.verify_collection("t0", result)
    job["request"].with_name(name).write_text("{}")
    with pytest.raises(ValueError):
        ledger.complete()


def test_missing_first_reply_remains_explicit_incomplete_evaluation(tmp_path):
    prepared = jobs(tmp_path, ("a",))
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), diagnostic=True)
    ledger.reserve("t0", native.source_identity())
    ledger.finish("t0")
    complete = ledger.complete()
    assert not complete["evaluation_complete"]
    assert complete["missing_tags"] == ["t0"] and complete["verified_collections"] == 0


@pytest.mark.parametrize("field", ["public_sha256", "target_sha256"])
def test_reauthored_done_cannot_hide_foreign_result_interpretation(tmp_path, field):
    prepared = jobs(tmp_path, ("a",))
    job = prepared[0]
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), diagnostic=True)
    ledger.reserve("t0", native.source_identity())
    result = collect(job)
    ledger.finish("t0", job["request"].with_name("response.json"))
    result[field] = "f" * 64
    job["request"].with_name("result.json").write_text(json.dumps(result))
    done_path = job["request"].with_name("done.json")
    done = json.loads(done_path.read_bytes())
    done["result_sha256"] = evaluation.digest(result)
    done_path.write_text(json.dumps(done))
    with pytest.raises(ValueError, match="result public or target binding differs"):
        ledger.verify_collection("t0", result)


def test_sealed_order_active_cap_attempt_budget_and_source_remain_enforced(tmp_path):
    prepared = jobs(tmp_path)
    ledger = evaluation.DispatchLedger(tmp_path / "ledger")
    ledger.create(prepared, native.source_identity(), diagnostic=True)
    with pytest.raises(ValueError, match="next unused"):
        ledger.reserve("t1", native.source_identity())
    with pytest.raises(ValueError, match="runtime"):
        ledger.reserve("t0", {})
    ledger.reserve("t0", native.source_identity())
    ledger.reserve("t1", native.source_identity())
    with pytest.raises(ValueError, match="active-job"):
        ledger.reserve("t2", native.source_identity())
    ledger.finish("t0")
    with pytest.raises(ValueError, match="no retries"):
        ledger.reserve("t0", native.source_identity())
