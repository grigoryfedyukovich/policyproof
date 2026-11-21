"""Exercise the native source-only timeout and replay boundary without a provider."""

import subprocess
from json import loads

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_source_audit as source
from tests.test_answer_specific_prediction_recovery import START, stream


def frozen_source(tmp_path):
    public = {
        "id": "c-" + "1" * 24,
        "policy_text": "A resident may use the online application portal.",
        "question": "Can I apply online?",
        "scenario": "I am a resident.",
    }
    request = source.prepare_source_review(public)
    raw = io._canonical(request)
    payload = b"Review the supplied text only and do not use tools.\n" + raw
    slot = tmp_path / ("j-" + "a" * 24)
    slot.mkdir()
    (slot / "request.json").write_bytes(raw)
    (slot / "stdin.txt").write_bytes(payload)
    job = recovery.PredictionJob(slot, io._digest(raw), io._digest(payload))
    root = tmp_path / "recoveries"
    root.mkdir()
    launch = {"argv": ["unused-provider"], "cwd": tmp_path, "timeout_seconds": 1}
    reply = {
        "answer": "yes",
        "basis": "decisive",
        "yes_means": "I can use the online portal to apply.",
        "reason": "The policy authorizes use by residents and I am a resident.",
        "evidence_ids": [cite["citation_id"] for cite in request["citation_catalog"]],
    }
    return job, root, launch, reply, payload


def first(job, launch):
    ledger = recovery.resume_first_attempt_batch([job], **launch, stage="source-adjudication")
    return ledger["slots"][job.original.name]


def fail_on_call(*args, **kwargs):
    raise AssertionError("unexpected provider call")


@pytest.mark.parametrize("status", ["valid", "invalid", "second_timeout"])
def test_recovery_revalidates_one_response_and_preserves_first_attempt(
    tmp_path, monkeypatch, status
):
    job, root, launch, reply, payload = frozen_source(tmp_path)
    if status == "invalid":
        reply["basis"] = "missing_fact"
    reply_bytes = io._canonical(reply)
    calls = []

    def provider(argv, *, cwd, input, capture_output, timeout):
        assert (argv, cwd, input, capture_output, timeout) == (
            launch["argv"],
            str(launch["cwd"]),
            payload,
            True,
            launch["timeout_seconds"],
        )
        calls.append(input)
        if len(calls) == 1 or status == "second_timeout":
            raise subprocess.TimeoutExpired(argv, timeout, output=START)
        return subprocess.CompletedProcess(argv, 0, stream(reply_bytes), b"")

    monkeypatch.setattr(recovery.subprocess, "run", provider)
    original = job.original
    first_result = first(job, launch)
    assert first_result["status"] == "failure"
    assert not (original / "response.json").exists()
    original_files = {path.name: path.read_bytes() for path in original.iterdir()}
    lock = original.with_suffix(".lock")
    recorded_lock = lock.read_bytes()
    options = {**launch, "terminal_sha256": first_result["terminal_sha256"]}
    recover = recovery.recover_source_adjudication
    assert recover(job, root, **options, dispatch=False) == {"status": "untouched"}
    assert len(calls) == 1 and not list(root.iterdir())
    result = recover(job, root, **options)
    resumed_slot = root / original.name
    if status == "valid":
        assert result["status"] == "recovered" and result["answer"] == "yes"
        assert (resumed_slot / "response.json").read_bytes() == reply_bytes
        io.verify_capture_receipt(
            result["receipt"],
            request_bytes=(original / "request.json").read_bytes(),
            reply_bytes=reply_bytes,
        )
    elif status == "invalid":
        assert result["status"] == "failure"
        assert result["error"] == "source adjudication answer and basis disagree"
        assert (resumed_slot / "response.json").read_bytes() == reply_bytes
    else:
        assert result["status"] == "failure" and result["error"] == "recovery_timeout"
        assert not (resumed_slot / "response.json").exists()
    assert len(calls) == 2
    monkeypatch.setattr(recovery.subprocess, "run", fail_on_call)
    assert recover(job, root, **options) == result
    assert recover(job, root, **options, dispatch=False) == result
    assert original_files == {path.name: path.read_bytes() for path in original.iterdir()}
    assert lock.read_bytes() == recorded_lock
    if status == "valid":
        terminal = resumed_slot / "terminal.json"
        terminal.write_bytes(io._canonical({**loads(terminal.read_bytes()), "answer": "no"}))
        with pytest.raises(ValueError, match="review no longer matches its terminal record"):
            recover(job, root, **options, dispatch=False)


@pytest.mark.parametrize("initial_activity", ["reply", "tool"])
def test_source_recovery_does_not_retry_after_response_or_tool(
    tmp_path, monkeypatch, initial_activity
):
    job, root, launch, reply, _ = frozen_source(tmp_path)
    events = (
        stream(io._canonical(reply))
        if initial_activity == "reply"
        else START + b'{"type":"item.started","item":{"type":"command_execution"}}\n'
    )

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output=events)

    monkeypatch.setattr(recovery.subprocess, "run", timeout)
    terminal = first(job, launch)["terminal_sha256"]
    monkeypatch.setattr(recovery.subprocess, "run", fail_on_call)
    assert recovery.recover_source_adjudication(job, root, terminal_sha256=terminal, **launch) == {
        "status": "ineligible"
    }
    assert not list(root.iterdir())


def test_source_recovery_requires_original_stage_and_launch_binding(tmp_path, monkeypatch):
    job, root, launch, _, _ = frozen_source(tmp_path)

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output=START)

    monkeypatch.setattr(recovery.subprocess, "run", timeout)
    original = first(job, launch)
    monkeypatch.setattr(recovery.subprocess, "run", fail_on_call)
    options = {**launch, "terminal_sha256": original["terminal_sha256"]}
    recover = recovery.recover_source_adjudication
    with pytest.raises(ValueError, match="recovery command differs"):
        recover(job, root, **{**options, "argv": ["different-provider"]})
    for changes in ({"timeout_seconds": 2}, {"cwd": root}):
        with pytest.raises(ValueError, match="frozen first"):
            recover(job, root, **{**options, **changes})
    lock = job.original.with_suffix(".lock")
    lock.write_bytes(io._canonical({**loads(lock.read_bytes()), "stage": "prediction"}))
    with pytest.raises(ValueError, match="frozen first-stage binding"):
        recover(job, root, **options)
    assert not list(root.iterdir())
