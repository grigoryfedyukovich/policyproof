"""Capture a pair of Luna source reviews with one registered startup-timeout retry."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from . import r89_structured_source_review as gate
from .r88c_run import keep
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r89-source-review-capture-v2"
MODEL, EFFORT, TIMEOUT_SECONDS, OUTPUT_TOKENS = "gpt-6-luna", "medium", 240, 4096
ATTEMPTS = ("attempt-01", "attempt-02")
SETTINGS = {
    "model": MODEL,
    "effort": EFFORT,
    "timeout_seconds": TIMEOUT_SECONDS,
    "output_tokens": OUTPUT_TOKENS,
    "attempts_per_slot": 2,
    "retry_on": "startup_timeout_without_response",
}
OPTIONS = (
    "exec",
    "--ignore-user-config",
    "--skip-git-repo-check",
    "--json",
    "-s",
    "read-only",
    "-m",
    MODEL,
    "--effort",
    EFFORT,
    "--disable",
    "shell_tool",
    "--disable",
    "apps",
    "--disable",
    "multi_agent",
    "--disable",
    "multi_agent_v2",
    "--no-read-memories",
    "-c",
    'approval_policy="never"',
    "--web-search",
    "disabled",
)
HEADER = (
    "Complete one response to the frozen source-review packet below. Follow its instructions "
    "and response schema. Use only the supplied text. Do not use tools, files, memory, or "
    "external information. Return one raw JSON object with no commentary or code fences. "
    f"The registered output allowance is {OUTPUT_TOKENS} tokens.\n\n"
).encode()
ARTIFACTS = ("claim.json", "events.jsonl", "stderr.log", "first-message.bin", "journal.jsonl")
STARTUP_EVENTS = ("thread.started", "turn.started")


def launcher():
    from bench.formal_model_transport import native_binary

    return native_binary()


def prepare(root, source):
    """Publish both complete registrations before issuing any session."""
    if root.exists():
        raise FileExistsError(root)
    binary = launcher()
    with TemporaryDirectory(prefix=".source-review-", dir=root.parent) as temporary:
        staged = Path(temporary) / "run"
        staged.mkdir(mode=0o700)
        slots = {}
        for identity in gate.REVIEWERS:
            slot = staged / identity
            slot.mkdir()
            packet = stable(gate.source_packet(source, identity))
            (slot / "packet.json").write_bytes(packet)
            (slot / "prompt.txt").write_bytes(HEADER + packet)
            slots[identity] = {
                "packet_sha256": digest(packet),
                "prompt_sha256": digest(HEADER + packet),
                "attempts": list(ATTEMPTS),
            }
        write(
            staged / "registration.json",
            {
                "protocol": PROTOCOL,
                "settings": SETTINGS,
                "options": OPTIONS,
                "source_sha256": digest(source.encode()),
                "binary_path": str(binary),
                "binary_sha256": file_hash(binary),
                "runner_sha256": file_hash(Path(__file__)),
                "slots": slots,
            },
        )
        staged.rename(root)


def registered(root):
    manifest = read(root / "registration.json")
    if (
        manifest["protocol"] != PROTOCOL
        or manifest["settings"] != SETTINGS
        or manifest["options"] != list(OPTIONS)
        or manifest["runner_sha256"] != file_hash(Path(__file__))
        or manifest["slots"].keys() != set(gate.REVIEWERS)
    ):
        raise ValueError("Registered review settings or slot inventory changed")
    for identity, binding in manifest["slots"].items():
        slot = root / identity
        packet = read(slot / "packet.json")
        if (
            digest(packet["source"].encode()) != manifest["source_sha256"]
            or gate.source_packet(packet["source"], identity) != packet
            or binding["attempts"] != list(ATTEMPTS)
            or file_hash(slot / "packet.json") != binding["packet_sha256"]
            or file_hash(slot / "prompt.txt") != binding["prompt_sha256"]
            or (slot / "prompt.txt").read_bytes() != HEADER + stable(packet)
        ):
            raise ValueError(f"Registered source packet or prompt changed for {identity}")
    return manifest


def events(raw):
    values = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if any(not isinstance(value, dict) for value in values):
        raise ValueError("Native event lines must be JSON objects")
    return values


def attest(folder, session, prompt):
    from bench.formal_model_ensemble import observed_author
    from bench.formal_model_transport import native_journal

    raw = native_journal(session)
    (folder / "journal.jsonl").write_bytes(raw)
    rows = events(raw)
    observed_author(rows, session, MODEL, EFFORT)
    items = [row["payload"] for row in rows if row.get("type") == "response_item"]
    user = [
        "".join(part.get("text", "") for part in item.get("content", ()))
        for item in items
        if item.get("role") == "user"
    ]
    if (
        not user
        or user[-1].encode() != prompt
        or any(
            item.get("type") in {"function_call", "custom_tool_call", "web_search_call"}
            for item in items
        )
    ):
        raise ValueError("Native source review did not attest to the prompt or tool isolation")


def startup_only(rows):
    kinds = tuple(row.get("type") for row in rows)
    return kinds == STARTUP_EVENTS[: len(kinds)]


def observe(folder, process_status, prompt):
    """Preserve the first emitted reply and distinguish a startup stall from later failures."""
    try:
        rows = events((folder / "events.jsonl").read_bytes())
    except ValueError:
        return {
            "status": process_status if process_status != "completed" else "malformed_events",
            "retry_eligible": False,
            "sessions": [],
            "usage": {},
        }
    sessions = [
        row["thread_id"]
        for row in rows
        if row.get("type") == "thread.started" and isinstance(row.get("thread_id"), str)
    ]
    turns = [row for row in rows if row.get("type") == "turn.completed"]
    usage = turns[0].get("usage", {}) if len(turns) == 1 else {}
    if not isinstance(usage, dict):
        usage = {}
    usage = {field: value for field, value in usage.items() if type(value) is int and value >= 0}
    completed = [
        row["item"]
        for row in rows
        if row.get("type") == "item.completed" and isinstance(row.get("item"), dict)
    ]
    messages = [
        item["text"]
        for item in completed
        if item.get("type") == "agent_message" and isinstance(item.get("text"), str)
    ]
    if messages:
        first = folder / "first-message.bin"
        raw = messages[0].encode()
        if first.exists():
            if first.read_bytes() != raw:
                raise ValueError("Saved first review response differs from its events")
        else:
            with first.open("xb") as stream:
                stream.write(raw)
    result = {
        "status": process_status,
        "sessions": sessions,
        "usage": usage,
        "retry_eligible": process_status == "timeout" and startup_only(rows),
    }
    if process_status != "completed":
        return result
    if (
        len(sessions) != 1
        or len(turns) != 1
        or len(messages) != 1
        or not 0 <= usage.get("output_tokens", -1) <= OUTPUT_TOKENS
    ):
        return result | {"status": "incomplete_turn"}
    try:
        attest(folder, sessions[0], prompt)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return result | {"status": "unattested", "error": str(error)}
    return result | {
        "status": "captured",
        "response_sha256": digest(messages[0].encode()),
        "observed": {"model": MODEL, "effort": EFFORT},
    }


def artifacts(folder):
    return {name: file_hash(folder / name) for name in ARTIFACTS if (folder / name).is_file()}


def terminal(folder, binding):
    receipt = read(folder / "terminal.json")
    if receipt["prompt_sha256"] != binding["prompt_sha256"] or receipt["artifacts"] != artifacts(
        folder
    ):
        raise ValueError(f"Review attempt artifacts changed: {folder}")
    if receipt["retry_eligible"] and (
        receipt["status"] != "timeout"
        or "first-message.bin" in receipt["artifacts"]
        or not startup_only(events((folder / "events.jsonl").read_bytes()))
    ):
        raise ValueError(f"Attempt lacks evidence of a startup timeout: {folder}")
    if receipt["status"] == "captured" and (
        receipt["response_sha256"] != receipt["artifacts"].get("first-message.bin")
        or receipt["observed"] != {"model": MODEL, "effort": EFFORT}
        or len(receipt["sessions"]) != 1
        or not 0 <= receipt["usage"].get("output_tokens", -1) <= OUTPUT_TOKENS
    ):
        raise ValueError(f"Captured reply binding changed: {folder}")
    return receipt


def execute(slot, attempt, binary, binding):
    folder = slot / attempt
    folder.mkdir(exist_ok=True)
    terminal_path = folder / "terminal.json"
    if terminal_path.exists():
        return terminal(folder, binding)
    claim = folder / "claim.json"
    prompt = (slot / "prompt.txt").read_bytes()
    if digest(prompt) != binding["prompt_sha256"]:
        raise ValueError("Registered review prompt changed at dispatch")
    if claim.exists():
        if (folder / "events.jsonl").is_file():
            result = observe(folder, "interrupted", prompt)
        else:
            result = {
                "status": "interrupted",
                "retry_eligible": False,
                "sessions": [],
                "usage": {},
            }
        result["elapsed_ms"] = None
    else:
        with TemporaryDirectory(prefix="policyproof-source-review-") as scratch:
            command = [str(binary), *OPTIONS, "-C", scratch, "-"]
            write(claim, {"command": command, "prompt_sha256": digest(prompt), "attempt": attempt})
            environment = os.environ.copy()
            environment.pop("CODEX_THREAD_ID", None)
            started = monotonic()
            with (
                (folder / "events.jsonl").open("xb") as out,
                (folder / "stderr.log").open("xb") as err,
            ):
                try:
                    child = subprocess.run(
                        command,
                        input=prompt,
                        stdout=out,
                        stderr=err,
                        cwd=scratch,
                        env=environment,
                        timeout=TIMEOUT_SECONDS,
                        check=False,
                    )
                    process_status = "completed" if child.returncode == 0 else "native_exit"
                except subprocess.TimeoutExpired:
                    process_status = "timeout"
                except OSError as error:
                    process_status = "launch_error"
                    err.write(str(error).encode())
            result = observe(folder, process_status, prompt)
            result["elapsed_ms"] = round((monotonic() - started) * 1000)
    receipt = result | {"prompt_sha256": binding["prompt_sha256"], "artifacts": artifacts(folder)}
    keep(terminal_path, receipt, save=True)
    return receipt


def run_slot(slot, binary, binding):
    first = execute(slot, ATTEMPTS[0], binary, binding)
    if first["retry_eligible"]:
        execute(slot, ATTEMPTS[1], binary, binding)


def receipt(root, manifest):
    slots = {}
    sessions = set()
    for identity, binding in manifest["slots"].items():
        slot = root / identity
        first = terminal(slot / ATTEMPTS[0], binding)
        attempts = {ATTEMPTS[0]: first}
        second = slot / ATTEMPTS[1]
        if first["retry_eligible"]:
            attempts[ATTEMPTS[1]] = terminal(second, binding)
        elif second.exists():
            raise ValueError(f"Unregistered retry for {identity}")
        outcome = next(reversed(attempts))
        for attempt in attempts.values():
            for session in attempt["sessions"]:
                if session in sessions:
                    raise ValueError("A native review session was reused")
                sessions.add(session)
        slots[identity] = {
            "attempts": attempts,
            "status": attempts[outcome]["status"],
            "selected_attempt": outcome if attempts[outcome]["status"] == "captured" else None,
        }
    return {
        "protocol": PROTOCOL,
        "registration_sha256": file_hash(root / "registration.json"),
        "distinct_native_sessions": len(sessions),
        "slots": slots,
    }


def launch(root):
    manifest = registered(root)
    with (root / "dispatch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seal = root / "sealed.json"
        if not seal.exists():
            binary = launcher()
            if (
                str(binary) != manifest["binary_path"]
                or file_hash(binary) != manifest["binary_sha256"]
            ):
                raise ValueError("Native launcher differs from registration")
            with ThreadPoolExecutor(max_workers=len(gate.REVIEWERS)) as pool:
                jobs = [
                    pool.submit(run_slot, root / identity, binary, binding)
                    for identity, binding in manifest["slots"].items()
                ]
                for job in jobs:
                    job.result()
        result = receipt(root, manifest)
        keep(seal, result, save=True)
        return result


def sealed_replies(root, source):
    manifest = registered(root)
    if digest(source.encode()) != manifest["source_sha256"]:
        raise ValueError("Sealed capture belongs to a different policy source")
    seal = receipt(root, manifest)
    keep(root / "sealed.json", seal, save=False)
    return {
        identity: (root / identity / selected / "first-message.bin").read_bytes()
        for identity, row in seal["slots"].items()
        if (selected := row["selected_attempt"]) is not None
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    register = actions.add_parser("prepare")
    register.add_argument("source", type=Path)
    register.add_argument("output", type=Path)
    dispatch = actions.add_parser("launch")
    dispatch.add_argument("run", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.output, args.source.read_text(encoding="utf-8"))
    else:
        result = launch(args.run)
        print({identity: row["status"] for identity, row in result["slots"].items()})


if __name__ == "__main__":
    main()
