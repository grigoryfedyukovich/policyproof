import json
import shutil
import subprocess
import sys
from uuid import NAMESPACE_URL, uuid5

import pytest

from bench import formal_model_transport
from bench.policy_disagreement import r89_host_bound_review as gate
from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_source_review_capture as runner
from bench.policy_disagreement import r89_structured_source_review_v2 as legacy
from bench.policy_disagreement.study import digest, read, stable, write

SOURCE = "Only owners may read a restricted record."
LEFT, RIGHT = gate.prior.REVIEWERS


def reading(source=SOURCE, *, restricted=True):
    sentence = next(iter(author.packet(source, "fixture")["source_sentences"]))
    return {
        "name": "owner route",
        "barriers": [],
        "context": {},
        "unresolved": {},
        "grants": [
            {
                "key": "owners",
                "when": {
                    "action": "read",
                    "terms": {"owner": True, "restricted": restricted},
                    "sentence_ids": [sentence],
                },
            }
        ],
    }


def reply(source=SOURCE, **fields):
    return stable(
        {"status": "reviewed", "note": "Owner route.", "readings": [reading(source)]} | fields
    )


def submission(source=SOURCE, *, restricted=True):
    packet = author.packet(source, "fixture")
    return packet, stable(
        {
            "status": "translated",
            "author": "fixture",
            "packet_sha256": packet["packet_sha256"],
            "note": "Fixture.",
            "reading": reading(source, restricted=restricted),
        }
    )


def lines(rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


def fake_runtime(tmp_path, monkeypatch, *, responses=None, timeout_slots=()):
    executable = tmp_path / "codex"
    executable.write_bytes(b"test launcher")
    monkeypatch.setattr(runner, "launcher", lambda: executable)
    journals = {}
    attempts = {}

    def run(command, *, input, stdout, stderr, cwd, env, timeout, check):
        packet = json.loads(input[len(runner.HEADER) :])
        identity = packet["capture_id"], packet["reviewer"]
        attempt = attempts.get(identity, 0)
        attempts[identity] = attempt + 1
        session = str(uuid5(NAMESPACE_URL, f"{identity}/{attempt}"))
        events = [{"type": "thread.started", "thread_id": session}, {"type": "turn.started"}]
        if packet["reviewer"] in timeout_slots and attempt == 0:
            stdout.write(lines(events))
            raise subprocess.TimeoutExpired(command, timeout)
        raw = (responses or {}).get(packet["reviewer"], reply(packet["source"])).rstrip()
        events.extend(
            [
                {"type": "item.completed", "item": {"type": "agent_message", "text": raw.decode()}},
                {"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 4}},
            ]
        )
        journals[session] = lines(
            [
                {"type": "session_meta", "payload": {"id": session}},
                {
                    "type": "turn_context",
                    "payload": {"model": runner.MODEL, "effort": runner.EFFORT, "cwd": cwd},
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"text": input.decode()}],
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"text": raw.decode()}],
                    },
                },
            ]
        )
        stdout.write(lines(events))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", run)
    monkeypatch.setattr(formal_model_transport, "native_journal", journals.__getitem__)
    return attempts, journals


def captured(tmp_path, monkeypatch, **options):
    fake_runtime(tmp_path, monkeypatch, **options)
    root = tmp_path / "capture"
    gate.prepare(root, SOURCE)
    return root, gate.launch(root)


def test_packets_expose_only_content_schema_and_bind_distinct_slots_and_runs(tmp_path, monkeypatch):
    fake_runtime(tmp_path, monkeypatch)
    first, second = tmp_path / "one", tmp_path / "two"
    gate.prepare(first, SOURCE)
    gate.prepare(second, SOURCE)
    packets = [
        read(root / slot / "packet.json") for root in (first, second) for slot in (LEFT, RIGHT)
    ]
    assert all(
        "packet_sha256" not in packet and "packet_sha256" not in str(packet["response_schema"])
        for packet in packets
    )
    assert all("Copy packet_sha256" not in packet["instructions"] for packet in packets)
    assert packets[0]["capture_id"] == packets[1]["capture_id"]
    assert packets[0]["capture_id"] != packets[2]["capture_id"]
    assert len({digest(stable(packet)) for packet in packets}) == 4


def test_verified_host_binding_replays_the_first_native_reply_after_retry(tmp_path, monkeypatch):
    root, seal = captured(tmp_path, monkeypatch, timeout_slots=(LEFT,))
    packet, raw = submission()
    assert seal["bindings"][LEFT]["attempt"] == "attempt-02"
    assert seal["native"]["distinct_native_sessions"] == 3
    assert seal["bindings"][LEFT]["session"] != seal["bindings"][RIGHT]["session"]

    def unavailable(session):
        raise FileNotFoundError(session)

    monkeypatch.setattr(formal_model_transport, "native_journal", unavailable)
    result = gate.admit(raw, packet, root)
    assert result["status"] == "accepted"
    assert result["formula"] == author.admit(raw, packet)["formula"]
    reader = result["reader_evidence"][LEFT]
    assert reader["host_binding"] == seal["bindings"][LEFT]
    assert reader["reply_sha256"] == digest(reply().rstrip())
    assert reader["packet_sha256"] == reader["host_binding"]["packet_sha256"]

    bad_packet, bad_raw = submission(restricted=False)
    withheld = gate.admit(bad_raw, bad_packet, root)
    assert withheld["status"] == "flagged" and withheld["unchecked"]["formula"]
    assert withheld["source_review"]["findings"][0]["code"] == "reviewed_source_false_permission"


def test_recovery_only_applies_to_content_after_capture_verification(tmp_path, monkeypatch):
    original = reply().rstrip() + b"]}"
    root, _ = captured(tmp_path, monkeypatch, responses={LEFT: original})
    packet, raw = submission()
    result = gate.admit(raw, packet, root)
    assert result["status"] == "accepted"
    evidence = result["reader_evidence"][LEFT]
    assert evidence["syntax_recovery"]["removed_delimiters"] == "]}"
    assert (
        evidence["reply_sha256"] == evidence["host_binding"]["response_sha256"] == digest(original)
    )


def test_reply_supplied_identity_is_invalid_and_old_hash_checks_are_retained(tmp_path, monkeypatch):
    wrong_hash = "0" * 64
    root, _ = captured(tmp_path, monkeypatch, responses={RIGHT: reply(packet_sha256=wrong_hash)})
    packet, raw = submission()
    result = gate.admit(raw, packet, root)
    assert result["status"] == "review_required"
    assert result["reader_evidence"][RIGHT]["status"] == "invalid"
    assert "Extra inputs are not permitted" in result["reader_evidence"][RIGHT]["error"]
    old = legacy.admit(raw, packet, {RIGHT: reply(packet_sha256=wrong_hash).rstrip() + b"]}"})
    assert old["reader_evidence"][RIGHT]["status"] == "invalid"
    assert "does not bind" in old["reader_evidence"][RIGHT]["error"]


def test_trusted_journal_is_checked_before_publication(tmp_path, monkeypatch):
    _, journals = fake_runtime(tmp_path, monkeypatch)
    root = tmp_path / "capture"
    gate.prepare(root, SOURCE)
    counts = {}

    def lookup(session):
        counts[session] = counts.get(session, 0) + 1
        raw = journals[session]
        if counts[session] == 1:
            return raw
        rows = runner.events(raw)
        rows[-1]["payload"]["content"][0]["text"] = "Changed first response."
        return lines(rows)

    monkeypatch.setattr(formal_model_transport, "native_journal", lookup)
    with pytest.raises(ValueError, match="Native journal differs"):
        gate.launch(root)
    assert not (root / "sealed.json").exists()


def test_rehashed_reply_and_event_stream_cannot_override_the_journal(tmp_path, monkeypatch):
    root, seal = captured(tmp_path, monkeypatch)
    folder = root / LEFT / seal["bindings"][LEFT]["attempt"]
    changed = reply(note="Edited reply.").rstrip()
    (folder / "first-message.bin").write_bytes(changed)
    stream = folder / "events.jsonl"
    rows = runner.events(stream.read_bytes())
    next(row["item"] for row in rows if row.get("type") == "item.completed")["text"] = (
        changed.decode()
    )
    stream.write_bytes(lines(rows))
    terminal = read(folder / "terminal.json")
    terminal.update(response_sha256=digest(changed), artifacts=runner.artifacts(folder))
    (folder / "terminal.json").write_bytes(stable(terminal))
    packet, raw = submission()
    with pytest.raises(ValueError, match="Native journal differs"):
        gate.admit(raw, packet, root)


@pytest.mark.parametrize("different_run", [False, True])
def test_rehashed_cross_slot_or_cross_run_capture_fails_registered_prompt(
    tmp_path, monkeypatch, different_run
):
    established, sealed = captured(tmp_path, monkeypatch)
    foreign = tmp_path / "foreign" if different_run else established
    foreign_slot = LEFT if different_run else RIGHT
    previous = established / LEFT / sealed["bindings"][LEFT]["attempt"]
    if different_run:
        gate.prepare(foreign, SOURCE)
    swap = tmp_path / "swap"
    shutil.copytree(previous, swap)
    manifest = gate.registered(foreign)
    expected = manifest["slots"][foreign_slot]
    claim = read(swap / "claim.json") | {"prompt_sha256": expected["prompt_sha256"]}
    (swap / "claim.json").write_bytes(stable(claim))
    path = foreign / foreign_slot / "attempt-01"
    if path.exists():
        path.rename(tmp_path / "right-preserved")
    swap.rename(path)
    attempt = read(path / "terminal.json") | {
        "prompt_sha256": expected["prompt_sha256"],
        "artifacts": runner.artifacts(path),
    }
    (path / "terminal.json").write_bytes(stable(attempt))
    with pytest.raises(ValueError, match="Native journal differs"):
        gate.selected_binding(
            foreign, manifest, foreign_slot, "attempt-01", attempt, attest_native=False
        )


def test_reused_session_and_wrong_source_are_rejected(tmp_path, monkeypatch):
    root, seal = captured(tmp_path, monkeypatch)
    packet, raw = submission("Owners may read every kind of record.")
    with pytest.raises(ValueError, match="different policy source"):
        gate.admit(raw, packet, root)

    path = root / RIGHT / "attempt-01" / "terminal.json"
    terminal = read(path)
    terminal["sessions"] = [seal["bindings"][LEFT]["session"]]
    path.write_bytes(stable(terminal))
    packet, raw = submission()
    with pytest.raises(ValueError, match="session was reused"):
        gate.admit(raw, packet, root)


def test_cli_capture_and_admission_retain_incomplete_review(tmp_path, monkeypatch):
    partial = reading()
    sentence = next(iter(author.packet(SOURCE, "fixture")["source_sentences"]))
    partial["unresolved"] = {sentence: "Reference is ambiguous."}
    fake_runtime(tmp_path, monkeypatch, responses={RIGHT: reply(readings=[partial])})
    source, root, author_path, raw_path, output = (
        tmp_path / name
        for name in ("policy.txt", "capture", "author.json", "reply.json", "result.json")
    )
    source.write_text(SOURCE, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["host-review", "prepare", str(source), str(root)])
    gate.main()
    monkeypatch.setattr(sys, "argv", ["host-review", "launch", str(root)])
    gate.main()
    packet, raw = submission()
    write(author_path, packet)
    raw_path.write_bytes(raw)
    monkeypatch.setattr(
        sys, "argv", ["host-review", "admit", *map(str, (author_path, raw_path, root, output))]
    )
    gate.main()
    result = read(output)
    assert result["status"] == "review_required"
    assert result["reader_evidence"][RIGHT]["status"] == "incomplete"
    assert "formula" not in result and result["unchecked"]["formula"]
