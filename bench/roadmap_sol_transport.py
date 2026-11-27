"""Capture first-attempt native Sol replies for the roadmap comparisons."""

import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

NATIVE_MODEL = "gpt-6.2-sol"
_NATIVE_BINARY = (
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
)
_JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}")
_USAGE = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)
_QUOTA_MARKERS = (
    b"usage limit",
    b"quota exceeded",
    b"rate limit exceeded",
    b"insufficient_quota",
    b"rate_limit_exceeded",
    b"too many requests",
)
_CLAIM_ARTIFACTS = ("attempt.json", "binding.json", "stdin.txt")
_CAPTURE_ARTIFACTS = ("completion.json", "events.jsonl", "stderr.log")


def native_argv(cwd: Path) -> list[str]:
    """Use the read-only ephemeral settings from the registered E1 run."""
    binary = _NATIVE_BINARY if Path(_NATIVE_BINARY).is_file() else shutil.which("codex")
    if binary is None:
        raise FileNotFoundError("native Codex CLI was not found")
    return [
        binary,
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--json",
        "-C",
        str(cwd.resolve()),
        "-s",
        "read-only",
        "-m",
        NATIVE_MODEL,
        "-c",
        'approval_policy="never"',
        "-",
    ]


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes | str) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON key")
        return value

    def bad_constant(constant: str) -> Any:
        raise ValueError(f"invalid JSON constant {constant}")

    def finite_float(number: str) -> float:
        value = float(number)
        if not math.isfinite(value):
            raise ValueError("non-finite JSON number")
        return value

    value = json.loads(
        raw, object_pairs_hook=unique, parse_constant=bad_constant, parse_float=finite_float
    )
    if not isinstance(value, dict):
        raise ValueError("expected one JSON object")
    return value


def _encode(row: dict[str, Any]) -> bytes:
    return json.dumps(row, sort_keys=True, allow_nan=False).encode() + b"\n"


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected regular artifact: {path}")
    return path.read_bytes()


def _freeze(path: Path, raw: bytes) -> None:
    """Publish complete bytes once, allowing a replay of identical artifacts."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            try:
                os.link(staged, path)
            except FileExistsError:
                if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
                    raise ValueError(f"frozen artifact changed: {path}") from None
        finally:
            staged.unlink(missing_ok=True)


def _inspect(stdout: bytes, stderr: bytes, process: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "invalid"}
    try:
        events = [_json(line) for line in stdout.splitlines()]
    except (RecursionError, ValueError):
        events = []
    types = [event.get("type") for event in events]
    completed = [event for event in events if event.get("type") == "turn.completed"]
    if len(completed) == 1 and isinstance(completed[0].get("usage"), dict):
        usage = completed[0]["usage"]
        result.update(
            {key: usage[key] for key in _USAGE if type(usage.get(key)) is int and usage[key] >= 0}
        )

    if process["launcher_error"] is not None:
        return result | {"status": "launcher_failed", "reason": process["launcher_error"]}
    failed_turns = [
        _encode(event) for event in events if event.get("type") in ("error", "turn.failed")
    ]
    if process["exit_code"] != 0 or failed_turns:
        failure = stderr[-12_000:].lower() + b"".join(failed_turns).lower()
        if not events:
            failure += stdout[-12_000:].lower()
        if any(marker in failure for marker in _QUOTA_MARKERS):
            return result | {"status": "quota"}
    if process["timed_out"]:
        return result | {"status": "timeout"}
    if process["exit_code"] != 0:
        return result | {"status": "failure", "reason": "nonzero native exit"}

    if types[:2] != ["thread.started", "turn.started"] or types[-1:] != ["turn.completed"]:
        return result | {"reason": "invalid native event sequence"}
    if not isinstance(events[0].get("thread_id"), str) or not events[0]["thread_id"]:
        return result | {"reason": "missing native thread identity"}
    messages = []
    for event in events[2:-1]:
        item = event.get("item")
        if event.get("type") not in (
            "item.started",
            "item.updated",
            "item.completed",
        ) or not isinstance(item, dict):
            return result | {"reason": "unrecognized native event"}
        if item.get("type") not in ("agent_message", "reasoning"):
            return result | {"reason": "native tool activity"}
        if item.get("type") == "agent_message" and event["type"] == "item.completed":
            messages.append(item.get("text"))
    if len(messages) != 1 or not isinstance(messages[0], str) or not messages[0]:
        return result | {"reason": "expected one completed agent message"}
    try:
        reply = _json(messages[0])
        _encode(reply)
    except (RecursionError, ValueError):
        return result | {"reason": "agent message is not a strict JSON object"}
    return result | {"status": "completed", "reply": reply}


def _collect(slot: Path, binding: bytes, prompt: bytes, *, dispatch: bool) -> dict[str, Any]:
    lock = os.open(slot / "slot.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock, "r+b") as ownership:
        fcntl.flock(ownership, fcntl.LOCK_EX)
        attempt_path = slot / "attempt.json"
        terminal_path = slot / "terminal.json"
        completion_path = slot / "completion.json"
        if attempt_path.exists():
            claim = _json(_read(attempt_path))
            if claim["binding_sha256"] != _digest(binding):
                raise ValueError(f"attempt binding changed: {slot}")
            if not completion_path.exists():
                terminal = {
                    "status": "interrupted",
                    "sha256": {name: _digest(_read(slot / name)) for name in _CLAIM_ARTIFACTS},
                }
                _freeze(terminal_path, _encode(terminal))
                return terminal
        elif not terminal_path.exists() and not completion_path.exists():
            if not dispatch:
                return {"status": "untouched"}
            configuration = _json(binding)
            _freeze(
                attempt_path,
                _encode({"binding_sha256": _digest(binding), "started_at": time.time()}),
            )
            started = time.monotonic()
            process: dict[str, Any] = {
                "exit_code": None,
                "timed_out": False,
                "launcher_error": None,
            }
            try:
                child = subprocess.run(
                    configuration["argv"],
                    cwd=configuration["cwd"],
                    input=prompt,
                    capture_output=True,
                    timeout=configuration["timeout"],
                )
                stdout, stderr = child.stdout, child.stderr
                process["exit_code"] = child.returncode
            except subprocess.TimeoutExpired as error:
                stdout, stderr = error.stdout or b"", error.stderr or b""
                process["timed_out"] = True
            except OSError as error:
                stdout, stderr = b"", b""
                process["launcher_error"] = str(error)
            process["latency_ms"] = round((time.monotonic() - started) * 1000)
            _freeze(slot / "events.jsonl", stdout)
            _freeze(slot / "stderr.log", stderr)
            process["event_sha256"] = _digest(stdout)
            process["stderr_sha256"] = _digest(stderr)
            _freeze(completion_path, _encode(process))
        else:
            raise ValueError(f"completed capture is missing its attempt claim: {slot}")

        process = _json(_read(completion_path))
        stdout = _read(slot / "events.jsonl")
        stderr = _read(slot / "stderr.log")
        if (
            _digest(stdout) != process["event_sha256"]
            or _digest(stderr) != process["stderr_sha256"]
        ):
            raise ValueError(f"completion evidence changed: {slot}")
        terminal = _inspect(stdout, stderr, process)
        terminal.update(
            latency_ms=process["latency_ms"],
            exit_code=process["exit_code"],
            sha256={
                name: _digest(_read(slot / name))
                for name in (*_CLAIM_ARTIFACTS, *_CAPTURE_ARTIFACTS)
            },
        )
        _freeze(terminal_path, _encode(terminal))
        return terminal


def run_jobs(
    root: Path,
    jobs: Mapping[str, bytes],
    argv: Sequence[str],
    cwd: Path,
    timeout: int = 180,
    workers: int = 6,
) -> dict[str, dict[str, Any]]:
    """Seal all jobs, then resume their single attempts with bounded concurrency."""
    root, cwd = Path(root), Path(cwd)
    if cwd.is_symlink() or not cwd.is_dir() or any(cwd.iterdir()):
        raise ValueError("native cwd must be an empty regular directory")
    if (
        not argv
        or type(timeout) is not int
        or timeout < 1
        or type(workers) is not int
        or workers < 1
    ):
        raise ValueError("invalid native launch settings")
    if any(
        not _JOB_ID.fullmatch(job) or type(prompt) is not bytes or not prompt
        for job, prompt in jobs.items()
    ):
        raise ValueError("expected opaque job IDs and nonempty prompt bytes")

    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError("native output directory cannot be a symlink")
    bindings = {}
    for job, prompt in jobs.items():
        slot = root / job
        slot.mkdir(exist_ok=True)
        if slot.is_symlink():
            raise ValueError("native attempt directory cannot be a symlink")
        binding = _encode(
            {
                "argv": list(argv),
                "cwd": str(cwd.resolve()),
                "job": job,
                "stdin_sha256": _digest(prompt),
                "timeout": timeout,
            }
        )
        _freeze(slot / "binding.json", binding)
        _freeze(slot / "stdin.txt", prompt)
        bindings[job] = binding

    def collect(job: str, *, dispatch: bool) -> dict[str, Any]:
        return _collect(root / job, bindings[job], jobs[job], dispatch=dispatch)

    outcomes = {job: collect(job, dispatch=False) for job in jobs}
    blocked = {"quota", "launcher_failed"}
    if any(row["status"] in blocked for row in outcomes.values()):
        return outcomes
    pending = iter(job for job, row in outcomes.items() if row["status"] == "untouched")
    first = next(pending, None)
    if first is None:
        return outcomes
    outcomes[first] = collect(first, dispatch=True)
    if outcomes[first]["status"] in blocked:
        return outcomes

    stopped = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        active: dict[Future[dict[str, Any]], str] = {}
        while True:
            while len(active) < workers and not stopped:
                next_job = next(pending, None)
                if next_job is None:
                    break
                active[pool.submit(collect, next_job, dispatch=True)] = next_job
            if not active:
                return outcomes
            finished, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in finished:
                job = active.pop(future)
                outcomes[job] = future.result()
                stopped |= outcomes[job]["status"] in blocked
