from bench.policy_disagreement import r83fg_native as batches
from bench.policy_disagreement import r86_run as run
from bench.policy_disagreement import r86_score, r86_transport
from bench.policy_disagreement.study import digest, read, stable, write
from bench.policy_disagreement.witness import cedar_domain


def test_transport_notice_preserves_native_attestation_and_tool_rejection(monkeypatch, tmp_path):
    runner = r86_transport.transport()
    thread = "12345678-1234-1234-1234-123456789abc"
    journal = [
        {"type": "session_meta", "payload": {"id": thread}},
        {"type": "turn_context", "payload": {"model": runner.MODEL, "effort": runner.EFFORT}},
    ]
    monkeypatch.setattr(
        runner, "journal_for", lambda _: b"".join(stable_line(item) for item in journal)
    )
    reply = '{"verdict":"yes","reason":"fixture"}'
    events = [
        {"type": "thread.started", "thread_id": thread},
        {
            "type": "item.completed",
            "item": {"type": "error", "message": r86_transport.NOTICE + " Temporary disconnect."},
        },
        {"type": "item.completed", "item": {"type": "agent_message", "text": reply}},
        {"type": "turn.completed", "usage": {"output_tokens": 12}},
    ]
    raw = b"".join(stable_line(event) for event in events)
    for name, status in (("clean", "captured"), ("tool", "non_authoring_tool_use")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "events.jsonl").write_bytes(raw)
        if name == "tool":
            journal.append({"type": "response_item", "payload": {"type": "function_call"}})
        terminal = {}
        assert runner.inspect({"author": None}, folder, terminal) == status
        assert terminal["transport_notices"] == 1
        assert terminal["observed"] == {"model": runner.MODEL, "effort": runner.EFFORT}
        assert raw == (folder / "events.jsonl").read_bytes()
        assert (folder / "first-message.bin").read_text() == reply


def stable_line(row):
    import json

    return (json.dumps(row) + "\n").encode()


def test_frozen_pipeline_charges_only_actual_routes_and_preserves_open(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "FAMILIES", 2)
    monkeypatch.setattr(run, "REQUESTS_PER_FAMILY", 2)
    monkeypatch.setattr(run.enrollment, "verify_custody", lambda _: None)
    source = "A member may read an unrestricted record."
    sources = {"compiled": {"source": source}, "missing": {"source": source}}
    requests = {
        key: {"one": "Robin is a member.", "two": "Casey makes a request."} for key in sources
    }
    domain = cedar_domain()
    target = "".join(
        "1" if row["member"] and not row["edit"] and not row["restricted"] else "0"
        for row in domain.rows
    )
    refs = {
        key: {
            "vector": target,
            "reserved": list(range(48)),
            "requests": {
                "one": {"facts": {"member": True}, "completions": [32, 34]},
                "two": {"facts": {}, "completions": [0]},
            },
        }
        for key in sources
    }
    study = tmp_path / "study"

    def read_panel(_path, *, narratives=False, labels=False):
        if labels:
            assert (study / "narrative-lock.json").is_file()
            return sources, requests, refs, {}
        return (sources, requests) if narratives else (sources,)

    def launch(target_dir, _workers):
        manifest, jobs = batches.verified(target_dir)
        kind = manifest["kind"]
        if kind != "author":
            assert (study / "policy-lock.json").is_file()
        for job in jobs:
            key = job["task"]
            status, payload = "captured", None
            folder = target_dir / r86_transport.PHASE / "jobs" / job["job_id"]
            packet = read(folder / "packet.json")
            if kind == "author":
                payload = {"author": job["author"], "packet_sha256": job["packet_sha256"]}
                if key == "missing":
                    payload.update(status="abstain", reason="Fixture")
                else:
                    payload.update(
                        status="translated",
                        meanings={
                            packet["focus"][0]: {
                                "kind": "rules",
                                "grants": [
                                    {
                                        "action": "read",
                                        "groups": [{"member": True, "restricted": False}],
                                    }
                                ],
                            }
                        },
                    )
            elif kind == "mapping":
                assert key.startswith("compiled/")
                if key.endswith("one"):
                    status = "timeout"
                else:
                    payload = {"status": "mapped", "facts": {"member": "unknown"}}
            elif kind == "mapping-retry":
                assert key == "compiled/one"
                payload = {
                    "status": "mapped",
                    "facts": {"member": True},
                    "support": {"member": "Robin is a member."},
                }
            elif kind == "direct":
                if key == "missing/one":
                    status = "timeout"
                elif key == "missing/two":
                    status = "interrupted"
                else:
                    payload = {
                        "verdict": "yes" if key.endswith("one") else "abstain",
                        "reason": "Fixture",
                    }
            else:
                assert key in ("compiled/two", "missing/one")
                payload = {
                    "verdict": "no" if key.startswith("compiled") else "open",
                    "reason": "Fixture",
                }
            terminal = {"status": status, "sessions": [kind + key], "usage": {}}
            if status == "captured":
                raw = stable(payload)
                (folder / "first-message.bin").write_bytes(raw)
                terminal.update(
                    usage={"input_tokens": 10, "output_tokens": 2},
                    observed={
                        "model": run.native.SETTINGS["model"],
                        "effort": run.native.SETTINGS["effort"],
                    },
                    response_sha256=digest(raw),
                )
            write(folder / "terminal.json", terminal)

    monkeypatch.setattr(run.panel, "read_panel", read_panel)
    monkeypatch.setattr(run.transport, "launch", launch)
    panel_path = tmp_path / "panel"
    panel_path.mkdir()
    write(panel_path / "freeze.json", {})
    write(panel_path / "requests.json", requests)
    qualification = tmp_path / "qualification.json"
    write(qualification, {"qualified": True})
    run.freeze(study, panel_path, qualification)
    assert not list((study / "batches").iterdir())
    run.author_policies(study, 1)
    run.narratives(study, 1)
    scored = r86_score.score(study)
    assert scored["families"]["compiled"]["narratives"]["one"]["answers"]["hybrid"] == "open"
    assert scored["families"]["missing"]["narratives"]["two"]["answers"]["hybrid"] == "unanswered"
    assert scored["narratives"]["hybrid"] == {"correct": 3, "unanswered": 1, "open": 2}
    assert scored["fallback_routed"] == 3
    assert scored["cost"]["standalone_hybrid"]["mapping"]["attempts"] == 3
    assert scored["cost"]["standalone_hybrid"]["direct_fallback"]["attempts"] == 5
    assert scored["cost"]["standalone_direct"]["attempts"] == 6
    assert scored["cost"]["actual_research"]["attempts"] == 11
    assert scored["exact"] == 1
