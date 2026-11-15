"""Freeze and recheck isolated dispatch arguments; never call a model or alter replies."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_completion as records
from bench import answer_specific_schema_presentation as presentation

PROTOCOL = "answer-specific-dispatch-preflight-v1"
TASK_PATTERN = r"[a-z0-9_]+"
_ARGUMENT_KEYS = {"task_name", "model", "fork_turns", "message", "reasoning_effort"}


def check_dispatch(request: dict[str, Any], arguments: dict[str, Any]) -> None:
    """Fail before freezing/sending on leakage, stale seals, schema or task syntax.

    This is an additive dispatch boundary. The historical byte writer and legacy
    blinding check retain their original contracts. No task-name normalization or
    schema correction is performed here.
    """
    io.check_model_request(request)
    expected = io._digest(
        io._canonical({k: v for k, v in request.items() if k != "request_sha256"})
    )
    if request.get("request_sha256") != expected:
        raise ValueError("model request seal changed")
    if not isinstance(arguments, dict) or set(arguments) - _ARGUMENT_KEYS:
        raise ValueError("unsupported dispatch arguments")
    name = arguments.get("task_name")
    if not isinstance(name, str) or not re.fullmatch(TASK_PATTERN, name):
        raise ValueError("task_name requires lowercase letters, digits and underscores")
    if arguments.get("fork_turns") != "none":
        raise ValueError("isolated dispatch requires fork_turns=none")
    for key in ("model", "message"):
        if not isinstance(arguments.get(key), str) or not arguments[key].strip():
            raise ValueError("nonempty dispatch " + key + " required")
    if "reasoning_effort" in arguments and (
        not isinstance(arguments["reasoning_effort"], str)
        or arguments["reasoning_effort"]
        not in {
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
            "ultra",
        }
    ):
        raise ValueError("unsupported reasoning effort")
    presentation.check_schema(request.get("response_schema"))


def _request(job_dir: Path, expected_byte_sha256: str) -> dict[str, Any]:
    if not re.fullmatch(io.JOB_PATTERN, job_dir.name):
        raise ValueError("opaque job directory required")
    if job_dir.is_symlink() or not job_dir.is_dir():
        raise ValueError("regular job directory required")
    if not isinstance(expected_byte_sha256, str) or not re.fullmatch(
        r"[a-f0-9]{64}", expected_byte_sha256
    ):
        raise ValueError("trusted request byte SHA-256 required")
    path = job_dir / "request.json"
    request = records._read(path)
    if io._digest(path.read_bytes()) != expected_byte_sha256:
        raise ValueError("frozen request bytes changed")
    return request


def freeze_dispatch(
    job_dir: Path, expected_request_byte_sha256: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Validate first, then exclusively freeze arguments and a sealed preflight.

    Apply separately to each newly prepared stage, including binary review. The
    caller retains failed cases in its denominator and records zero sent calls.
    No files are written for invalid input, no provider is contacted, and existing
    argument/receipt files are never overwritten.
    """
    request = _request(job_dir, expected_request_byte_sha256)
    check_dispatch(request, arguments)
    argument_raw = io._canonical(arguments)
    body = {
        "protocol": PROTOCOL,
        "request_byte_sha256": expected_request_byte_sha256,
        "request_sha256": request["request_sha256"],
        "argument_byte_sha256": io._digest(argument_raw),
        "response_schema_sha256": io._digest(io._canonical(request["response_schema"])),
        "task_name": arguments["task_name"],
        "provider_dispatch": False,
    }
    record = {**body, "record_sha256": io._digest(io._canonical(body))}
    # Check both first, so a second freeze cannot leave a new partial artifact.
    for name in ("spawn-arguments.json", "dispatch-preflight.json", "dispatch.json"):
        if (job_dir / name).exists() or (job_dir / name).is_symlink():
            raise FileExistsError("dispatch already frozen or reserved: " + name)
    with (job_dir / "spawn-arguments.json").open("xb") as stream:
        stream.write(argument_raw)
    records._write(job_dir / "dispatch-preflight.json", record)
    return record


def reserve_dispatch(job_dir: Path, expected_preflight_sha256: str) -> dict[str, Any]:
    """Revalidate frozen bytes/schema/name immediately before the sole send attempt.

    Returns the exact frozen tool arguments. Caller performs the actual tool call
    once and records its result. An interruption after reservation cannot silently
    reuse this slot; this function never retries a tool call or captures a reply.
    """
    if job_dir.is_symlink() or not job_dir.is_dir():
        raise ValueError("regular job directory required")
    frozen = records._read(job_dir / "dispatch-preflight.json")
    body = {k: v for k, v in frozen.items() if k != "record_sha256"}
    if (
        body.get("protocol") != PROTOCOL
        or frozen.get("record_sha256") != expected_preflight_sha256
        or expected_preflight_sha256 != io._digest(io._canonical(body))
    ):
        raise ValueError("dispatch preflight changed")
    request = _request(job_dir, frozen["request_byte_sha256"])
    path = job_dir / "spawn-arguments.json"
    arguments = records._read(path)
    if io._digest(path.read_bytes()) != frozen["argument_byte_sha256"]:
        raise ValueError("frozen dispatch arguments changed")
    check_dispatch(request, arguments)
    if (
        frozen["task_name"] != arguments["task_name"]
        or frozen["request_sha256"] != request["request_sha256"]
        or frozen["response_schema_sha256"] != io._digest(io._canonical(request["response_schema"]))
        or frozen["provider_dispatch"] is not False
    ):
        raise ValueError("dispatch preflight bindings changed")
    records._write(
        job_dir / "dispatch.json",
        {
            "protocol": PROTOCOL,
            "preflight_sha256": expected_preflight_sha256,
            "state": "reserved_not_sent",
            "maximum_tool_attempts": 1,
            "provider_dispatch": False,
        },
    )
    return copy.deepcopy(arguments)
