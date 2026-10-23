"""Persisted adapter invariants and rollback controls; no benchmark/model."""

import hashlib
import json

import pytest
from app.refinement.controller import Reason, RefinementStopped

from bench.refinement_runtime import RefinementRuntime


def fixture(tmp_path, **kwargs):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    for filename in ("formalize_car.json", "scenario.json", "question.json"):
        (bundle / filename).write_text(json.dumps({"value": filename}))
    payload = {"refine_diagnostics": [{"reason": "source omission"}]}
    prompt = bundle / "refine_question.prompt.txt"
    prompt.write_text(json.dumps(payload))
    (bundle / "manifest.json").write_text(
        json.dumps(
            {
                "phases": {
                    "refine_question": {
                        "prompt_sha256": hashlib.sha256(prompt.read_bytes()).hexdigest()
                    }
                }
            }
        )
    )
    runtime = RefinementRuntime(
        bundle,
        policy="Synthetic policy",
        scenario="Explicit fact",
        question="Exact target",
        semantic_view=lambda phase, value: value,
        split_prompt=lambda folder, phase: (
            "",
            json.loads((folder / f"{phase}.prompt.txt").read_text()),
        ),
        validate_generation=kwargs.pop("validator", lambda folder, car_only: None),
        **kwargs,
    )
    return runtime, payload


def edit_question(folder):
    (folder / "question.json").write_text('{"value": "repaired question"}')
    return {"stage": "refinement_committed"}


def test_budget_and_pending_request_survive_runtime_restart(tmp_path):
    runtime, payload = fixture(tmp_path, total=1, per_owner=1)
    first = runtime.issue("refine_question", payload)
    recreated = RefinementRuntime(
        runtime.bundle,
        policy="Synthetic policy",
        scenario="Explicit fact",
        question="Exact target",
        semantic_view=runtime.semantic_view,
        split_prompt=runtime.split_prompt,
        validate_generation=runtime.validate_generation,
    )
    assert recreated.issue("refine_question", payload) == first
    with pytest.raises(RefinementStopped, match="exhausted"):
        recreated.issue("refine_car", {"other": "defect"})
    with recreated.edit() as controller:
        assert len(controller.state.requests) == 1
    # Already-issued work remains finishable at the cap.
    recreated.apply(edit_question, ("question",))
    with recreated.edit() as controller:
        assert controller.state.requests[0].status == "accepted"


def test_preflight_failure_changes_no_live_base_and_is_terminal(tmp_path):
    def reject(folder, car_only):
        raise ValueError("source binding rejected")

    runtime, payload = fixture(tmp_path, validator=reject)
    runtime.issue("refine_question", payload)
    before = (runtime.bundle / "question.json").read_bytes()
    with pytest.raises(ValueError, match="source binding"):
        runtime.apply(edit_question, ("question",))
    assert (runtime.bundle / "question.json").read_bytes() == before
    with runtime.edit() as controller:
        assert controller.state.stop_reason == Reason.REJECTED


def test_atomic_journal_is_persisted_before_live_executor(tmp_path):
    runtime, payload = fixture(tmp_path)
    runtime.issue("refine_question", payload)

    def operation(folder):
        if folder == runtime.bundle:
            state = json.loads((folder / runtime.filename).read_text())
            assert state["in_flight"] is not None
        return edit_question(folder)

    runtime.apply(operation, ("question",))
    with runtime.edit() as controller:
        assert controller.state.in_flight is None
        assert len(controller.state.seen_generations) == 2


def test_changed_prompt_is_rejected_before_live_application(tmp_path):
    runtime, payload = fixture(tmp_path)
    runtime.issue("refine_question", payload)
    (runtime.bundle / "refine_question.prompt.txt").write_text("modified")
    with pytest.raises(ValueError, match="changed issued prompt"):
        runtime.apply(edit_question, ("question",))
    assert json.loads((runtime.bundle / "question.json").read_text())["value"] == "question.json"


def test_parallel_editor_cannot_enter_an_active_application(tmp_path):
    runtime, _ = fixture(tmp_path)
    with runtime.edit():
        with pytest.raises(ValueError, match="locked"):
            with runtime.edit():
                pass
    assert not (runtime.bundle / ".refinement_controller.lock").exists()


def test_manual_base_edit_is_detected_on_next_entry(tmp_path):
    runtime, _ = fixture(tmp_path)
    (runtime.bundle / "question.json").write_text('{"value":"untracked"}')
    with pytest.raises(ValueError, match="untracked base edit"):
        with runtime.edit():
            pass


def test_budget_cannot_be_changed_on_restart(tmp_path):
    runtime, _ = fixture(tmp_path, total=1)
    with pytest.raises(ValueError, match="immutable"):
        RefinementRuntime(
            runtime.bundle,
            policy="Synthetic policy",
            scenario="Explicit fact",
            question="Exact target",
            semantic_view=runtime.semantic_view,
            split_prompt=runtime.split_prompt,
            validate_generation=runtime.validate_generation,
            total=6,
        )


def test_live_input_race_is_detected_after_isolated_validation(tmp_path):
    runtime, payload = fixture(tmp_path)
    runtime.issue("refine_question", payload)

    def validator(folder, car_only):
        (runtime.bundle / "question.json").write_text('{"value":"external change"}')

    runtime.validate_generation = validator
    with pytest.raises(ValueError, match="input changed during preflight"):
        runtime.apply(edit_question, ("question",))
    assert json.loads((runtime.bundle / "question.json").read_text())["value"] == "external change"
    state = json.loads((runtime.bundle / runtime.filename).read_text())
    assert state["in_flight"] is None


def test_volatile_pack_ids_do_not_create_new_review_attempts(tmp_path):
    runtime, payload = fixture(tmp_path)
    first = runtime.issue(
        "refine_question", {**payload, "proposal_id": "first", "translator_id": "t1"}
    )
    again = runtime.issue(
        "refine_question", {**payload, "proposal_id": "second", "translator_id": "t2"}
    )
    assert first.request_id == again.request_id
    with runtime.edit() as controller:
        assert len(controller.state.requests) == 1


@pytest.mark.parametrize("mode", ["preview", "apply"])
def test_candidate_construction_failure_is_terminal_and_leaves_live_files_alone(tmp_path, mode):
    runtime, payload = fixture(tmp_path, validator=lambda *a: pytest.fail("validator should not run"))
    phase = "refine_car" if mode == "preview" else "refine_question"
    if mode == "preview":
        prompt = runtime.bundle / "refine_car.prompt.txt"
        prompt.write_text(json.dumps(payload))
        manifest = json.loads((runtime.bundle / "manifest.json").read_text())
        manifest["phases"][phase] = {"prompt_sha256": hashlib.sha256(prompt.read_bytes()).hexdigest()}
        (runtime.bundle / "manifest.json").write_text(json.dumps(manifest))
    runtime.issue(phase, payload)
    before = {p.name: p.read_bytes() for p in runtime.bundle.iterdir()
              if p.is_file() and p.name != runtime.filename}

    def invalid_candidate(folder):
        assert folder != runtime.bundle
        (folder / "formalize_car.json").write_text('{"invalid candidate": true}')
        raise ValueError("raw CAR schema rejected")

    with pytest.raises(ValueError, match="raw CAR schema rejected"):
        if mode == "preview":
            runtime.preview(invalid_candidate)
        else:
            runtime.apply(invalid_candidate, ("question",))
    assert {p.name: p.read_bytes() for p in runtime.bundle.iterdir()
            if p.is_file() and p.name != runtime.filename} == before
    with runtime.edit() as controller:
        assert controller.state.stop_reason == Reason.REJECTED
    with pytest.raises(RefinementStopped, match="rejected"):
        runtime.issue(phase, payload)
    if mode == "preview":
        with pytest.raises(RefinementStopped, match="rejected"):
            runtime.preview(lambda *a: pytest.fail("rejected preview was retried"))
