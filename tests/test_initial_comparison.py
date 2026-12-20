"""Deterministic end-to-end tests for the registered initial-only comparison."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_fresh_grounded_campaign import formula, public_rows, ref
from test_portfolio_corpus_batch import write_journal

from bench import initial_comparison as comparison


def encoded(value):
    return json.dumps(value).encode()


def test_frozen_initial_only_comparison(tmp_path):
    cases = ("yes", "no", "open", "inconsistent", "malformed", "missing", "component", "rejected")
    public = [public_rows()[0] | {"id": name} for name in cases]
    by_id = {row["id"]: row for row in public}
    annotation = tmp_path / "official.json"
    annotation.write_bytes(
        encoded({cid: {"answers": [["yes" if cid == "yes" else "no", []]]} for cid in cases})
    )
    root = tmp_path / "run"
    pin = comparison._prepare(public, root, comparison._pin(annotation), fixture=True)
    run = comparison.Run(root, pin)
    assert len(run.generation["jobs"]) == 4 * len(cases)
    assert run.status()["stages"]["generation"]["unissued"] == 4 * len(cases)
    with pytest.raises(ValueError, match="partial"):
        run.freeze_generation()
    with pytest.raises(ValueError, match="Only initial"):
        run.claim("calibration", "anything")

    for key in run.generation["order"]:
        job = run.generation["jobs"][key]
        public_case = by_id[job["case"]]
        method = job["method"]
        run.claim("generation", key)
        run = comparison.Run(root, pin)
        with pytest.raises(ValueError, match="already claimed"):
            run.claim("generation", key)
        raw = (root / "requests" / key).read_bytes().split(b"\n\n", 1)[1]
        wire = json.loads(raw)
        assert all(
            wire.get("payload", wire.get("inputs"))[field] == public_case[src]
            for field, src in (
                ("scenario", "scenario"),
                ("question", "question"),
                ("policy_text" if method == "formal" else "policy", "policy_text"),
            )
        )
        if method == "direct":
            answer = "no" if job["case"] in ("yes", "no") else "abstain"
            direct = {
                "answer": answer,
                "gap": None,
                "rationale": "Registered people may enter.",
                "evidence": {
                    "source": wire["inputs"]["policy_id"],
                    "quote": public_case["policy_text"],
                },
            }
            run._collect("generation", key, fixture_reply=encoded(direct))
            continue
        assert wire["phase"] == "sat_calibration"
        assert wire["payload"]["recorded_candidates"] == []
        candidate = formula(public_case)
        if job["case"] == "no":
            candidate["query"] = {"op": "not", "arg": ref("enter")}
        if job["case"] == "open":
            candidate["premise"] = {"op": "bool", "bool_value": True}
        if job["case"] in ("inconsistent", "component"):
            conflict_symbol = "enter" if job["case"] == "inconsistent" else "irrelevant"
            if conflict_symbol == "enter":
                candidate["rules"].append(
                    {"rule_id": "prohibition", "assertion": {"op": "not", "arg": ref("enter")}}
                )
            else:
                candidate["declarations"].append(
                    {"symbol_id": conflict_symbol, "description": "Unrelated fact"}
                )
                candidate["rules"].extend(
                    [
                        {"rule_id": "extra", "assertion": ref(conflict_symbol)},
                        {
                            "rule_id": "contradiction",
                            "assertion": {"op": "not", "arg": ref(conflict_symbol)},
                        },
                    ]
                )
        if job["case"] == "missing":
            run._collect("generation", key, failure="interrupted")
            continue
        raw = (
            b"{malformed"
            if job["case"] == "malformed"
            else encoded({} if job["case"] == "rejected" else candidate)
        )
        receipt = run._collect("generation", key, fixture_reply=raw)
        assert run._collect("generation", key, fixture_reply=b"replacement") == receipt
        assert (root / "attempts" / key / "first.bin").read_bytes() == raw

    frozen = run.freeze_generation()
    (root / "generation-freeze.json").unlink()  # The native tree published before interruption.
    assert run.freeze_generation() == frozen
    rows = {
        row["case"]: row
        for row in frozen["rows"]
        if row["method"] == "formal" and row["round"] == 1
    }
    assert rows["yes"]["answer"] == "yes"
    assert rows["no"]["answer"] == "no"
    assert rows["open"]["solver"]["global_finding"] == "OPEN"
    assert rows["inconsistent"]["solver"]["global_finding"] == "INCONSISTENT"
    assert rows["inconsistent"]["state"] == "abstention"
    assert rows["malformed"]["failure"] == "malformed_response"
    assert rows["missing"]["failure"] == "interrupted"
    assert rows["rejected"]["failure"] == "rejected_formula"
    assert rows["component"]["solver"]["basis"] == "query_component"
    assert rows["component"]["answer"] == "yes"
    assert rows["component"]["solver"]["global_finding"] == "INCONSISTENT"
    assert rows["component"]["solver"]["formula_sha256"]
    assert (root / rows["component"]["solver"]["formula_path"]).is_file()
    audits = run.replay(tmp_path / "replay")
    assert all(report["verified"] and report["snapshot"] for report in audits.values())

    summary = run.export_assessment()
    assert summary == {"planned_requests": 6, "planned_judgments": 20}
    with pytest.raises(ValueError, match="Assessment remains partial"):
        run.conclude(Path("/unused"))
    for key in run._queue("assessment")["order"]:
        job = run._queue("assessment")["jobs"][key]
        run.claim("assessment", key)
        wire = json.loads((root / "requests" / key).read_bytes().split(b"\n\n", 1)[1])
        assert wire["inputs"]["policy_text"] == by_id[job["case"]]["policy_text"]
        assert [answer["id"] for answer in wire["answers"]] == list(job["members"])
        assert all("method" not in answer and "slot" not in answer for answer in wire["answers"])
        body = b'{"supported":"yes","adequate":"yes","reason":"Original source controls."}'
        if job["judge"] == 2:
            body = b'{"supported":"no","adequate":"yes","reason":"Missing condition."}'
        raw = b"\n".join(
            b"CASE "
            + anon.encode()
            + b" "
            + (b"{broken" if slot.startswith("r2-formal-") and job["judge"] == 2 else body)
            for anon, slot in job["members"].items()
        )
        run._collect("assessment", key, fixture_reply=raw)
    result = run.conclude(annotation)
    assert result["planned_generation_slots"] == 32
    assert result["scored_groups"]["r1-formal"]["counts"] == {
        "TP": 1,
        "TN": 1,
        "FP": 1,
        "FN": 0,
        "ABSTAIN": 2,
        "FAILURE": 3,
    }
    assert result["formal_vs_direct"]["1"]["correct_gain"] == 1
    assert result["source"]["usable_judgments"] == 17
    assert result["scored_groups"]["r1-formal"]["source"]["supported"] == {"disagreement": 3}
    assert result["scored_groups"]["r2-formal"]["source"]["supported"] == {"missing_or_unusable": 3}
    assert result["costs"]["observed_tokens"] == 0
    assert result["decision"] == "CLOSED_NO_GAIN"
    (root / "attempts" / "r1-formal-malformed" / "first.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="First attempt bytes changed"):
        run.frozen_generation()


def test_native_collection_and_budget_admission_with_authored_journals(tmp_path):
    root = tmp_path / "run"
    row = public_rows()[0]
    pin = comparison._prepare([row], root, "0" * 64, fixture=False)
    run = comparison.Run(root, pin)
    key, next_key, *_ = run.generation["order"]
    with pytest.raises(ValueError, match="BLOCKED_BUDGET"):
        run.claim("generation", key)

    windows = []
    for role in ("coordination", "testing"):
        journal = tmp_path / (role + ".jsonl")
        write_journal(journal, role, 50)
        windows.append({"journal": str(journal), "name": role, "session": role, "role": role})
    allowance = {
        "cap_tokens": 900,
        "request_reserve_tokens": 100,
        "overhead_reserve_tokens": 300,
        "authority": "authored exercise",
        "windows": windows,
    }
    with pytest.raises(ValueError, match="reservation of 900"):
        run.authorize(allowance | {"cap_tokens": 899})
    run.authorize(allowance)
    claim = run.claim("generation", key)
    with pytest.raises(ValueError, match="in-flight"):
        run.claim("generation", next_key)
    manifest = json.loads(Path(claim["manifest"]).read_bytes())
    chunks = [Path(chunk["path"]).read_text() for chunk in manifest["chunks"]]
    raw = encoded(formula(row))
    journal = tmp_path / "worker.jsonl"
    write_journal(journal, "worker", 75, chunks, raw.decode(), chunks_per_call=2)
    lines = [json.loads(line) for line in journal.read_bytes().splitlines()]
    lines[1]["payload"]["effort"] = "low"
    lines[-1]["timestamp"] = datetime.now(UTC).isoformat()

    def save(records):
        journal.write_bytes(b"\n".join(encoded(record) for record in records) + b"\n")

    save(lines[:-1])
    with pytest.raises(ValueError, match="still open"):
        run._collect("generation", key, journal=journal, session="worker")
    assert not (root / "attempts" / key / "native.jsonl").exists()
    save(lines)
    captured = run._collect("generation", key, journal=journal, session="worker")
    assert captured["observed_tokens"] == 75
    assert captured["request_count"] == 1
    assert captured["failure"] is None
    assert (root / "attempts" / key / "first.bin").read_bytes() == raw
    assert run._costs()["tokens_by_role"] == {"generation": 75, "coordination": 50, "testing": 50}

    run.claim("generation", next_key)
    run._collect("generation", next_key, failure="missing_response")
    with pytest.raises(ValueError, match="BLOCKED_BUDGET"):
        run.claim("generation", run.generation["order"][2])
