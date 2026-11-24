"""Recovery spends one distinct slot and never replaces the first attempt."""

import errno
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


def test_resume_counts_interruption_and_continues_with_untouched_job(tmp_path, monkeypatch):
    original, root, opts = prepare(tmp_path)
    other = tmp_path / ("j-" + "2" * 24)
    other.mkdir()
    for path in original.iterdir():
        (other / path.name).write_bytes(path.read_bytes())
    with monkeypatch.context() as patch:

        def interrupt(*args, **kwargs):
            raise KeyboardInterrupt

        patch.setattr(recovery.subprocess, "run", interrupt)
        with pytest.raises(KeyboardInterrupt):
            recovery.recover_prediction(original, root, resume=True, **opts)
    slot = root / original.name
    # An interruption after a capture must also leave those bytes intact.
    (slot / "response.json").write_bytes(b"preserved partial capture")
    before = {p.name: p.read_bytes() for p in slot.iterdir()}
    hashes = {field: opts[field] for field in ("request_sha256", "stdin_sha256", "terminal_sha256")}
    jobs = [recovery.RecoveryJob(path, **hashes) for path in (original, other)]
    dispatch = {field: opts[field] for field in ("argv", "cwd", "timeout_seconds")}
    result = recovery.resume_recovery_batch(jobs, root, **dispatch)
    terminal = result["slots"][original.name]
    assert result["complete"]
    assert terminal["status"] == "interrupted"
    assert terminal["recorded_files"] == {n: io._digest(raw) for n, raw in before.items()}
    assert all((slot / name).read_bytes() == value for name, value in before.items())
    assert result["slots"][other.name]["status"] == "recovered"
    with monkeypatch.context() as patch:

        def forbidden(*args, **kwargs):
            raise AssertionError("completed or interrupted slot was dispatched")

        patch.setattr(recovery.subprocess, "run", forbidden)
        assert recovery.recover_prediction(original, root, resume=True, **opts) == terminal
        assert (
            recovery.recover_prediction(other, root, resume=True, **opts)["status"] == "recovered"
        )
    assert len(list(root.glob("*/terminal.json"))) == 2


def test_resume_leaves_active_owner_in_control(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    original, root, opts = prepare(tmp_path)
    running, release = Event(), Event()
    spawn = subprocess.run

    def blocked(*args, **kwargs):
        running.set()
        assert release.wait(5)
        return spawn(*args, **kwargs)

    monkeypatch.setattr(recovery.subprocess, "run", blocked)
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(recovery.recover_prediction, original, root, resume=True, **opts)
        try:
            assert running.wait(5)
            assert recovery.recover_prediction(original, root, resume=True, **opts) == {
                "status": "active"
            }
            assert not (root / original.name / "terminal.json").exists()
        finally:
            release.set()
        assert future.result(timeout=10)["status"] == "recovered"


def test_resume_refuses_to_finalize_unowned_legacy_slot(tmp_path):
    original, root, opts = prepare(tmp_path)
    slot = root / original.name
    slot.mkdir()
    with pytest.raises(ValueError, match="ownership could not be verified"):
        recovery.recover_prediction(original, root, resume=True, **opts)
    assert not (slot / "terminal.json").exists()
    hashes = {field: opts[field] for field in ("request_sha256", "stdin_sha256", "terminal_sha256")}
    dispatch = {field: opts[field] for field in ("argv", "cwd", "timeout_seconds")}
    assert recovery.resume_recovery_batch(
        [recovery.RecoveryJob(original, **hashes)], root, **dispatch
    ) == {
        "complete": False,
        "slots": {original.name: {"status": "ownership_unverified"}},
    }


def test_completed_legacy_slot_remains_readable(tmp_path):
    original, root, opts = prepare(tmp_path)
    terminal = recovery.recover_prediction(original, root, **opts)
    (root / original.name).with_suffix(".lock").unlink()
    assert recovery.recover_prediction(original, root, resume=True, **opts) == terminal
    assert recovery.recover_prediction(original, root, resume=True, **opts) == terminal
    with pytest.raises(ValueError, match="frozen inputs"):
        recovery.recover_prediction(original, root, resume=True, **{**opts, "timeout_seconds": 11})


def first_batch_fixture(tmp_path):
    original, _, opts = prepare(tmp_path)
    slots = []
    for digit in "234":
        path = tmp_path / ("j-" + digit * 24)
        path.mkdir()
        for filename in ("request.json", "stdin.txt"):
            (path / filename).write_bytes((original / filename).read_bytes())
        slots.append(recovery.PredictionJob(path, opts["request_sha256"], opts["stdin_sha256"]))
    dispatch = {key: opts[key] for key in ("argv", "cwd", "timeout_seconds")}
    return slots, dispatch


@pytest.fixture(params=["prediction", "recovery"])
def resumable_attempt(tmp_path, request):
    if request.param == "prediction":
        jobs, dispatch = first_batch_fixture(tmp_path)
        job = jobs[0]

        def predict():
            result = recovery.resume_first_attempt_batch([job], **dispatch)
            assert result["complete"]
            return result["slots"][job.original.name]

        return job.original, predict, "completed"

    original, root, opts = prepare(tmp_path, protocol=qa.PREDICTION_PROTOCOL_V8)

    def retry():
        return recovery.recover_prediction(original, root, resume=True, **opts)

    return root / original.name, retry, "recovered"


def interrupt_before(monkeypatch, attempt, filename):
    publish = recovery._publish
    with monkeypatch.context() as patch:

        def interrupt(path, content):
            if path.name == filename:
                raise KeyboardInterrupt
            publish(path, content)

        patch.setattr(recovery, "_publish", interrupt)
        with pytest.raises(KeyboardInterrupt):
            attempt()


def forbid_dispatch(*args, **kwargs):
    raise AssertionError("reopened slot dispatched another response")


@pytest.mark.parametrize("boundary", ["response.json", "terminal.json"])
def test_resume_publishes_verified_completion(resumable_attempt, monkeypatch, boundary):
    slot, attempt, accepted_status = resumable_attempt
    interrupt_before(monkeypatch, attempt, boundary)
    assert not (slot / "terminal.json").exists()
    completion = (slot / "completion.json").read_bytes()
    reply_path = slot / "response.json"
    assert reply_path.exists() == (boundary == "terminal.json")
    expected_reply = raw(proposal(qa._strict((slot / "request.json").read_bytes())))
    if reply_path.exists():
        assert reply_path.read_bytes() == expected_reply
    original_files = {p.name: p.read_bytes() for p in slot.iterdir()}

    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    result = attempt()
    terminal = qa._strict((slot / "terminal.json").read_bytes())
    assert result["status"] == accepted_status == terminal["status"]
    assert terminal["answer"] == "yes"
    assert terminal["completion_sha256"] == io._digest(completion)
    assert terminal["finished_at_epoch"] == qa._strict(completion)["finished_at_epoch"]
    assert reply_path.read_bytes() == expected_reply
    assert all((slot / name).read_bytes() == value for name, value in original_files.items())
    assert attempt() == result
    (slot / "completion.json").write_bytes(completion + b"\n")
    with pytest.raises(ValueError, match="frozen bytes changed: completion.json"):
        attempt()


@pytest.mark.parametrize("changed", [None, "completion.json", "events.jsonl", "response.json"])
def test_resume_refuses_unverified_completion(resumable_attempt, monkeypatch, changed):
    slot, attempt, _ = resumable_attempt
    interrupt_before(
        monkeypatch, attempt, "completion.json" if changed is None else "terminal.json"
    )
    if changed is not None:
        (slot / changed).write_bytes(b"changed")
    original_files = {p.name: p.read_bytes() for p in slot.iterdir()}

    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    result = attempt()
    terminal = qa._strict((slot / "terminal.json").read_bytes())
    assert result["status"] == terminal["status"] == "interrupted"
    assert "answer" not in terminal
    assert terminal["recorded_files"] == {n: io._digest(raw) for n, raw in original_files.items()}
    assert all((slot / name).read_bytes() == value for name, value in original_files.items())
    assert attempt() == result


def test_resume_preserves_failed_exit_with_valid_reply(resumable_attempt, monkeypatch):
    slot, attempt, _ = resumable_attempt
    spawn = subprocess.run

    def fail(*args, **kwargs):
        child = spawn(*args, **kwargs)
        child.returncode = 1
        return child

    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", fail)
        interrupt_before(patch, attempt, "terminal.json")

    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    assert attempt()["status"] == "failure"
    terminal = qa._strict((slot / "terminal.json").read_bytes())
    assert terminal["exit_code"] == 1 and "answer" not in terminal
    assert "receipt" in terminal


def test_first_batch_resumes_after_interruption_without_redispatch(tmp_path, monkeypatch):
    slots, dispatch = first_batch_fixture(tmp_path)
    completed, abandoned, untouched = slots
    recovery.resume_first_attempt_batch([completed], **dispatch)
    original_terminal = (completed.original / "terminal.json").read_bytes()
    with monkeypatch.context() as patch:

        def interrupt(*args, **kwargs):
            raise KeyboardInterrupt

        patch.setattr(recovery.subprocess, "run", interrupt)
        with pytest.raises(KeyboardInterrupt):
            recovery.resume_first_attempt_batch([abandoned], **dispatch)
    result = recovery.resume_first_attempt_batch(slots, **dispatch)
    assert result["complete"]
    assert [row["status"] for row in result["slots"].values()] == [
        "completed",
        "interrupted",
        "completed",
    ]
    assert (completed.original / "terminal.json").read_bytes() == original_terminal
    assert not (abandoned.original / "response.json").exists()
    retry = recovery.RecoveryJob(
        abandoned.original,
        abandoned.request_sha256,
        abandoned.stdin_sha256,
        result["slots"][abandoned.original.name]["terminal_sha256"],
    )
    assert recovery.resume_recovery_batch([retry], tmp_path / "recoveries", **dispatch) == {
        "complete": True,
        "slots": {abandoned.original.name: {"status": "ineligible"}},
    }
    assert recovery.resume_first_attempt_batch(slots, **dispatch) == result


def test_first_batch_timeout_feeds_existing_recovery(tmp_path, monkeypatch):
    slots, dispatch = first_batch_fixture(tmp_path)
    job = slots[0]
    with monkeypatch.context() as patch:

        def timeout(*args, **kwargs):
            raise subprocess.TimeoutExpired(dispatch["argv"], 10, output=START)

        patch.setattr(recovery.subprocess, "run", timeout)
        result = recovery.resume_first_attempt_batch([job], **dispatch)
    failed = result["slots"][job.original.name]
    assert result["complete"] and failed["status"] == "failure"
    root = tmp_path / "recoveries"
    again = recovery.RecoveryJob(
        job.original, job.request_sha256, job.stdin_sha256, failed["terminal_sha256"]
    )
    end = recovery.resume_recovery_batch([again], root, **dispatch)
    assert end["complete"] and end["slots"][job.original.name]["status"] == "recovered"


def test_native_prediction_recovery_keeps_first_attempt_and_replays_exact_input(
    tmp_path, monkeypatch
):
    slots, launch = first_batch_fixture(tmp_path)
    job = slots[0]
    root = tmp_path / "recoveries"

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(launch["argv"], 10, output=START)

    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", timeout)
        first = recovery.resume_first_attempt_batch([job], **launch)["slots"][job.original.name]
    frozen = {path.name: path.read_bytes() for path in job.original.iterdir()}
    opts = {**launch, "terminal_sha256": first["terminal_sha256"]}
    with pytest.raises(ValueError, match="frozen first attempt"):
        recovery.recover_first_prediction(job, root, **{**opts, "timeout_seconds": 20})
    assert recovery.recover_first_prediction(job, root, **opts, dispatch=False) == {
        "status": "untouched"
    }
    assert not list(root.iterdir())

    recovered = recovery.recover_first_prediction(job, root, **opts)
    assert recovered["status"] == "recovered" and recovered["answer"] == "yes"
    resumed = root / job.original.name
    assert (resumed / "stdin.txt").read_bytes() == frozen["stdin.txt"]
    assert frozen == {path.name: path.read_bytes() for path in job.original.iterdir()}

    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    assert recovery.recover_first_prediction(job, root, **opts) == recovered
    assert recovery.recover_first_prediction(job, root, **opts, dispatch=False) == recovered
    (resumed / "stdin.txt").write_bytes(frozen["stdin.txt"] + b" ")
    with pytest.raises(ValueError, match="frozen bytes changed: stdin.txt"):
        recovery.recover_first_prediction(job, root, **opts, dispatch=False)


def test_native_prediction_recovery_rejects_legacy_timeout_without_completion(
    tmp_path, monkeypatch
):
    original, root, opts = prepare(tmp_path)
    job = recovery.PredictionJob(original, opts["request_sha256"], opts["stdin_sha256"])
    launch = {key: opts[key] for key in ("argv", "cwd", "timeout_seconds", "terminal_sha256")}
    attempt = {
        **{key: opts[key] for key in ("argv", "timeout_seconds", "request_sha256", "stdin_sha256")},
        "cwd": str(tmp_path),
    }
    (original / "attempt.json").write_bytes(io._canonical(attempt))
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    assert recovery.recover_first_prediction(job, root, **launch) == {"status": "ineligible"}
    assert not list(root.iterdir())


def test_first_batch_respects_archived_quota_before_dispatch(tmp_path, monkeypatch):
    slots, dispatch = first_batch_fixture(tmp_path)
    quota = slots[-1]
    with monkeypatch.context() as patch:

        def limited(*args, **kwargs):
            return subprocess.CompletedProcess(dispatch["argv"], 1, b"", b"quota exceeded")

        patch.setattr(recovery.subprocess, "run", limited)
        result = recovery.resume_first_attempt_batch([quota], **dispatch)
    assert result["quota"]
    result = recovery.resume_first_attempt_batch(slots, **dispatch)
    assert result["quota"] and not result["complete"]
    assert [row["status"] for row in result["slots"].values()] == [
        "untouched",
        "untouched",
        "failure",
    ]
    assert not any((job.original / "attempt.json").exists() for job in slots[:-1])


@pytest.mark.parametrize("failure_kind", ["initialization", "spawn", "arguments"])
def test_prethread_launcher_failure_stops_wave_and_keeps_untouched_jobs(
    tmp_path, monkeypatch, failure_kind
):
    slots, dispatch = first_batch_fixture(tmp_path)
    first, *untouched = slots

    def unavailable(*args, **kwargs):
        if failure_kind == "spawn":
            raise PermissionError("launcher cannot be started")
        if failure_kind == "arguments":
            return subprocess.CompletedProcess(
                dispatch["argv"],
                2,
                b"",
                b"error: unexpected argument '-' found\n\nUsage: codex exec [OPTIONS] [PROMPT]\n",
            )
        return subprocess.CompletedProcess(
            dispatch["argv"],
            1,
            b"",
            b"Warning: unable to open local state\n"
            b"Error: failed to initialize in-process app-server client: Operation not permitted\n",
        )

    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", unavailable)
        result = recovery.resume_first_attempt_batch(slots, **dispatch)
    assert result["startup_blocked"] and not result["complete"] and not result["quota"]
    failure = result["slots"][first.original.name]
    assert failure["status"] == "failure" and failure["launcher_failed"]
    assert all(result["slots"][job.original.name] == {"status": "untouched"} for job in untouched)
    assert not any((job.original / "attempt.json").exists() for job in untouched)
    first_terminal = (first.original / "terminal.json").read_bytes()

    replay = recovery.resume_first_attempt_batch(slots, **dispatch, dispatch=False)
    assert replay["slots"] == result["slots"]
    resumed = recovery.resume_first_attempt_batch(slots, **dispatch)
    assert resumed["complete"] and not resumed["startup_blocked"]
    assert resumed["slots"][first.original.name] == failure
    assert (first.original / "terminal.json").read_bytes() == first_terminal
    assert all(resumed["slots"][job.original.name]["status"] == "completed" for job in untouched)


def test_thread_failure_with_startup_like_diagnostic_does_not_stop_wave(tmp_path, monkeypatch):
    slots, dispatch = first_batch_fixture(tmp_path)
    calls = 0
    spawn = subprocess.run

    def fail_first(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return subprocess.CompletedProcess(
                dispatch["argv"],
                1,
                START,
                b"Error: failed to initialize in-process app-server client: generic failure\n",
            )
        return spawn(*args, **kwargs)

    monkeypatch.setattr(recovery.subprocess, "run", fail_first)
    ledger = recovery.resume_first_attempt_batch(slots, **dispatch)
    assert ledger["complete"] and not ledger["startup_blocked"]
    assert [row["status"] for row in ledger["slots"].values()] == [
        "failure",
        "completed",
        "completed",
    ]


def test_capture_storage_failure_closes_spent_slot_without_model_retry(tmp_path, monkeypatch):
    slots, launch = first_batch_fixture(tmp_path)
    first, *untouched = slots
    save = recovery._save
    spawn = subprocess.run
    completed_processes = 0

    def run(*args, **kwargs):
        nonlocal completed_processes
        child = spawn(*args, **kwargs)
        completed_processes += 1
        return child

    def out_of_space(path, value):
        if path.name == "events.jsonl":
            raise OSError(errno.ENOSPC, "capture storage is full", path)
        save(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", run)
        patch.setattr(recovery, "_save", out_of_space)
        with pytest.raises(OSError) as error:
            recovery.resume_first_attempt_batch(slots, **launch)
        assert error.value.errno == errno.ENOSPC

    assert completed_processes == 1
    original_attempt = (first.original / "attempt.json").read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", forbid_dispatch)
        ledger = recovery.resume_first_attempt_batch(slots, **launch, dispatch=False)
    assert not ledger["complete"]
    failure = ledger["slots"][first.original.name]
    assert failure["status"] == "interrupted"
    assert all(ledger["slots"][job.original.name] == {"status": "untouched"} for job in untouched)
    assert not (first.original / "response.json").exists()

    recovered_batch = recovery.resume_first_attempt_batch(slots, **launch)
    assert recovered_batch["complete"]
    assert recovered_batch["slots"][first.original.name] == failure
    assert (first.original / "attempt.json").read_bytes() == original_attempt
