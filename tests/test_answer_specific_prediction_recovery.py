"""Recovery spends one distinct slot and never replaces the first attempt."""

import subprocess
import sys

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as recovery
from tests.test_answer_specific_review import PUBLIC, proposal, raw

START = b'{"type":"thread.started"}\n{"type":"turn.started"}\n'


def stream(reply):
    return (
        START
        + raw({"type": "item.completed", "item": {"type": "agent_message", "text": reply.decode()}})
        + b'\n{"type":"turn.completed"}\n'
    )


def prepare(tmp_path, *, protocol=qa.PREDICTION_PROTOCOL, events=START, changes=None):
    original = tmp_path / ("j-" + "1" * 24)
    original.mkdir()
    root = tmp_path / "recoveries"
    root.mkdir()
    request = qa.prepare_prediction({**PUBLIC, "id": "c-" + "1" * 24}, protocol=protocol)
    request_bytes = io._canonical(request)
    payload = b"exact prompt\n" + request_bytes
    reply = raw(proposal(request))
    argv = [
        sys.executable,
        "-c",
        f"import sys; assert sys.stdin.buffer.read()=={payload!r}; sys.stdout.buffer.write({stream(reply)!r})",
    ]
    terminal = {
        "exit_code": None,
        "quota": False,
        "accepted_transport": False,
        "tool_activity": [],
        "event_sha256": io._digest(events),
        "stderr_sha256": io._digest(b""),
        **(changes or {}),
    }
    terminal_bytes = io._canonical(terminal)
    for name, content in {
        "request.json": request_bytes,
        "stdin.txt": payload,
        "events.jsonl": events,
        "stderr.log": b"",
        "terminal.json": terminal_bytes,
        "attempt.json": io._canonical({"argv": argv}),
    }.items():
        (original / name).write_bytes(content)
    opts = {
        "request_sha256": io._digest(request_bytes),
        "stdin_sha256": io._digest(payload),
        "terminal_sha256": io._digest(terminal_bytes),
        "argv": argv,
        "cwd": tmp_path,
        "timeout_seconds": 10,
    }
    return original, root, opts


@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL, qa.PREDICTION_PROTOCOL_V8])
def test_real_subprocess_recovers_and_replays_exact_reply(tmp_path, protocol):
    original, root, opts = prepare(tmp_path, protocol=protocol)
    original_files = {p.name: p.read_bytes() for p in original.iterdir()}
    outcome = recovery.recover_prediction(original, root, **opts)
    assert outcome["status"] == "recovered" and outcome["answer"] == "yes"
    assert original_files == {p.name: p.read_bytes() for p in original.iterdir()}
    slot = root / original.name
    sealed = io._digest((slot / "terminal.json").read_bytes())
    replay = recovery.replay_recovered_prediction(
        slot, request_sha256=opts["request_sha256"], terminal_sha256=sealed
    )
    assert replay["proposal"]["answer"] == "yes"
    with pytest.raises(FileExistsError):
        recovery.recover_prediction(original, root, **opts)
    (slot / "response.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="does not bind"):
        recovery.replay_recovered_prediction(
            slot, request_sha256=opts["request_sha256"], terminal_sha256=sealed
        )


@pytest.mark.parametrize(
    ("events", "changes", "existing"),
    [
        (START, {"exit_code": 0}, False),
        (START, {"quota": True}, False),
        (START, {}, True),
        (START, {"receipt": {}}, False),
        (
            START + b'{"type":"item.completed","item":{"type":"agent_message","text":""}}\n',
            {},
            False,
        ),
        (START + b'{"type":"item.updated"', {}, False),
        (START + b'{"type":"turn.completed"}\n', {}, False),
    ],
)
def test_only_confirmed_pre_response_timeouts_qualify(tmp_path, events, changes, existing):
    original, root, opts = prepare(tmp_path, events=events, changes=changes)
    if existing:
        (original / "response.json").write_bytes(b"")
    assert recovery.recover_prediction(original, root, **opts) == {"status": "ineligible"}
    assert not list(root.iterdir())


@pytest.mark.parametrize("variant", ["timeout", "malformed"])
def test_recovery_failure_does_not_spend_another_attempt(tmp_path, monkeypatch, variant):
    original, root, opts = prepare(tmp_path)

    def fail(*args, **kwargs):
        if variant == "timeout":
            raise subprocess.TimeoutExpired(opts["argv"], 10, output=START)
        return subprocess.CompletedProcess(opts["argv"], 0, stream(b"{malformed"), b"")

    monkeypatch.setattr(recovery.subprocess, "run", fail)
    result = recovery.recover_prediction(original, root, **opts)
    assert result["status"] == "failure" and "answer" not in result
    slot = root / original.name
    if variant == "malformed":
        assert (slot / "response.json").read_bytes() == b"{malformed"
    assert (slot / "terminal.json").is_file()
    with pytest.raises(FileExistsError):
        recovery.recover_prediction(original, root, **opts)


def test_tampered_event_log_is_not_eligible(tmp_path):
    original, root, opts = prepare(tmp_path)
    (original / "events.jsonl").write_bytes(b"")
    with pytest.raises(ValueError, match="frozen bytes changed"):
        recovery.recover_prediction(original, root, **opts)
    assert not list(root.iterdir())
