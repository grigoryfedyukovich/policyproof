"""Capture one native isolated turn per frozen formalization job."""

from __future__ import annotations

import ast
import fcntl
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from bench.formal_model_ensemble import SETTINGS, checked_slot, load, observed_author
from bench.formula_final_capture import TERMINALS, capture
from bench.initial_comparison import Run, _pin, _put, _read, _write
from bench.roadmap_sol_transport import _QUOTA_MARKERS

TOKEN_RESERVATION = 250_000
SESSION_DIR = Path.home() / ".codex" / "sessions"
JS_STRING = r'("(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|\x60(?:\\.|[^\x60\\])*\x60)'
COMMAND = re.compile(r'(?:\bcmd|["\x27]cmd["\x27])\s*:\s*' + JS_STRING, re.DOTALL)
WORKDIR = re.compile(r'(?:\bworkdir|["\x27]workdir["\x27])\s*:')


def native_binary():
    executable = shutil.which("codex")
    if executable is None:
        raise FileNotFoundError("The qualified native Codex CLI is unavailable")
    return Path(executable).resolve(strict=True)


def argv_for(executable, cwd, model):
    return [
        str(executable),
        "exec",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--json",
        "-C",
        str(cwd),
        "-s",
        "workspace-write",
        "-m",
        model,
        "-c",
        'approval_policy="never"',
        "-c",
        f'model_reasoning_effort="{SETTINGS["reasoning_effort"]}"',
        "-",
    ]


def events(raw):
    return [event for line in raw.splitlines() if (event := Run._parse(line)) is not None]


def native_journal(session):
    if len(session) != 36 or any(char not in "0123456789abcdef-" for char in session):
        raise ValueError("Unexpected native session identifier")
    for day in sorted(SESSION_DIR.glob("*/*/*"), reverse=True)[:4]:
        for path in day.glob(f"rollout-*-{session}.jsonl"):
            return path.read_bytes()
    raise FileNotFoundError("Native session journal is unavailable")


def same_workspace(path, cwd):
    if path is None:
        return True
    if cwd is None or not isinstance(path, str):
        return False
    return (Path(cwd) / path).resolve() == Path(cwd).resolve()


def command_from_call(call, cwd=None):
    name = call.get("name", "").split(".")[-1]
    if name == "exec_command":
        args = Run._parse(call.get("arguments", "").encode())
        return args.get("cmd") if args and same_workspace(args.get("workdir"), cwd) else None
    if name != "exec":
        return None
    source = call.get("input", "")
    if re.findall(r"\btools\.([a-z_]+)\s*\(", source) != ["exec_command"]:
        return None
    match = COMMAND.search(source)
    if not match:
        return None
    outside_command = source[: match.start()] + source[match.end() :]
    if workdir := WORKDIR.search(outside_command):
        value = re.match(r"\s*" + JS_STRING, outside_command[workdir.end() :])
        if not value:
            return None
        try:
            declared = (
                value[1][1:-1] if value[1].startswith(chr(96)) else ast.literal_eval(value[1])
            )
        except (SyntaxError, ValueError):
            return None
        if not same_workspace(declared, cwd):
            return None
    literal = match[1]
    if literal.startswith(chr(96)):
        command = literal[1:-1]
        return None if "$" + "{" in command else command.replace("\\\x60", "\x60")
    try:
        return ast.literal_eval(literal)
    except (ValueError, SyntaxError):
        return None


def tool_boundary(rows, launcher, cwd=None):
    prompts = [
        "".join(part.get("text", "") for part in r["payload"].get("content", ()))
        for r in rows
        if r["type"] == "response_item"
        and r["payload"].get("type") == "message"
        and r["payload"].get("role") == "user"
    ]
    if not prompts or prompts[-1].rstrip("\n") != launcher.rstrip("\n"):
        return False
    calls = [
        r["payload"]
        for r in rows
        if r["type"] == "response_item"
        and r["payload"].get("type") in {"function_call", "custom_tool_call"}
    ]
    if len(calls) > 2:
        return False
    commands = [command_from_call(call, cwd) for call in calls]
    if any(not isinstance(command, str) for command in commands):
        return False
    if commands and commands[0] not in (
        "/bin/cat instruction.txt author-input.json",
        "cat instruction.txt author-input.json",
    ):
        return False
    return len(commands) < 2 or (
        commands[1].startswith("env PYTHONPATH=")
        and "stage_submission(Path(" in commands[1]
        and "POLICYPROOF_PY" in commands[1]
    )


def finalize(slot, job, approved, process):
    stdout = (slot / "events.jsonl").read_bytes()
    stderr = (slot / "stderr.log").read_bytes()
    received = events(stdout)
    sessions = [
        event.get("thread_id") for event in received if event.get("type") == "thread.started"
    ]
    session = sessions[0] if len(sessions) == 1 and isinstance(sessions[0], str) else None
    usage = next(
        (
            event["usage"]
            for event in reversed(received)
            if event.get("type") == "turn.completed" and isinstance(event.get("usage"), dict)
        ),
        {},
    )
    usage = {key: value for key, value in usage.items() if type(value) is int and value >= 0}
    failure = process["failure"]
    if not failure and process["exit_code"] != 0:
        failure = (
            "quota"
            if any(marker in (stdout + stderr).lower() for marker in _QUOTA_MARKERS)
            else "native_exit"
        )
    receipt = {"outcome": "failure"}
    pins = {
        name: _pin(slot / name)
        for name in ("claim.json", "events.jsonl", "stderr.log", "process.json")
    }
    if (slot / "first-submission.bin").exists():
        pins["first-submission.bin"] = _pin(slot / "first-submission.bin")
    if session:
        try:
            snapshot = slot / "native.jsonl"
            journal = snapshot.read_bytes() if snapshot.exists() else native_journal(session)
            _put(snapshot, journal)
            pins["native.jsonl"] = _pin(snapshot)
            rows, malformed = Run._journal_rows(journal)
            if malformed:
                raise ValueError("Malformed native journal")
            observed_author(rows, session, job["model"], SETTINGS["reasoning_effort"])
            if not tool_boundary(
                rows, (slot / "launcher.txt").read_text(), _read(slot / "claim.json")["cwd"]
            ):
                failure = failure or "author_boundary_violation"
            if any(
                row["type"] == "event_msg" and row["payload"].get("type") in TERMINALS
                for row in rows
            ):
                receipt = capture(slot, journal)
                for name in (
                    "first-final.bin",
                    "draft-receipt.json",
                    "response.json",
                    "rejected-candidate.json",
                ):
                    if (slot / name).exists():
                        pins[name] = _pin(slot / name)
                failure = failure or receipt["failure"]
            else:
                failure = failure or "native_turn_not_terminal"
        except FileNotFoundError:
            failure = failure or "missing_native_journal"
        except ValueError:
            failure = failure or "native_metadata_mismatch"
    else:
        failure = failure or "missing_native_session"
    result = {
        "registration_sha256": approved,
        "session": session,
        "usage": usage,
        "elapsed_ms": process["elapsed_ms"],
        "failure": failure,
        "outcome": receipt["outcome"],
        "pins": pins,
    }
    _write(slot / "terminal.json", result)
    return result


def execute(out, key, job, approved, executable):
    slot = checked_slot(out, key, job)
    terminal = slot / "terminal.json"
    if terminal.exists():
        return _read(terminal)
    claim = slot / "claim.json"
    process_path = slot / "process.json"
    if claim.exists():
        if not process_path.exists():
            saved = _read(claim)
            staged = Path(saved["cwd"]) / "first-submission.bin"
            if staged.is_file():
                _put(slot / "first-submission.bin", staged.read_bytes())
            for name in ("events.jsonl", "stderr.log"):
                if not (slot / name).exists():
                    _put(slot / name, b"")
            _write(process_path, {"exit_code": None, "failure": "interrupted", "elapsed_ms": 0})
    else:
        with tempfile.TemporaryDirectory(
            prefix="policyproof-author-", dir="/private/tmp"
        ) as directory:
            scratch = Path(directory)
            for name in job["files"]:
                _put(scratch / name, (slot / name).read_bytes())
            argv = argv_for(executable, scratch, job["model"])
            _write(
                claim,
                {
                    "registration_sha256": approved,
                    "argv": argv,
                    "cwd": str(scratch),
                    "model": job["model"],
                },
            )
            start = time.monotonic_ns()
            error = None
            status = None
            try:
                child = subprocess.run(
                    argv,
                    input=(slot / "launcher.txt").read_bytes(),
                    cwd=scratch,
                    timeout=SETTINGS["timeout_seconds"],
                    capture_output=True,
                )
                stdout, stderr, status = child.stdout, child.stderr, child.returncode
            except subprocess.TimeoutExpired as failure:
                stdout, stderr, error = failure.stdout or b"", failure.stderr or b"", "timeout"
            except OSError as failure:
                stdout, stderr, error = b"", str(failure).encode(), "launcher_failed"
            _put(slot / "events.jsonl", stdout)
            _put(slot / "stderr.log", stderr)
            staged = scratch / "first-submission.bin"
            if staged.is_file():
                _put(slot / staged.name, staged.read_bytes())
            _write(
                process_path,
                {
                    "exit_code": status,
                    "failure": error,
                    "elapsed_ms": (time.monotonic_ns() - start) // 1_000_000,
                },
            )
    return finalize(slot, job, approved, _read(process_path))


def launch(out, approved, workers):
    if not 1 <= workers <= 3:
        raise ValueError("Run with one to three independent native workers")
    reg = load(out, approved)
    binary = native_binary()
    if str(binary) != reg["native_executable"] or _pin(binary) != reg["native_executable_sha256"]:
        raise ValueError("Qualified native runtime changed")
    with (out / "dispatch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        done = {
            key: _read(path)
            for key in reg["order"]
            if (path := out / "jobs" / key / "terminal.json").exists()
        }
        pending = iter(key for key in reg["order"] if key not in done)
        tokens = sum(token_count(row) for row in done.values())
        stop = None
        startup_failures = Counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while True:
                while len(active) < workers and not stop:
                    key = next(pending, None)
                    if key is None:
                        break
                    if tokens + (len(active) + 1) * TOKEN_RESERVATION > reg["budget_tokens"]:
                        stop = "registered_budget"
                        break
                    future = pool.submit(execute, out, key, reg["jobs"][key], approved, binary)
                    active[future] = key
                if not active:
                    break
                finished, _ = wait(active, return_when=FIRST_COMPLETED)
                for result in finished:
                    key = active.pop(result)
                    row = result.result()
                    done[key] = row
                    tokens += token_count(row)
                    if row["failure"] in {"launcher_failed", "quota"}:
                        stop = row["failure"]
                    if row["failure"] in {
                        "native_exit",
                        "missing_native_journal",
                        "native_metadata_mismatch",
                        "author_boundary_violation",
                    }:
                        startup_failures[row["failure"]] += 1
                        if startup_failures[row["failure"]] >= 3:
                            stop = row["failure"]
                    print(
                        f"{len(done)}/318 {reg['jobs'][key]['arm']} {row['failure'] or row['outcome']} tokens={tokens}",
                        flush=True,
                    )
        if stop:
            raise RuntimeError(
                f"Native dispatch paused after {len(done)} terminal positions: {stop}"
            )


def token_count(row):
    return row["usage"].get("input_tokens", 0) + row["usage"].get("output_tokens", 0)
