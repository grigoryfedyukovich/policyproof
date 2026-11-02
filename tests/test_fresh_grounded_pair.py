"""Native four-stage parity and controls against unsafe response reuse."""

from __future__ import annotations

import hashlib
import importlib._bootstrap_external
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from bench import fresh_grounded_campaign as campaign
from bench import fresh_grounded_pair as pair
from bench import policyproof_profiles as profiles

ROOT = Path(__file__).resolve().parents[1]


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def _formula(public, stage):
    def ref(symbol):
        return {"op": "ref", "symbol_id": symbol}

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
        "interpretation": f"Synthetic source-grounded interpretation at stage {stage}",
        "uncertainties": [],
    }


def _fill(recorded, issued):
    stage = issued["stage"]
    for task in issued["tasks"].values():
        public = json.loads((recorded / task["request_path"]).read_bytes())["payload"]
        if (stage, task["item"]) in {(0, "case_b"), (2, "case_b")}:
            response = {"invalid_first_fixture": True}
        elif stage < 2:
            response = _formula(public, stage)
        else:
            response = {
                "parent_pool_sha256": public["parent_pool_sha256"],
                "updates": [
                    {
                        "candidate_id": candidate["candidate_id"],
                        "candidate_sha256": hashlib.sha256(
                            pair._canonical(candidate["formula"])
                        ).hexdigest(),
                        "action": "retain",
                        "observations": None,
                        "reason": "The exact grant and observed registration support this unchanged candidate.",
                    }
                    for candidate in public["candidates"]
                ],
                "explanation": "Retain existing source-grounded hypotheses.",
            }
        _write(
            recorded / task["response_path"],
            {
                "request_sha256": task["request_sha256"],
                "provider": "synthetic-test-fixture",
                "model": "no-model-called",
                "settings": "single deterministic fixture",
                "response": response,
            },
        )


@pytest.fixture(scope="module")
def completed(tmp_path_factory):
    base = tmp_path_factory.mktemp("fresh-pair")
    recorded, runtime = base / "recorded", base / "reference-runtime"
    inputs, manifest = base / "public.json", base / "source-manifest.json"
    _write(
        inputs,
        [
            {
                "id": item,
                "policy_text": "Registered people may enter.",
                "scenario": "I am registered.",
                "question": "May I enter?",
                "candidates": [],
            }
            for item in ("case_a", "case_b")
        ],
    )
    campaign.initialize(inputs, recorded, max_rounds=3, repo_root=ROOT)
    for _ in range(4):
        issued = campaign.export(recorded, repo_root=ROOT)
        _fill(recorded, issued)
        campaign.collect(recorded, repo_root=ROOT)
    profiles.materialize("grounded-034", runtime, repo_root=ROOT)
    _write(
        manifest,
        {
            "format": pair.SOURCE_FORMAT,
            "files": pair._inventory(runtime),
            "qualification": "Synthetic reference profile for comparator controls, not an original historical archive",
        },
    )
    # Timestamp-valid stale bytecode must not supersede the verified .py file.
    target = runtime / "bench/solver_first_measurement.py"
    stat = target.stat()
    code = compile("raise RuntimeError('POISONED_CACHED_CODE_EXECUTED')", str(target), "exec")
    bytecode = importlib._bootstrap_external._code_to_timestamp_pyc(
        code, int(stat.st_mtime), stat.st_size
    )
    cached = (
        target.parent
        / "__pycache__"
        / f"solver_first_measurement.{sys.implementation.cache_tag}.pyc"
    )
    cached.parent.mkdir(exist_ok=True)
    cached.write_bytes(bytecode)
    return base, recorded, runtime, manifest


def test_exact_four_stage_native_pair_with_invalid_firsts_and_poisoned_cache(completed):
    base, recorded, runtime, manifest = completed
    out, report = base / "replay", base / "parity.json"
    result = pair.run_pair(recorded, runtime, manifest, out, report, repo_root=ROOT)
    assert result["equivalent"], result["errors"]
    assert result["inputs_unchanged"] and not result["annotations_read"]
    assert result["model_calls"] == 0 and result["diagnostic_normalizations"] == []
    assert result["totals"]["stages_replayed"] == 4
    assert result["totals"]["initial_generations_replayed"] == 1
    assert result["totals"]["refinements_replayed"] == 3
    assert result["totals"]["requests_compared"] == 8
    assert result["totals"]["first_responses_replayed"] == 8
    assert result["totals"]["accepted_responses"] == 6
    assert result["totals"]["rejected_responses"] == 2
    assert [stage["stage"] for stage in result["stages"]] == [0, 1, 2, 3]
    assert len(result["stages"][2]["history_source_path_relocations"]) == 2
    for number in range(4):
        relative = pair._stage_relative(number)
        assert (out / relative / "returned.zip").read_bytes() == (
            recorded / relative / "returned.zip"
        ).read_bytes()
        assert pair._read(out / relative / "native-state.json") == pair._read(
            recorded / relative / "native-state.json"
        )
    state = pair._read(out / "runs/grounded/state.json")
    for number in (0, 1):
        imported = out / "runs/grounded" / state["history"][number]["path"]
        generated = out / pair._run_relative(number) / "decision-freeze.json"
        assert imported.read_bytes() == generated.read_bytes()
    with pytest.raises(pair.PairError, match="already exists"):
        pair.run_pair(recorded, runtime, manifest, out, base / "second.json", repo_root=ROOT)


@pytest.mark.parametrize(
    "changed", ["tasks/i/request.json", "TASK_GUIDE.md", "tasks/i/response.json"]
)
def test_full_issued_frame_and_template_identity_required_before_reuse(tmp_path, changed):
    original = {
        "manifest.json": b'{"protocol":"same-phase"}',
        "TASK_GUIDE.md": b"exact guide",
        "tasks/i/request.json": b'{"phase":"same","payload":{"source":"first"}}',
        "tasks/i/response.json": b'{"response":null}',
    }
    paths = [tmp_path / name for name in ("recorded.zip", "replayed.zip", "returned.zip")]
    for index, path in enumerate(paths):
        with zipfile.ZipFile(path, "x") as archive:
            for name, raw in original.items():
                if index == 1 and name == changed:
                    raw += b" changed"
                if index == 2 and name.endswith("/response.json"):
                    raw = b'{"response":{"first":true}}'
                archive.writestr(name, raw)
    with pytest.raises(pair.PairDifference, match="Issued member"):
        pair.compare_issued(*paths)


def test_equal_answers_with_different_sat_witnesses_fail(tmp_path):
    first = {"answer": "yes", "global": {"witness": {"unknown_fact": False}, "core": ["r1"]}}
    second = {"answer": "yes", "global": {"witness": {"unknown_fact": True}, "core": ["r1"]}}
    with pytest.raises(pair.PairDifference) as error:
        pair._equal(first, second, "Native diagnostics")
    assert "witness.unknown_fact" in error.value.detail["first_difference"]
    second = {"answer": "yes", "global": {"witness": {"unknown_fact": False}, "core": ["r2"]}}
    with pytest.raises(pair.PairDifference) as error:
        pair._equal(first, second, "Native diagnostics")
    assert "core[0]" in error.value.detail["first_difference"]


def test_changed_or_added_original_source_is_rejected_before_replay(completed, tmp_path):
    _, _, runtime, manifest = completed
    copied = tmp_path / "runtime"
    shutil.copytree(runtime, copied)
    source = copied / "bench/solver_first_measurement.py"
    original = source.read_bytes()
    source.write_bytes(original + b"\n# changed\n")
    with pytest.raises(pair.PairError, match="source bytes changed"):
        pair.verify_source(copied, manifest)
    source.write_bytes(original)
    (copied / "backend/app/unregistered.py").write_text("raise RuntimeError('unregistered')\n")
    with pytest.raises(pair.PairError, match="Unregistered source"):
        pair.verify_source(copied, manifest)


def test_reports_and_replays_cannot_overlap_frozen_inputs(completed, tmp_path):
    _, recorded, runtime, manifest = completed
    with pytest.raises(pair.PairError, match="separate"):
        pair.run_pair(recorded, runtime, manifest, recorded / "replay", tmp_path / "report.json")
    with pytest.raises(pair.PairError, match="outside"):
        pair.run_pair(recorded, runtime, manifest, tmp_path / "replay", recorded / "parity.json")


def test_duplicate_or_traversing_pack_members_are_rejected(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "x") as packed:
        packed.writestr("../request.json", b"{}")
    with pytest.raises(pair.PairError, match="Unsafe pack member"):
        pair._zip_members(archive)


def test_no_active_termination_replays_actual_stages_without_inventing_a_round(completed, tmp_path):
    _, _, runtime, manifest = completed
    inputs, recorded = tmp_path / "public.json", tmp_path / "terminal-recorded"
    _write(
        inputs,
        [
            {
                "id": "invalid",
                "policy_text": "Registered people may enter.",
                "scenario": "I am registered.",
                "question": "May I enter?",
                "candidates": [],
            }
        ],
    )
    campaign.initialize(inputs, recorded, max_rounds=3, repo_root=ROOT)
    for number in (0, 1):
        issued = campaign.export(recorded, repo_root=ROOT)
        for task in issued["tasks"].values():
            _write(
                recorded / task["response_path"],
                {
                    "request_sha256": task["request_sha256"],
                    "provider": "synthetic-test-fixture",
                    "model": "no-model-called",
                    "settings": "single deterministic invalid fixture",
                    "response": {"invalid_first_fixture": number},
                },
            )
        campaign.collect(recorded, repo_root=ROOT)
    stopped = campaign.export(recorded, repo_root=ROOT)
    assert stopped["stopped"] and stopped["last_completed_stage"] == 1
    out, report = tmp_path / "terminal-replay", tmp_path / "terminal-parity.json"
    result = pair.run_pair(recorded, runtime, manifest, out, report, repo_root=ROOT)
    assert result["equivalent"], result["errors"]
    assert result["terminal"]["reason"] == "no-active-hypotheses"
    assert result["terminal"]["last_completed_stage"] == 1
    assert result["terminal"]["active_hypotheses"] == 0
    assert result["terminal"]["new_replies"] == 0 and not result["terminal"]["new_stage_freeze"]
    assert result["totals"]["stages_replayed"] == 2
    assert result["totals"]["refinements_replayed"] == 1
    assert result["totals"]["first_responses_replayed"] == 2
    assert result["totals"]["rejected_responses"] == 2
    assert not (out / "runs/grounded/stages/stage-2.json").exists()
    assert not (out / "stages/stage-2-grounded").exists()
    assert result["inputs_unchanged"]
