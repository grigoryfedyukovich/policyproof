"""Opt-in recovery of a sealed PolicyProof CLI timeout before any model reply."""

from __future__ import annotations

import fcntl
import math
import os
import re
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa


@dataclass(frozen=True)
class RecoveryJob:
    original: Path
    request_sha256: str
    stdin_sha256: str
    terminal_sha256: str


class _UnverifiedOwner(ValueError):
    pass


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"regular evidence file required: {path.name}")
    return path.read_bytes()


def _checked(path: Path, digest: str) -> bytes:
    raw = _read(path)
    if io._digest(raw) != digest:
        raise ValueError(f"frozen bytes changed: {path.name}")
    return raw


def _save(path: Path, raw: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(raw)


def _publish(path: Path, raw: bytes) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}-", delete=False
    ) as stream:
        staged = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            os.link(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def _save_terminal(slot: Path, terminal: dict[str, Any]) -> None:
    _publish(slot / "terminal.json", io._canonical(terminal))


@contextmanager
def _slot_lock(slot: Path, binding: bytes, *, first_attempt: bool = False) -> Iterator[bool]:
    # Acquire ownership before publishing a claim. Keep the lock inode stable
    # across restarts so workers cannot acquire different locks for one slot.
    path = slot.with_suffix(".lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("regular recovery lock required")
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        recorded = stream.read()
        if not recorded:
            if os.path.lexists(slot) and (not first_attempt or _first_attempt_started(slot)):
                # A completed legacy slot can still be read. Its missing lock
                # cannot prove that an incomplete legacy slot is abandoned.
                if slot.is_symlink() or not slot.is_dir() or not (slot / "terminal.json").is_file():
                    raise _UnverifiedOwner("recovery ownership could not be verified")
                terminal = qa._strict(_read(slot / "terminal.json"))
                if not first_attempt and terminal.get("status") not in {"recovered", "failure"}:
                    raise ValueError("unrecognized legacy recovery terminal")
                expected = qa._strict(binding)
                attempt = qa._strict(_read(slot / "attempt.json"))
                if attempt.get("argv") != expected["argv"]:
                    raise ValueError("legacy attempt command differs from the frozen run")
                if not first_attempt and (
                    any(
                        attempt.get(name) != expected[name]
                        for name in ("request_sha256", "stdin_sha256", "timeout_seconds")
                    )
                    or attempt.get("original_terminal_sha256") != expected["terminal_sha256"]
                ):
                    raise ValueError("legacy recovery does not match frozen inputs")
            stream.write(binding)
            stream.flush()
        elif recorded != binding:
            raise ValueError("recovery ownership or frozen inputs could not be verified")
        yield True


def _close_existing_slot(
    slot: Path, request: dict[str, Any], binding: dict[str, Any]
) -> dict[str, Any]:
    if slot.is_symlink() or not slot.is_dir():
        raise ValueError("regular recovery slot required")
    path = slot / "terminal.json"
    if os.path.lexists(path):
        raw = _read(path)
        terminal = qa._strict(raw)
        if terminal.get("status") == "recovered":
            replay_recovered_prediction(
                slot, request_sha256=binding["request_sha256"], terminal_sha256=io._digest(raw)
            )
        elif terminal.get("status") == "interrupted":
            if terminal.get("original_terminal_sha256") != binding["terminal_sha256"]:
                raise ValueError("interruption belongs to a different original attempt")
            _verify_interruption(slot, terminal)
        elif terminal.get("status") == "failure":
            _check_terminal_logs(slot, terminal)
            if "receipt" in terminal:
                io.verify_capture_receipt(
                    terminal["receipt"],
                    request_bytes=_checked(slot / "request.json", binding["request_sha256"]),
                    reply_bytes=_read(slot / "response.json"),
                )
        else:
            raise ValueError("unknown recovery terminal status")
        return terminal
    return _finish_abandoned_attempt(slot, request, binding)


_PROCESS_FILES = (
    "attempt.json",
    "completion.json",
    "response.json",
    "events.jsonl",
    "stderr.log",
)
_ATTEMPT_FILES = ("request.json", "stdin.txt", *_PROCESS_FILES)
_COMPLETION_PROTOCOL = "policy-qa-process-completion-v1"
_ATTEMPT_BINDING_FIELDS = ("argv", "cwd", "timeout_seconds", "request_sha256", "stdin_sha256")


def _verify_interruption(slot: Path, terminal: dict[str, Any]) -> None:
    for name, digest in terminal["recorded_files"].items():
        if name not in _ATTEMPT_FILES:
            raise ValueError("unexpected interrupted evidence filename")
        _checked(slot / name, digest)


def _check_terminal_logs(slot: Path, terminal: dict[str, Any]) -> bytes:
    events = _checked(slot / "events.jsonl", terminal["event_sha256"])
    _checked(slot / "stderr.log", terminal["stderr_sha256"])
    if "completion_sha256" in terminal:
        completion = qa._strict(_checked(slot / "completion.json", terminal["completion_sha256"]))
        _checked(slot / "attempt.json", completion["attempt_sha256"])
    return events


def _events(raw: bytes) -> list[dict[str, Any]]:
    return [qa._strict(line) for line in raw.splitlines() if line.strip()]


def _validate(
    request: dict[str, Any], raw: bytes, receipt: dict[str, Any], request_bytes: bytes
) -> dict[str, Any]:
    io.verify_capture_receipt(receipt, request_bytes=request_bytes, reply_bytes=raw)
    # Match the original CLI transport's response-schema check as well as the
    # native policy-QA validator, including for protocols without receipt input.
    from jsonschema import Draft202012Validator

    if not Draft202012Validator(request["response_schema"]).is_valid(qa._strict(raw)):
        raise ValueError("recovered response violates the frozen schema")
    return qa.validate_prediction(
        request,
        raw,
        trusted_prediction_receipt=(
            receipt if request["protocol"] in qa._CAPTURE_BOUND_PREDICTIONS else None
        ),
    )


def recover_prediction(
    original: Path,
    recovery_root: Path,
    *,
    request_sha256: str,
    stdin_sha256: str,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    resume: bool = False,
) -> dict[str, Any]:
    """Spend at most one recovery slot for this original job in the run's recovery root.

    The caller supplies hashes and command from its sealed run. Keep the same
    recovery root across restarts. An interrupted or existing slot is consumed.
    The original attempt, including its timeout, stays available for scoring.
    With resume enabled, report live ownership, replay completed slots or seal
    abandoned slots from their completed process records when available. Only
    untouched slots can launch.
    """
    if (
        original.is_symlink()
        or not original.is_dir()
        or not re.fullmatch(io.JOB_PATTERN, original.name)
    ):
        raise ValueError("regular opaque original job directory required")
    if recovery_root.is_symlink() or not recovery_root.is_dir():
        raise ValueError("regular recovery root required")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("positive recovery timeout required")
    request_bytes = _checked(original / "request.json", request_sha256)
    payload = _checked(original / "stdin.txt", stdin_sha256)
    first = qa._strict(_checked(original / "terminal.json", terminal_sha256))
    if first.get("status") == "interrupted":
        return {"status": "ineligible"}
    events = _check_terminal_logs(original, first)
    if qa._strict(_read(original / "attempt.json")).get("argv") != argv:
        raise ValueError("recovery command differs from the first attempt")
    try:
        event_types = [event.get("type") for event in _events(events)]
    except ValueError:
        return {"status": "ineligible"}
    if not (
        "exit_code" in first
        and first["exit_code"] is None
        and first.get("quota") is False
        and first.get("accepted_transport") is False
        and first.get("tool_activity") == []
        and "receipt" not in first
        and not os.path.lexists(original / "response.json")
        and event_types == ["thread.started", "turn.started"]
    ):
        return {"status": "ineligible"}

    request = qa._strict(request_bytes)
    qa.verify_prediction_request(request)
    slot = recovery_root / original.name
    binding = {
        "request_sha256": request_sha256,
        "stdin_sha256": stdin_sha256,
        "terminal_sha256": terminal_sha256,
        "argv": argv,
        "cwd": str(cwd),
        "timeout_seconds": timeout_seconds,
    }
    with _slot_lock(slot, io._canonical(binding)) as owned:
        if not owned:
            if resume:
                return {"status": "active"}
            raise FileExistsError(slot)
        if resume and os.path.lexists(slot):
            return _close_existing_slot(slot, request, binding)
        slot.mkdir()  # An interrupted claim is never reused for dispatch.
        _save(slot / "request.json", request_bytes)
        _save(slot / "stdin.txt", payload)
        return _run_attempt(slot, request, payload, binding)


def _run_attempt(
    slot: Path,
    request: dict[str, Any],
    payload: bytes,
    binding: dict[str, Any],
) -> dict[str, Any]:
    attempt = {name: binding[name] for name in _ATTEMPT_BINDING_FIELDS}
    attempt["started_at_epoch"] = time.time()
    if "terminal_sha256" in binding:
        attempt["original_terminal_sha256"] = binding["terminal_sha256"]
    attempt_bytes = io._canonical(attempt)
    _save(slot / "attempt.json", attempt_bytes)
    launch_error = None
    try:
        child = subprocess.run(
            binding["argv"],
            cwd=binding["cwd"],
            input=payload,
            capture_output=True,
            timeout=binding["timeout_seconds"],
        )
        code, stdout, stderr = child.returncode, child.stdout, child.stderr
    except subprocess.TimeoutExpired as error:
        code, stdout, stderr = None, error.stdout or b"", error.stderr or b""
    except OSError as error:
        code, stdout, stderr = None, b"", b""
        launch_error = str(error)
    _save(slot / "events.jsonl", stdout)
    _save(slot / "stderr.log", stderr)
    completion = {
        "protocol": _COMPLETION_PROTOCOL,
        "attempt_sha256": io._digest(attempt_bytes),
        "exit_code": code,
        "launch_error": launch_error,
        "finished_at_epoch": time.time(),
        "event_sha256": io._digest(stdout),
        "stderr_sha256": io._digest(stderr),
    }
    _publish(slot / "completion.json", io._canonical(completion))
    return _finish_attempt(slot, request, binding)


def _finish_attempt(slot: Path, request: dict[str, Any], binding: dict[str, Any]) -> dict[str, Any]:
    completion_bytes = _read(slot / "completion.json")
    completion = qa._strict(completion_bytes)
    code = completion["exit_code"]
    launch_error = completion["launch_error"]
    finished_at = completion["finished_at_epoch"]
    if (
        completion["protocol"] != _COMPLETION_PROTOCOL
        or (code is not None and type(code) is not int)
        or (launch_error is not None and (code is not None or not isinstance(launch_error, str)))
        or type(finished_at) is not float
        or not math.isfinite(finished_at)
    ):
        raise ValueError("invalid process completion record")
    attempt = qa._strict(_checked(slot / "attempt.json", completion["attempt_sha256"]))
    if any(attempt.get(name) != binding[name] for name in _ATTEMPT_BINDING_FIELDS) or attempt.get(
        "original_terminal_sha256"
    ) != binding.get("terminal_sha256"):
        raise ValueError("process completion does not bind the frozen attempt")
    request_sha256 = binding["request_sha256"]
    request_bytes = _checked(slot / "request.json", request_sha256)
    _checked(slot / "stdin.txt", binding["stdin_sha256"])
    stdout = _checked(slot / "events.jsonl", completion["event_sha256"])
    stderr = _checked(slot / "stderr.log", completion["stderr_sha256"])
    terminal: dict[str, Any] = {
        "exit_code": code,
        "finished_at_epoch": finished_at,
        "completion_sha256": io._digest(completion_bytes),
        "event_sha256": completion["event_sha256"],
        "stderr_sha256": completion["stderr_sha256"],
        "status": "failure",
    }
    first_attempt = "terminal_sha256" not in binding
    reply_path = slot / "response.json"
    if first_attempt:
        tail = (stdout[-6000:] + stderr[-6000:]).lower()
        terminal.update(
            accepted_transport=False,
            tool_activity=[],
            quota=code != 0
            and any(
                marker in tail
                for marker in (
                    b"usage limit",
                    b"quota exceeded",
                    b"rate limit exceeded",
                    b"insufficient_quota",
                )
            ),
        )
    try:
        recovered_events = _events(stdout)
        items = [
            e["item"]
            for e in recovered_events
            if e.get("type") in {"item.started", "item.updated", "item.completed"}
        ]
        messages = [
            e["item"]["text"]
            for e in recovered_events
            if e.get("type") == "item.completed" and e["item"].get("type") == "agent_message"
        ]
        if messages:
            raw = messages[0].encode()
            if os.path.lexists(reply_path):
                if _read(reply_path) != raw:
                    raise ValueError("saved reply differs from the completed event stream")
            else:
                # The slot is locked and the request has been checked above.
                # Publish the literal first message atomically, without replacing it.
                _publish(reply_path, raw)
            terminal["receipt"] = io._capture_receipt(request_sha256, raw)
        if first_attempt:
            terminal["tool_activity"] = sorted(
                {
                    item["type"]
                    for item in items
                    if item.get("type") not in {"agent_message", "reasoning"}
                }
            )
        if launch_error is not None:
            raise ValueError(launch_error)
        if code is None:
            raise ValueError("request_timeout" if first_attempt else "recovery_timeout")
        if (
            code != 0
            or len(messages) != 1
            or sum(e.get("type") == "turn.completed" for e in recovered_events) != 1
            or any(item.get("type") not in {"agent_message", "reasoning"} for item in items)
            or any(e.get("type") in {"error", "turn.failed"} for e in recovered_events)
        ):
            raise ValueError(
                "prediction_transport_failure" if first_attempt else "recovery_transport_failure"
            )
        checked = _validate(request, raw, terminal["receipt"], request_bytes)
        if checked["status"] != "valid":
            raise ValueError(str(checked["error"]))
        terminal["status"] = "completed" if first_attempt else "recovered"
        if first_attempt:
            terminal["accepted_transport"] = True
        terminal["answer"] = checked["proposal"]["answer"]
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        terminal["error"] = str(error)
    if "receipt" not in terminal and os.path.lexists(reply_path):
        raise ValueError("saved reply does not bind to the completed event stream")
    _save_terminal(slot, terminal)
    return terminal


def _finish_abandoned_attempt(
    slot: Path, request: dict[str, Any], binding: dict[str, Any]
) -> dict[str, Any]:
    if os.path.lexists(slot / "completion.json"):
        try:
            return _finish_attempt(slot, request, binding)
        except (KeyError, ValueError):
            # Preserve inconsistent or incomplete evidence without crediting a reply.
            pass
    terminal: dict[str, Any] = {
        "status": "interrupted",
        "finished_at_epoch": time.time(),
        "recorded_files": {
            name: io._digest(_read(slot / name))
            for name in _ATTEMPT_FILES
            if os.path.lexists(slot / name)
        },
    }
    if "terminal_sha256" in binding:
        terminal.update(
            error="recovery_interrupted", original_terminal_sha256=binding["terminal_sha256"]
        )
    else:
        terminal.update(
            error="prediction_interrupted",
            exit_code=None,
            accepted_transport=False,
            tool_activity=[],
            quota=False,
        )
    _save_terminal(slot, terminal)
    return terminal


def replay_recovered_prediction(
    slot: Path, *, request_sha256: str, terminal_sha256: str
) -> dict[str, Any]:
    """Read a frozen successful recovery through the normal QA validator."""
    if slot.is_symlink() or not slot.is_dir():
        raise ValueError("regular recovery slot required")
    terminal = qa._strict(_checked(slot / "terminal.json", terminal_sha256))
    if terminal.get("status") != "recovered" or terminal.get("exit_code") != 0:
        raise ValueError("recovery did not produce a valid reply")
    request_bytes = _checked(slot / "request.json", request_sha256)
    _check_terminal_logs(slot, terminal)
    checked = _validate(
        qa._strict(request_bytes), _read(slot / "response.json"), terminal["receipt"], request_bytes
    )
    if checked["status"] != "valid" or checked["proposal"]["answer"] != terminal["answer"]:
        raise ValueError("recovered prediction no longer matches its terminal record")
    return checked


def resume_recovery_batch(
    jobs: Sequence[RecoveryJob],
    recovery_root: Path,
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Visit each registered slot once, leaving a batch open if any owner is active."""
    if len({job.original.name for job in jobs}) != len(jobs):
        raise ValueError("duplicate recovery job in batch")
    results = {}
    for job in jobs:
        try:
            result = recover_prediction(
                job.original,
                recovery_root,
                request_sha256=job.request_sha256,
                stdin_sha256=job.stdin_sha256,
                terminal_sha256=job.terminal_sha256,
                argv=argv,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                resume=True,
            )
        except _UnverifiedOwner:
            result = {"status": "ownership_unverified"}
        results[job.original.name] = result
    return {
        "complete": all(
            row["status"] not in {"active", "ownership_unverified"} for row in results.values()
        ),
        "slots": results,
    }


@dataclass(frozen=True)
class PredictionJob:
    original: Path
    request_sha256: str
    stdin_sha256: str


def _first_attempt_started(slot: Path) -> bool:
    return any(os.path.lexists(slot / name) for name in ("terminal.json", *_PROCESS_FILES))


def _first_slot(
    job: PredictionJob,
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool,
) -> dict[str, Any]:
    slot = job.original
    if slot.is_symlink() or not slot.is_dir() or not re.fullmatch(io.JOB_PATTERN, slot.name):
        raise ValueError("regular opaque first-attempt job directory required")
    request_bytes = _checked(slot / "request.json", job.request_sha256)
    payload = _checked(slot / "stdin.txt", job.stdin_sha256)
    if not payload.endswith(request_bytes):
        raise ValueError("frozen prompt does not end with its request")
    request = qa._strict(request_bytes)
    qa.verify_prediction_request(request)
    io.check_model_request(request)
    binding = {
        "stage": "prediction",
        "request_sha256": job.request_sha256,
        "stdin_sha256": job.stdin_sha256,
        "argv": argv,
        "cwd": str(cwd),
        "timeout_seconds": timeout_seconds,
    }
    try:
        with _slot_lock(slot, io._canonical(binding), first_attempt=True) as owned:
            if not owned:
                return {"status": "active"}
            terminal_path = slot / "terminal.json"
            if not os.path.lexists(terminal_path):
                if _first_attempt_started(slot):
                    _finish_abandoned_attempt(slot, request, binding)
                elif not dispatch:
                    return {"status": "untouched"}
                else:
                    _run_attempt(slot, request, payload, binding)
            raw = _read(terminal_path)
            terminal = qa._strict(raw)
            if terminal.get("status") == "interrupted":
                _verify_interruption(slot, terminal)
            else:
                _check_terminal_logs(slot, terminal)
                if "receipt" in terminal:
                    io.verify_capture_receipt(
                        terminal["receipt"],
                        request_bytes=request_bytes,
                        reply_bytes=_read(slot / "response.json"),
                    )
            return {
                "status": terminal.get(
                    "status", "completed" if terminal["accepted_transport"] else "failure"
                ),
                "terminal_sha256": io._digest(raw),
                "quota": terminal["quota"],
            }
    except _UnverifiedOwner:
        return {"status": "ownership_unverified"}


def resume_first_attempt_batch(
    jobs: Sequence[PredictionJob],
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Resume a sealed first-attempt wave, with a ledger entry for every slot."""
    if len({job.original.name for job in jobs}) != len(jobs):
        raise ValueError("duplicate first-attempt job in batch")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("positive prediction timeout required")
    results = {
        job.original.name: _first_slot(
            job, argv=argv, cwd=cwd, timeout_seconds=timeout_seconds, dispatch=False
        )
        for job in jobs
    }
    quota = any(row.get("quota") for row in results.values())
    for job in jobs:
        if quota:
            break
        if results[job.original.name]["status"] == "untouched":
            row = _first_slot(
                job, argv=argv, cwd=cwd, timeout_seconds=timeout_seconds, dispatch=True
            )
            results[job.original.name] = row
            quota = bool(row.get("quota"))
    return {
        "complete": all("terminal_sha256" in row for row in results.values()),
        "quota": quota,
        "slots": results,
    }
