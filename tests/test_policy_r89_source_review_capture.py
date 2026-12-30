import fcntl
import json
import subprocess
import sys
from collections import Counter
from uuid import NAMESPACE_URL, uuid5

import pytest

from bench import formal_model_transport
from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_source_review_capture as capture
from bench.policy_disagreement import r89_structured_source_review as gate
from bench.policy_disagreement import r89_structured_source_review_v2 as recovered
from bench.policy_disagreement.study import digest, read, stable, write

SOURCE = "Only owners may read a restricted record."
LEFT, RIGHT = gate.REVIEWERS


def opinion(slot):
    packet = gate.source_packet(SOURCE, slot)
    sentence = next(iter(packet["source_sentences"]))
    return stable(
        {
            "status": "reviewed",
            "packet_sha256": packet["packet_sha256"],
            "note": "Owner route.",
            "readings": [
                {
                    "name": "owner route",
                    "barriers": [],
                    "context": {},
                    "unresolved": {},
                    "grants": [
                        {
                            "key": "owners",
                            "when": {
                                "action": "read",
                                "terms": {"owner": True, "restricted": True},
                                "sentence_ids": [sentence],
                            },
                        }
                    ],
                }
            ],
        }
    )


def fake_batch(tmp_path, monkeypatch, plan):
    binary = tmp_path / "codex"
    binary.write_bytes(b"test launcher")
    monkeypatch.setattr(capture, "launcher", lambda: binary)
    monkeypatch.setenv("CODEX_THREAD_ID", "parent-session")
    journals = {}
    seen = Counter()
    prompts = {}

    def run(command, *, input, stdout, stderr, cwd, env, timeout, check):
        assert command[: len(capture.OPTIONS) + 1] == [str(binary), *capture.OPTIONS]
        assert command[-3:] == ["-C", cwd, "-"]
        assert "CODEX_THREAD_ID" not in env
        assert "candidate" not in json.loads(input[len(capture.HEADER) :])
        assert timeout == 240 and check is False
        slot = json.loads(input[len(capture.HEADER) :])["reviewer"]
        trial = seen[slot]
        seen[slot] += 1
        assert input == prompts.setdefault(slot, input)
        kind = plan[slot][trial]
        session = str(uuid5(NAMESPACE_URL, f"{slot}/{trial}"))
        rows = [{"type": "thread.started", "thread_id": session}, {"type": "turn.started"}]
        if kind in {"complete", "late_timeout", "invalid", "unattested"}:
            reply = b"{not valid JSON" if kind == "invalid" else opinion(slot).rstrip()
            rows.extend(
                [
                    {
                        "type": "item.completed",
                        "item": {"type": "agent_message", "text": reply.decode()},
                    },
                    {"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 4}},
                ]
            )
            journal = [
                {"type": "session_meta", "payload": {"id": session}},
                {
                    "type": "turn_context",
                    "payload": {"model": capture.MODEL, "effort": capture.EFFORT},
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"text": input.decode()}],
                    },
                },
            ]
            if kind == "unattested":
                journal.append({"type": "response_item", "payload": {"type": "function_call"}})
            journals[session] = b"".join(json.dumps(row).encode() + b"\n" for row in journal)
        for row in rows:
            stdout.write(json.dumps(row).encode() + b"\n")
        if kind in {"timeout", "late_timeout"}:
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 1 if kind == "exit" else 0)

    monkeypatch.setattr(capture.subprocess, "run", run)
    monkeypatch.setattr(formal_model_transport, "native_journal", journals.__getitem__)
    root = tmp_path / "run"
    capture.prepare(root, SOURCE)
    return root, seen, binary


def test_startup_timeout_retries_once_and_admits_using_the_preserved_result(tmp_path, monkeypatch):
    root, seen, _ = fake_batch(
        tmp_path,
        monkeypatch,
        {
            LEFT: ["timeout", "complete"],
            RIGHT: ["complete"],
        },
    )
    result = capture.launch(root)
    first, second = capture.ATTEMPTS
    assert seen == {LEFT: 2, RIGHT: 1}
    assert result["distinct_native_sessions"] == 3
    assert result["slots"][LEFT]["attempts"][first]["status"] == "timeout"
    assert result["slots"][LEFT]["attempts"][first]["usage"] == {}
    assert result["slots"][LEFT]["attempts"][second]["usage"]["output_tokens"] == 4
    assert result["slots"][LEFT]["selected_attempt"] == second
    log = root / LEFT / first / "events.jsonl"
    assert result["slots"][LEFT]["attempts"][first]["artifacts"]["events.jsonl"] == digest(
        log.read_bytes()
    )
    assert capture.launch(root) == result
    assert seen == {LEFT: 2, RIGHT: 1}
    assert capture.sealed_replies(root, SOURCE) == {
        LEFT: opinion(LEFT).rstrip(),
        RIGHT: opinion(RIGHT).rstrip(),
    }

    packet = author.packet(SOURCE, "fixture")
    supplied = {
        "status": "translated",
        "author": "fixture",
        "packet_sha256": packet["packet_sha256"],
        "note": "Fixture.",
        "reading": read_review(LEFT),
    }
    author_path, raw, output = (
        tmp_path / name for name in ("author.json", "reply.bin", "receipt.json")
    )
    write(author_path, packet)
    raw.write_bytes(stable(supplied))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "review",
            *map(str, (author_path, raw, output)),
            "--capture",
            str(root),
        ],
    )
    recovered.main()
    assert read(output)["status"] == "accepted"

    with pytest.raises(ValueError, match="different policy source"):
        capture.sealed_replies(root, SOURCE + " ")
    changed = root / LEFT / second / "first-message.bin"
    changed.write_bytes(b"changed")
    with pytest.raises(ValueError, match="attempt artifacts changed"):
        capture.sealed_replies(root, SOURCE)


def read_review(slot):
    return json.loads(opinion(slot))["readings"][0]


@pytest.mark.parametrize(
    "outcome,status",
    [
        ("late_timeout", "timeout"),
        ("exit", "native_exit"),
        ("invalid", "captured"),
        ("unattested", "unattested"),
    ],
)
def test_failures_with_progress_other_failures_and_json_errors_get_no_retry(
    tmp_path,
    monkeypatch,
    outcome,
    status,
):
    root, seen, _ = fake_batch(tmp_path, monkeypatch, {LEFT: [outcome], RIGHT: ["complete"]})
    result = capture.launch(root)
    assert seen == {LEFT: 1, RIGHT: 1}
    left = result["slots"][LEFT]
    assert left["status"] == status
    assert len(left["attempts"]) == 1
    assert (LEFT in capture.sealed_replies(root, SOURCE)) == (outcome == "invalid")
    if outcome == "late_timeout":
        assert (root / LEFT / capture.ATTEMPTS[0] / "first-message.bin").read_bytes() == opinion(
            LEFT
        ).rstrip()
        assert left["attempts"][capture.ATTEMPTS[0]]["usage"]["output_tokens"] == 4


def test_retry_timeout_exhausts_the_slot(tmp_path, monkeypatch):
    root, seen, _ = fake_batch(
        tmp_path,
        monkeypatch,
        {
            LEFT: ["timeout", "timeout"],
            RIGHT: ["complete"],
        },
    )
    result = capture.launch(root)
    assert seen == {LEFT: 2, RIGHT: 1}
    assert result["slots"][LEFT]["status"] == "timeout"
    assert result["slots"][LEFT]["selected_attempt"] is None
    assert LEFT not in capture.sealed_replies(root, SOURCE)
    assert capture.launch(root) == result


@pytest.mark.parametrize("interrupted_index", [0, 1])
def test_interrupted_claim_is_preserved_without_reissuing_it(
    tmp_path, monkeypatch, interrupted_index
):
    root, seen, binary = fake_batch(
        tmp_path,
        monkeypatch,
        {
            LEFT: ["timeout"],
            RIGHT: ["complete"],
        },
    )
    if interrupted_index == 1:
        binding = capture.registered(root)["slots"][LEFT]
        capture.execute(root / LEFT, capture.ATTEMPTS[0], binary, binding)
    folder = root / LEFT / capture.ATTEMPTS[interrupted_index]
    folder.mkdir()
    write(folder / "claim.json", {"prior_claim": True})
    result = capture.launch(root)
    assert seen[LEFT] == interrupted_index and seen[RIGHT] == 1
    assert result["slots"][LEFT]["status"] == "interrupted"
    assert result["slots"][LEFT]["selected_attempt"] is None
    assert read(folder / "claim.json") == {"prior_claim": True}


def test_concurrent_dispatch_and_changed_registration_cannot_issue_requests(tmp_path, monkeypatch):
    root, seen, _ = fake_batch(tmp_path, monkeypatch, {})
    with (root / "dispatch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            capture.launch(root)
    (root / LEFT / "prompt.txt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Registered source packet or prompt changed"):
        capture.launch(root)
    assert not seen
