"""Real-native offline campaign lifecycle and first-response integrity boundaries."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from bench import fresh_grounded_campaign as campaign

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def public_rows():
    return [
        {
            "id": item,
            "policy_text": "Registered people may enter.",
            "scenario": "I am registered.",
            "question": "May I enter?",
            "candidates": [],
        }
        for item in ("case_a", "case_b")
    ]


def ref(symbol):
    return {"op": "ref", "symbol_id": symbol}


def formula(public, interpretation="The registered person's permission to enter."):
    def citation(key):
        text = public[key]
        return {"start": 0, "end": len(text), "quote": text}

    return {
        "declarations": [
            {
                "symbol_id": "registered",
                "sort": "Bool",
                "role": "fact",
                "description": "The person is registered",
            },
            {
                "symbol_id": "enter",
                "sort": "Bool",
                "role": "decision",
                "description": "The person may enter",
            },
        ],
        "rules": [
            {
                "rule_id": "grant",
                "assertion": {
                    "op": "implies",
                    "antecedent": ref("registered"),
                    "consequent": ref("enter"),
                },
                "evidence": [citation("policy_text")],
            }
        ],
        "premise": ref("registered"),
        "query": ref("enter"),
        "outputs": ["enter"],
        "premise_evidence": [citation("scenario")],
        "question_evidence": [citation("question")],
        "interpretation": interpretation,
        "uncertainties": [],
    }


def submit(out, issued, task_id, response):
    task = issued["tasks"][task_id]
    path = out / task["response_path"]
    write_json(
        path,
        {
            "request_sha256": task["request_sha256"],
            "provider": "deterministic-test-fixture",
            "model": "not-a-model",
            "settings": "synthetic fixture; no LLM invoked",
            "response": response,
        },
    )
    return path


def fill_stage(out, issued):
    number = issued["stage"]
    for task_id, task in issued["tasks"].items():
        frame = json.loads((out / task["request_path"]).read_bytes())
        payload = frame["payload"]
        if (number, task["item"]) in {(0, "case_b"), (2, "case_b")}:
            value = {"deliberately_invalid_schema": True}
        elif number < 2:
            value = formula(payload, "Initial formula" if number == 0 else "Calibrated formula")
        else:
            value = {
                "parent_pool_sha256": payload["parent_pool_sha256"],
                "updates": [
                    {
                        "candidate_id": candidate["candidate_id"],
                        "candidate_sha256": hashlib.sha256(
                            campaign._canonical(candidate["formula"])
                        ).hexdigest(),
                        "action": "retain",
                        "reason": "The source grant and scenario registration still support these exact formulas.",
                        "observations": None,
                    }
                    for candidate in payload["candidates"]
                ],
                "explanation": "Retain the source-grounded hypotheses without changing observations.",
            }
        submit(out, issued, task_id, value)


def assert_rehashed_forgery_cannot_seed_grounding(source, destination):
    """Simulate forged historical outcome plus updated hash-only bookkeeping."""
    shutil.copytree(source, destination)
    freeze = destination / "runs/initial/decision-freeze.json"
    value = json.loads(freeze.read_bytes())
    assert value["items"][0]["answer"] == "yes"
    value["items"][0]["answer"] = "no"
    freeze.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    closure_path = destination / "stages/stage-0-initial/closed.json"
    closure = json.loads(closure_path.read_bytes())
    changed_hash = hashlib.sha256(freeze.read_bytes()).hexdigest()
    closure["freeze_sha256"] = changed_hash
    closure["sealed_files"]["runs/initial/decision-freeze.json"] = changed_hash
    closure_path.write_text(json.dumps(closure, indent=2) + "\n", encoding="utf-8")
    next_export = destination / "stages/stage-1-calibration/export.json"
    value = json.loads(next_export.read_bytes())
    value["predecessors"]["0"] = hashlib.sha256(closure_path.read_bytes()).hexdigest()
    next_export.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    next_closure = destination / "stages/stage-1-calibration/closed.json"
    value = json.loads(next_closure.read_bytes())
    value["sealed_files"]["stages/stage-1-calibration/export.json"] = hashlib.sha256(
        next_export.read_bytes()
    ).hexdigest()
    next_closure.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    assert len(campaign._verify(destination, ROOT)[2]) == 2
    with pytest.raises(ValueError, match="replay failed"):
        campaign.export(destination, repo_root=ROOT)
    assert not (destination / "runs/grounded").exists()


def test_real_native_four_stage_campaign_preserves_actual_history_and_invalid_firsts(tmp_path):
    inputs, out = tmp_path / "public.json", tmp_path / "campaign"
    write_json(inputs, public_rows())
    initial = campaign.initialize(inputs, out, repo_root=ROOT)
    assert not initial["initial_generation_completed"] and initial["refinements_completed"] == 0
    registration = (out / "registration.json").read_bytes()
    snapshots = []
    for number in range(4):
        if number == 2:
            assert_rehashed_forgery_cannot_seed_grounding(out, tmp_path / "forged")
        issued = campaign.export(out, repo_root=ROOT)
        assert issued["stage"] == number and len(issued["tasks"]) == 2
        first_pack = (out / issued["issued_path"]).read_bytes()
        assert campaign.export(out, repo_root=ROOT) == issued
        assert (out / issued["issued_path"]).read_bytes() == first_pack
        with pytest.raises(ValueError, match="All issued tasks must return"):
            campaign.collect(out, repo_root=ROOT)
        fill_stage(out, issued)
        closed = campaign.collect(out, repo_root=ROOT)
        assert closed["stage"] == number and closed["responses"] == 2
        assert closed["rejected_responses"] == (1 if number in (0, 2) else 0)
        freeze = out / closed["freeze_path"]
        native_state = out / "stages" / campaign._stage_name(number) / "native-state.json"
        assert (
            native_state.read_bytes()
            == (campaign._run_path(out, number) / "state.json").read_bytes()
        )
        snapshots.append((freeze, freeze.read_bytes()))
        with zipfile.ZipFile(out / issued["issued_path"]) as original:
            returned = out / "stages" / campaign._stage_name(number) / "returned.zip"
            with zipfile.ZipFile(returned) as reply:
                assert original.namelist() == reply.namelist()
                for name in original.namelist():
                    if not name.endswith("/response.json"):
                        assert original.read(name) == reply.read(name)
        assert all(path.read_bytes() == expected for path, expected in snapshots)
        assert (out / "registration.json").read_bytes() == registration
    status = campaign.status(out, repo_root=ROOT)
    assert status["complete"] and status["initial_generation_completed"]
    assert status["refinements_completed"] == 3
    assert sum(row["responses"] for row in status["closed_stages"]) == 8
    assert sum(row["rejected_responses"] for row in status["closed_stages"]) == 2
    for number in (0, 1):
        report = out / "audits" / f"stage-{number}-solver-first-replay.json"
        assert json.loads(report.read_bytes())["verified"] is True
    state = json.loads((out / "runs/grounded/state.json").read_bytes())
    assert [entry["stage"] for entry in state["history"]] == [0, 1, 2, 3]
    for number in (0, 1):
        imported = out / "runs/grounded" / state["history"][number]["path"]
        assert imported.read_bytes() == snapshots[number][1]
    pool_inputs = json.loads((out / "inputs/grounding.json").read_bytes())
    assert [len(row["candidates"]) for row in pool_inputs] == [2, 1]
    assert (
        len({candidate["candidate_id"] for row in pool_inputs for candidate in row["candidates"]})
        == 3
    )
    invalid = out / "jobs/stage-0-initial/i_case_b-sat-calibration-0/response.json"
    assert json.loads(invalid.read_bytes())["response"] == {"deliberately_invalid_schema": True}
    assert (
        json.loads((out / "runs/initial/state.json").read_bytes())["tasks"][
            "i_case_b-sat-calibration-0"
        ]["status"]
        == "REJECTED"
    )
    with pytest.raises(ValueError, match="already exists"):
        campaign.initialize(inputs, out, repo_root=ROOT)
    with pytest.raises(ValueError, match="already completed"):
        campaign.collect(out, repo_root=ROOT)
    with pytest.raises(ValueError, match="completed its registered"):
        campaign.export(out, repo_root=ROOT)
    original_first = invalid.read_bytes()
    invalid.write_bytes(original_first + b" ")
    with pytest.raises(ValueError, match="Registered campaign bytes changed"):
        campaign.status(out, repo_root=ROOT)
    # Return only this deliberately tampered synthetic fixture to its original bytes.
    invalid.write_bytes(original_first)
    assert campaign.status(out, repo_root=ROOT)["complete"]


@pytest.mark.parametrize("change", ["duplicate", "labels", "seed", "invalid_id"])
def test_invalid_cohort_is_rejected_before_creating_campaign(tmp_path, change):
    rows = public_rows()
    if change == "duplicate":
        rows[1]["id"] = rows[0]["id"]
    elif change == "labels":
        rows[0]["answers"] = [["yes", []]]
    elif change == "seed":
        rows[0]["candidates"] = [{"candidate_id": "old", "formula": {}}]
    else:
        rows[0]["id"] = "../outside"
    inputs, out = tmp_path / "public.json", tmp_path / "campaign"
    write_json(inputs, rows)
    with pytest.raises(ValueError):
        campaign.initialize(inputs, out, repo_root=ROOT)
    assert not out.exists()


def test_invalid_transport_first_bytes_are_retained_and_cannot_be_replaced(tmp_path):
    inputs, out = tmp_path / "public.json", tmp_path / "campaign"
    write_json(inputs, public_rows()[:1])
    campaign.initialize(inputs, out, repo_root=ROOT)
    issued = campaign.export(out, repo_root=ROOT)
    task_id, task = next(iter(issued["tasks"].items()))
    response = out / task["response_path"]
    raw = b'{"response": unfinished first bytes'
    response.write_bytes(raw)
    with pytest.raises(ValueError, match="transport errors retained"):
        campaign.collect(out, repo_root=ROOT)
    retained = out / "stages/stage-0-initial/first-responses" / (task_id + ".json")
    assert retained.read_bytes() == raw
    with zipfile.ZipFile(out / "stages/stage-0-initial/returned.zip") as returned:
        assert returned.read(f"tasks/{task_id}/response.json") == raw
    assert campaign.status(out, repo_root=ROOT)["pending"]["transport_errors"]
    response.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Registered campaign bytes changed"):
        campaign.collect(out, repo_root=ROOT)


def test_pool_parameter_keeps_all_distinct_formulas_or_latest_without_mutating_sources(monkeypatch):
    def candidate(name, formula, stage):
        return {"candidate_id": name, "formula": formula, "origin": {"records": [{"stage": stage}]}}

    inputs = {
        0: {
            "different": [candidate("old", {"value": 1}, 0)],
            "equal": [candidate("first", {"value": 3}, 0)],
        },
        1: {
            "different": [candidate("new", {"value": 2}, 1)],
            "equal": [candidate("second", {"value": 3}, 1)],
        },
    }
    before = copy.deepcopy(inputs)
    monkeypatch.setattr(campaign, "_formula_candidates", lambda out, stage: inputs[stage])
    all_candidates = campaign._pool(Path("unused"), "all")
    latest = campaign._pool(Path("unused"), "latest")
    assert [value["candidate_id"] for value in all_candidates["different"]] == ["old", "new"]
    assert [value["candidate_id"] for value in latest["different"]] == ["new"]
    assert len(all_candidates["equal"]) == 1
    assert all_candidates["equal"][0]["origin"]["records"] == [{"stage": 0}, {"stage": 1}]
    assert latest["equal"][0]["candidate_id"] == "second"
    assert inputs == before


def test_no_active_hypotheses_stop_without_a_fabricated_round_or_new_requests(tmp_path):
    inputs, out = tmp_path / "public.json", tmp_path / "campaign"
    write_json(inputs, public_rows()[:1])
    campaign.initialize(inputs, out, repo_root=ROOT)
    for _number in (0, 1):
        issued = campaign.export(out, repo_root=ROOT)
        for task_id in issued["tasks"]:
            submit(out, issued, task_id, {"invalid_formula": True})
        assert campaign.collect(out, repo_root=ROOT)["rejected_responses"] == 1
    stopped = campaign.export(out, repo_root=ROOT)
    assert stopped == {"stopped": True, "reason": "no-active-hypotheses", "last_completed_stage": 1}
    progress = campaign.status(out, repo_root=ROOT)
    assert progress["initial_generation_completed"] and progress["refinements_completed"] == 1
    assert not progress["complete"]
    assert progress["pending"] is None
    assert not (out / "stages/stage-2-grounded/issued.zip").exists()
    assert not (out / "runs/grounded/stages/stage-2.json").exists()
    assert sum(row["responses"] for row in progress["closed_stages"]) == 2
