"""Full batch handoff fixture with sealed native-style journals."""

from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from bench.portfolio_corpus_batch import BatchRun, runtime_pins
from bench.portfolio_corpus_journal import CHUNK_BYTES, parse_batch, prepare_delivery, verify_receipt
from bench.portfolio_corpus_transport import DispatchBlocked
from bench.roadmap_full_inputs import canonical, digest, read, seal


def write_journal(path, session, tokens, chunks=None, reply=None, *, one_call=False, chunks_per_call=1):
    rows = [
        {"type": "session_meta", "timestamp": datetime.now(timezone.utc).isoformat(),
         "payload": {"id": session}},
        {"type": "turn_context", "payload": {"model": "gpt-6-luna"}},
    ]
    if chunks is not None:
        frame = {"type": "input_text", "text": "Script completed\nWall time 0.1 seconds\nOutput:\n"}
        groups = [chunks] if one_call else [chunks[start:start + chunks_per_call]
                                            for start in range(0, len(chunks), chunks_per_call)]
        for index, parts in enumerate(groups):
            call_id = f"deliver-{index}"
            rows.extend([
                {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                    "call_id": call_id}},
                {"type": "response_item", "payload": {"type": "custom_tool_call_output",
                    "call_id": call_id, "output": [frame, *[{"type": "input_text", "text": part} for part in parts]]}},
            ])
        rows.append({"type": "response_item", "payload": {"role": "assistant",
                     "phase": "final_answer", "content": [{"text": reply + "\n\n**Next step** test."}]}})
    rows.extend([
        {"type": "event_msg", "payload": {"type": "token_count",
            "info": {"total_token_usage": {"total_tokens": tokens}}}},
        {"type": "event_msg", "payload": {"type": "task_complete"}},
    ])
    path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))


def test_native_receipt_binds_each_chunk_first_reply_and_post_reply_meter(tmp_path):
    request = b"x" * (CHUNK_BYTES - 1) + "🦀tail".encode()
    delivery = tmp_path / "delivery"
    manifest = prepare_delivery(request, delivery).read_bytes()
    assert prepare_delivery(request, delivery).read_bytes() == manifest
    chunks = [(delivery / f"{index:03}.txt").read_text() for index in range(2)]
    assert chunks == ["x" * (CHUNK_BYTES - 1), "🦀tail"]
    journal = tmp_path / "journal.jsonl"
    reply = b'{"rows":[]}'
    write_journal(journal, "luna", 17, chunks, reply.decode())
    good = journal.read_bytes()
    receipt = verify_receipt(good, "luna", request, reply, manifest)
    assert receipt["observed_tokens"] == 17
    assert receipt["delivery_manifest_sha256"] == digest(manifest)
    for delivered in ([chunks[1], chunks[0]], chunks[:1], [chunks[0], "WRONG"], [*chunks, "extra"]):
        write_journal(journal, "luna", 17, delivered, reply.decode())
        with pytest.raises(DispatchBlocked):
            verify_receipt(journal.read_bytes(), "luna", request, reply, manifest)
    for tampered in (good.replace(b'"call_id":"deliver-1","output"', b'"call_id":"different","output"'),
                     good.replace(b'"total_tokens":17', b'"total_tokens":0')):
        assert tampered != good
        with pytest.raises(DispatchBlocked):
            verify_receipt(tampered, "luna", request, reply, manifest)
    with pytest.raises(DispatchBlocked, match="first final-answer bytes"):
        verify_receipt(good, "luna", request, b'{}', manifest)
    write_journal(journal, "luna", 19, chunks, reply.decode(), one_call=True)
    combined = journal.read_bytes()
    assert verify_receipt(combined, "luna", request, reply, manifest, one_call=True)["observed_tokens"] == 19
    with pytest.raises(DispatchBlocked):
        verify_receipt(combined, "luna", request, reply, manifest)
    with pytest.raises(DispatchBlocked):
        verify_receipt(good, "luna", request, reply, manifest, one_call=True)
    write_journal(journal, "luna", 19, ["".join(chunks)], reply.decode(), one_call=True)
    with pytest.raises(DispatchBlocked):
        verify_receipt(journal.read_bytes(), "luna", request, reply, manifest, one_call=True)


def test_row_validation_preserves_siblings_and_quarantines_bad_rows():
    rows = [{"id": "keep", "response": {}}, 7, {"id": "dupe"}, {"id": "unknown"}, {"id": "dupe"}]
    result = parse_batch(["keep", "dupe", "empty"], {"rows": rows})
    assert [row["status"] for row in result["cases"]] == ["present", "ambiguous_duplicate", "missing"]
    assert result["cases"][0]["row"] == rows[0]
    assert [entry["status"] for entry in result["quarantined"]] == ["unknown_id", "malformed_row"]


def test_native_receipt_checks_paired_groups_and_single_chunk_tail(tmp_path):
    chunks = ["x" * CHUNK_BYTES, "y" * CHUNK_BYTES, "tail"]
    request = "".join(chunks).encode()
    manifest = prepare_delivery(request, tmp_path / "delivery").read_bytes()
    journal = tmp_path / "luna.jsonl"
    reply = b'{"rows":[]}'
    write_journal(journal, "luna", 19, chunks, reply.decode(), chunks_per_call=2)
    assert verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                          chunks_per_call=2)["observed_tokens"] == 19
    write_journal(journal, "luna", 19, chunks, reply.decode(), one_call=True)
    with pytest.raises(DispatchBlocked):
        verify_receipt(journal.read_bytes(), "luna", request, reply, manifest, chunks_per_call=2)


def test_byte_exact_joined_delivery_admits_only_pinned_bytes_and_known_ack(tmp_path):
    chunks = ["x" * (CHUNK_BYTES - 1), "🦀tail"]
    request = "".join(chunks).encode()
    manifest = prepare_delivery(request, tmp_path / "delivery").read_bytes()
    journal = tmp_path / "luna.jsonl"
    reply = b'{"rows":[]}'
    ack = '{"content":[{"type":"text","text":"Running summary updated."}],"isError":false}'
    joined = "".join(chunks)
    for parts in ([joined], [ack, joined], [joined[:50], joined[50:]]):
        write_journal(journal, "luna", 19, parts, reply.decode(), one_call=True)
        receipt = verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                                 chunks_per_call=2, allow_joined=True)
        assert receipt["observed_tokens"] == 19
    write_journal(journal, "luna", 19, [ack, joined], reply.decode())
    assert verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                          chunks_per_call=2, allow_joined=True)["observed_tokens"] == 19
    write_journal(journal, "luna", 19, [ack, ack, joined], reply.decode())
    with pytest.raises(DispatchBlocked, match="duplicate delivery preamble"):
        verify_receipt(journal.read_bytes(), "luna", request, reply, manifest, chunks_per_call=2, allow_joined=True)
    write_journal(journal, "luna", 19, [joined], reply.decode(), one_call=True)
    with pytest.raises(DispatchBlocked):
        verify_receipt(journal.read_bytes(), "luna", request, reply, manifest, chunks_per_call=2)
    for parts in ([joined + "\n"], [ack, ack, joined], [joined, ack], [ack, "!" + joined[1:]], ["other", joined]):
        write_journal(journal, "luna", 19, parts, reply.decode(), one_call=True)
        with pytest.raises(DispatchBlocked):
            verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                           chunks_per_call=2, allow_joined=True)


def test_four_chunk_delivery_rejects_repeated_groups(tmp_path):
    pieces = [digit * CHUNK_BYTES for digit in "1234567"] + ["tail"]
    request = "".join(pieces).encode()
    manifest = prepare_delivery(request, tmp_path / "delivery").read_bytes()
    journal = tmp_path / "luna.jsonl"
    reply = b'{"rows":[]}'
    groups = ["".join(pieces[:4]), "".join(pieces[4:])]
    write_journal(journal, "luna", 19, groups, reply.decode())
    assert verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                          chunks_per_call=4, allow_joined=True)["observed_tokens"] == 19
    write_journal(journal, "luna", 19, [groups[0], *groups], reply.decode())
    with pytest.raises(DispatchBlocked):
        verify_receipt(journal.read_bytes(), "luna", request, reply, manifest,
                       chunks_per_call=4, allow_joined=True)


@pytest.mark.parametrize("first_reply", ["valid", "empty", "wrong_target"])
def test_batches_advance_only_after_a_usable_first_reply(tmp_path, first_reply):
    question = "Is this fee required?"
    rule = "Certified applicants do not pay a fee."
    rationale = "Certified applicants do not pay a fee under the supplied policy."
    candidate = {"answer": "yes", "rationale": rationale, "criteria": None,
                 "conditions": [], "uncertain": False}
    response = {"selected_response": candidate, "aggregate_decision": {"answer": "yes", "findings": ["PRIVATE"]},
                "qualified_or_criteria": []}
    rows = [{"case_id": q, "inputs": {"question": question,
             "scenario": f"{q} is a certified applicant. " + "é" * 4700,
             "policy": rule, "supplemental_evidence": []}, "candidate": candidate, "response": response}
            for q in ("a", "b")]
    baseline = tmp_path / "baseline.jsonl"
    baseline.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))
    labels = tmp_path / "labels.json"
    labels.write_bytes(canonical([
        {"case_id": "a", "published": "no", "track": "unconditional_binary", "policy_family": "fixture"},
        {"case_id": "b", "published": "yes", "track": "unconditional_binary", "policy_family": "fixture"},
    ]))
    root = tmp_path / "run"
    seal(root / "run.json", {
        "model": "gpt-6-luna", "delivery_mode": "paired_chunks", "limits": {"cases": 1, "bytes": 100000},
        "baseline_sha256": digest(baseline.read_bytes()), "runtime_sha256": runtime_pins(),
        "evaluator_labels_sha256": digest(labels.read_bytes()), "outcomes": {"fixed_count": 2, "audit_count": 0},
        "budget": {"cap": 100000000, "reserve": 1000000, "sessions": 160,
                   "preflight_calibration": {"delivery_mode": "paired_chunks", "turn_tokens": 100,
                                             "tokens_per_prefix_kib": 1, "reply_tokens": 1},
                   "role_caps": {"coordination": 100000000, "production": 100000000}},
    })
    run = BatchRun(root)
    main = tmp_path / "main.jsonl"
    write_journal(main, "main", 1200000)
    usage_config = tmp_path / "usage.json"
    usage = {"main": {"name": "main", "role": "coordination", "session": "main", "journal": str(main)},
             "workers": [], "session_caps": {"main": 100000000}}
    executed = []
    production_done = False
    while True:
        stage = run.plan_outcomes(baseline, labels) if production_done else run.plan(baseline)
        if not stage["queue"]:
            if production_done:
                break
            assert stage["completed"] == 2
            production_done = True
            continue
        assert len(executed) < 10
        key = stage["queue"][0]
        if not production_done:
            assert run.plan(baseline)["queue"] == stage["queue"]
        if not executed:
            assert [read(root / "queue" / (item + ".json"))["role"] for item in stage["queue"]] == [
                "proposal/polarity/1", "proposal/polarity/2", "proposal/polarity/1", "proposal/polarity/2",
            ]
        usage_config.write_bytes(canonical(usage))
        if not executed:
            with pytest.raises(DispatchBlocked, match="run preflight"):
                run.claim(key, usage_config)
            preflight = run.preflight(baseline, labels)
            assert preflight["proposal_sessions"] == preflight["baseline_outcome_sessions"] == 4
            run.config["budget"]["sessions"] = 7
            with pytest.raises(DispatchBlocked, match="session cap"):
                run.claim(key, usage_config)
            run.config["budget"]["sessions"] = 160
            calibration = run.config["budget"]["preflight_calibration"]
            calibration["delivery_mode"] = "single_call_chunks"
            with pytest.raises(DispatchBlocked, match="calibration for the registered delivery mode"):
                run.claim(key, usage_config)
            calibration["delivery_mode"] = "paired_chunks"
            write_journal(main, "main", 99000000)
            with pytest.raises(DispatchBlocked, match="exceeding remaining budget"):
                run.claim(key, usage_config)
            write_journal(main, "main", 1200000)
            assert not (root / "attempts" / key / "attempt.marker").exists()
        if len(executed) == 4:
            with pytest.raises(DispatchBlocked, match="cost checkpoint"):
                run.claim(key, usage_config)
            assert run.forecast(baseline, usage_config)["result"]["permit"]
        allowed = run.claim(key, usage_config)
        assert allowed["decision"] == "dispatch_permitted_once"
        assert allowed["delivery_mode"] == "paired_chunks"
        assert "request" not in allowed
        blocked = run.claim(key, usage_config)
        assert blocked["decision"] == "unresolved_attempt_no_dispatch"
        assert "delivery_manifest" not in blocked
        batch = read(root / "queue" / (key + ".json"))
        manifest_path = Path(allowed["delivery_manifest"])
        manifest = read(manifest_path)
        assert manifest["schema"] == "policyproof-exact-chunks-v1"
        chunks = []
        for item in manifest["chunks"]:
            path = Path(item["path"])
            assert path.parent == manifest_path.parent
            raw_chunk = path.read_bytes()
            assert 0 < len(raw_chunk) == item["bytes"] <= 8192
            assert digest(raw_chunk) == item["sha256"]
            chunks.append(raw_chunk.decode())
        prompt = "".join(chunks)
        assert prompt == batch["wire"]
        assert len(prompt.encode()) == manifest["request_bytes"]
        assert digest(prompt.encode()) == manifest["request_sha256"]
        assert "PRIVATE" not in prompt
        replies = []
        for alias, member in batch["members"].items():
            q, = member
            if batch["role"] == "proposal/polarity/2" and q == "b":
                replies.append(7)
                continue
            if batch["role"].startswith("proposal"):
                reply = {"target": question, "correction": {
                    "answer": "no", "rationale_quote": rationale, "policy_quotes": [rule],
                    "case_fact": {"source": "scenario", "quote": f"{q} is a certified applicant."},
                    "condition_quotes": [],
                }}
            elif batch["role"].startswith("admission"):
                reply = {"scope": "whole", "original_support": "unsupported", "proposed_support": "definitive",
                         "conditions_retained": True, "independent_route_resolved": True}
            else:
                inputs = json.loads(prompt)["rows"][0]["request"]["inputs"]
                reply = {"variants": {name: {
                    "adequacy": "adequate", "unsupported": "none" if val["answer"] == "no" else "material",
                    "strength": "definitive_no" if val["answer"] == "no" else "unresolved",
                    "partial_guidance": "not_useful",
                } for name, val in inputs["variants"].items()}}
            replies.append({"id": alias, "response": reply})
        if not executed and first_reply == "empty":
            replies.clear()
        if not executed and first_reply == "wrong_target":
            replies[0]["response"]["target"] = "Is a renewal required?"
        session = str(len(executed))
        journal, raw = tmp_path / (session + ".jsonl"), tmp_path / (session + ".json")
        payload = canonical({"rows": replies})
        raw.write_bytes(payload)
        path = root / "attempts" / key
        if not executed:
            assert len(chunks) > 1
            collapsed = tmp_path / "wrong-framing.jsonl"
            write_journal(collapsed, session, 7, [prompt], payload.decode())
            with pytest.raises(DispatchBlocked):
                run.record(key, collapsed, session, raw)
            assert (path / "attempt.marker").is_file()
            assert not (path / "seal.json").exists()
            assert run.claim(key, usage_config)["decision"] == "unresolved_attempt_no_dispatch"
        write_journal(journal, session, 7, chunks, payload.decode(), chunks_per_call=2)
        with pytest.raises(DispatchBlocked, match="session identity"):
            run.record(key, journal, "not-this-session", raw)
        if not executed:
            manifest_bytes = manifest_path.read_bytes()
            manifest_path.write_bytes(manifest_bytes + b"\n")
            with pytest.raises(DispatchBlocked, match="manifest differs"):
                run.record(key, journal, session, raw)
            manifest_path.write_bytes(manifest_bytes)
        recorded = run.record(key, journal, session, raw)
        assert recorded["status"] == "sealed"
        assert read(path / "usage.bin")["delivery_manifest_sha256"] == digest(manifest_path.read_bytes())
        assert run.claim(key, usage_config)["decision"] == "sealed_exact_request_no_dispatch"
        usage["workers"].append({"name": session, "role": "production", "session": session, "journal": str(journal)})
        usage["session_caps"][session] = 1000000
        if not executed:
            assert recorded["first_delivery"]["usable_rows"] == (first_reply == "valid")
            if first_reply != "valid":
                usage_config.write_bytes(canonical(usage))
                with pytest.raises(DispatchBlocked, match="zero usable review rows"):
                    run.claim(stage["queue"][1], usage_config)
                assert not (root / "attempts" / stage["queue"][1] / "attempt.marker").exists()
                return
        executed.append(batch["role"])
    final = {row["case_id"]: row for line in (root / "final-ledger.jsonl").read_bytes().splitlines()
             if (row := json.loads(line))}
    assert executed == ["proposal/polarity/1", "proposal/polarity/2"] * 2 + ["admission/1", "admission/2"] + ["outcome/1", "outcome/2"] * 2
    assert final["a"]["status"] == "changed_normalization"
    assert final["a"]["response"]["selected_response"]["answer"] == "no"
    assert final["b"]["status"] == "preserved_after_check_failure"
    assert final["b"]["response"] == response
    usage_config.write_bytes(canonical(usage))
    scored = run.score(baseline, labels, usage_config)
    assert scored["resource_compliant"]
    assert scored["published_confusion"]["P1"]["tn"] == 1
    assert scored["promotion"]["status"] == "not_met"
