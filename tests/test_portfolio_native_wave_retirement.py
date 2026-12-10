import json

import pytest

from bench import portfolio_native_wave as wave
from bench.portfolio_corpus_journal import DispatchBlocked
from bench.roadmap_full_inputs import canonical, digest, seal


@pytest.fixture
def held_wave(tmp_path, monkeypatch):
    controller = "/root/fixture"
    journal = tmp_path / "coordinator.jsonl"
    rows = [
        {"type": "session_meta", "timestamp": "2026-12-10T00:00:00Z",
         "payload": {"id": "coordinator", "agent_path": controller}},
        {"type": "event_msg", "timestamp": "2026-12-10T00:00:01Z", "payload": {"type": "task_started"}},
        {"type": "event_msg", "timestamp": "2026-12-10T00:00:02Z",
         "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 30}}}},
        {"type": "event_msg", "timestamp": "2026-12-10T00:00:03Z", "payload": {"type": "task_complete"}},
    ]
    journal.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))
    plan = {"model": wave.MODEL, "parallel": 2, "controller": controller,
            "caps": {"generation": 100, "assessment": 0, "coordination": 100, "closeout": 10, "total": 210},
            "coordination_reserve": 0, "future_reserve": {},
            "coordination_windows": [{"journal": str(journal), "name": controller,
                                      "session": "coordinator", "role": "coordination"}],
            "jobs": [{"name": name, "role": "generation", "reservation": 10}
                     for name in ("first", "second", "unclaimed")]}
    seal(tmp_path / "plan.json", plan)
    pin = digest(canonical(plan))
    for name in ("first", "second"):
        seal(tmp_path / "jobs" / name / "claim.json", {"plan_sha256": pin, "reader": f"{controller}/{name}"})
    monkeypatch.setattr(wave, "_locate", lambda _: None)
    return tmp_path, pin, journal, rows


def test_retirement_preserves_claims_and_closes_stage(held_wave):
    out, pin, _, _ = held_wave
    assert wave.claim(out, pin)["state"] == "awaiting_capture"
    with pytest.raises(DispatchBlocked, match="exactly once"):
        wave.retire_unlaunched(out, pin, ["first"])
    before = (out / "jobs/first/claim.json").read_bytes()
    assert wave.retire_unlaunched(out, pin, ["first", "second"])["jobs"] == ["first", "second"]
    assert wave.retire_unlaunched(out, pin, ["second", "first"])["jobs"] == ["first", "second"]
    assert wave.claim(out, pin)["state"] == "closed_to_dispatch"
    assert wave.capture(out, pin)["statuses"] == {"retired_before_launch": 2, "not_dispatched": 1}
    assert not (out / "jobs/first/terminal.json").exists()
    assert (out / "jobs/first/claim.json").read_bytes() == before
    assert wave.closeout(out, pin)["observed"]["generation"] == 0


def test_retirement_refuses_an_active_coordinator(held_wave):
    out, pin, journal, rows = held_wave
    journal.write_bytes(b"".join(canonical(row) + b"\n" for row in rows[:-1]))
    with pytest.raises(DispatchBlocked, match="completed coordinator"):
        wave.retire_unlaunched(out, pin, ["first", "second"])


def test_retirement_refuses_a_recorded_launch_without_a_reader_journal(held_wave):
    out, pin, journal, rows = held_wave
    rows.insert(-1, {"type": "response_item", "payload": {"type": "function_call", "name": "spawn_agent",
                 "arguments": json.dumps({"task_name": "first"})}})
    journal.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))
    with pytest.raises(DispatchBlocked, match="launch evidence"):
        wave.retire_unlaunched(out, pin, ["first", "second"])


def test_late_reader_evidence_blocks_closeout(held_wave, monkeypatch):
    out, pin, journal, _ = held_wave
    wave.retire_unlaunched(out, pin, ["first", "second"])
    monkeypatch.setattr(wave, "_locate", lambda name: ("unexpected", journal) if name.endswith("/first") else None)
    with pytest.raises(DispatchBlocked, match="launch evidence"):
        wave.closeout(out, pin)
