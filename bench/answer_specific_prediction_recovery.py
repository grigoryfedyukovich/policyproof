"""Opt-in recovery of a sealed PolicyProof CLI timeout before any model reply."""

from __future__ import annotations

import math
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa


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
) -> dict[str, Any]:
    """Spend at most one recovery slot for this original job in the run's recovery root.

    The caller supplies hashes and command from its sealed run. Keep the same
    recovery root across restarts. An interrupted or existing slot is consumed.
    The original attempt, including its timeout, stays available for scoring.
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
    events = _checked(original / "events.jsonl", first["event_sha256"])
    _checked(original / "stderr.log", first["stderr_sha256"])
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
    slot.mkdir()  # Exclusive claim, including across processes.
    _save(slot / "request.json", request_bytes)
    _save(slot / "stdin.txt", payload)
    _save(
        slot / "attempt.json",
        io._canonical(
            {
                "argv": argv,
                "started_at_epoch": time.time(),
                "timeout_seconds": timeout_seconds,
                "original_terminal_sha256": terminal_sha256,
                "request_sha256": request_sha256,
                "stdin_sha256": stdin_sha256,
            }
        ),
    )
    launch_error = None
    try:
        child = subprocess.run(
            argv, cwd=cwd, input=payload, capture_output=True, timeout=timeout_seconds
        )
        code, stdout, stderr = child.returncode, child.stdout, child.stderr
    except subprocess.TimeoutExpired as error:
        code, stdout, stderr = None, error.stdout or b"", error.stderr or b""
    except OSError as error:
        code, stdout, stderr = None, b"", b""
        launch_error = str(error)
    _save(slot / "events.jsonl", stdout)
    _save(slot / "stderr.log", stderr)
    terminal: dict[str, Any] = {
        "exit_code": code,
        "finished_at_epoch": time.time(),
        "event_sha256": io._digest(stdout),
        "stderr_sha256": io._digest(stderr),
        "status": "failure",
    }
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
            terminal["receipt"] = io.capture_reply(slot, request_sha256, raw)
        if launch_error is not None:
            raise ValueError(launch_error)
        if code is None:
            raise ValueError("recovery_timeout")
        if (
            code != 0
            or len(messages) != 1
            or sum(e.get("type") == "turn.completed" for e in recovered_events) != 1
            or any(item.get("type") not in {"agent_message", "reasoning"} for item in items)
            or any(e.get("type") in {"error", "turn.failed"} for e in recovered_events)
        ):
            raise ValueError("recovery_transport_failure")
        checked = _validate(request, raw, terminal["receipt"], request_bytes)
        if checked["status"] != "valid":
            raise ValueError(str(checked["error"]))
        terminal["status"] = "recovered"
        terminal["answer"] = checked["proposal"]["answer"]
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        terminal["error"] = str(error)
    _save(slot / "terminal.json", io._canonical(terminal))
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
    _checked(slot / "events.jsonl", terminal["event_sha256"])
    _checked(slot / "stderr.log", terminal["stderr_sha256"])
    checked = _validate(
        qa._strict(request_bytes), _read(slot / "response.json"), terminal["receipt"], request_bytes
    )
    if checked["status"] != "valid" or checked["proposal"]["answer"] != terminal["answer"]:
        raise ValueError("recovered prediction no longer matches its terminal record")
    return checked
