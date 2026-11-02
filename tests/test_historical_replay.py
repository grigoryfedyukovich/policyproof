"""End-to-end replay checks using the actual historical controller and solver."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import py_compile
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(
        "_replay_test_" + name, ROOT / "bench" / (name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


replayer = load_script("historical_replay")

BUILD_RUN = r"""
import hashlib, json, sys, zipfile
from pathlib import Path
runtime, directory = map(Path, sys.argv[1:])
sys.path[:0] = [str(runtime / 'backend'), str(runtime / 'bench')]
import proof_refinement_measurement as workflow

def ref(name):
    return {'op': 'ref', 'symbol_id': name}

public = dict(policy_text='Employees may act.', question='May I act?',
              scenario='I am employed.')
formula = {
    'declarations': [
        {'symbol_id': 'employee', 'sort': 'Bool', 'role': 'fact',
         'description': 'Is employed'},
        {'symbol_id': 'right', 'sort': 'Bool', 'role': 'decision',
         'description': 'Has permission'},
        {'symbol_id': 'story', 'sort': 'Bool', 'role': 'fact',
         'description': 'A sentence was reported'},
    ],
    'rules': [{'rule_id': 'grant', 'assertion': {
        'op': 'implies', 'antecedent': ref('employee'), 'consequent': ref('right')}}],
    'premise': ref('story'), 'query': ref('right'), 'outputs': ['right'],
}
rows = [{'id': name, **public, 'candidates': [
    {'candidate_id': 'source', 'formula': formula, 'active': True}
]} for name in ('case', 'bad_reply')]
directory.mkdir()
source = directory / 'inputs.json'
source.write_text(json.dumps(rows))
history = []
for number in (0, 1):
    path = directory / ('prior-' + str(number) + '.json')
    path.write_text(json.dumps({'items': [
        {'id': row['id'], 'status': 'OPEN', 'answer': 'abstain'} for row in rows
    ]}))
    history.append({'stage': number, 'label': 'Check ' + str(number),
                    'new_replies': 0 if number == 0 else len(rows),
                    'source_path': str(path),
                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
history_path = directory / 'history.json'
history_path.write_text(json.dumps(history))
run = directory / 'run'
workflow.prepare(source, history_path, run, max_rounds=3)
for number in (2, 3):
    pack = directory / ('issued-' + str(number) + '.zip')
    workflow.export_pack(run, pack)
    state, inputs, pool = workflow.load(run)
    with zipfile.ZipFile(pack) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(members['manifest.json'])
    for task_id, task in manifest['tasks'].items():
        item = task['item']
        active = [candidate for candidate in pool[item] if candidate.get('active', True)]
        updates = []
        for candidate in active:
            updates.append({
                'candidate_id': candidate['candidate_id'],
                'candidate_sha256': workflow.fingerprint(candidate['formula']),
                'action': 'retain', 'reason': 'Ground the actual policy predicate',
                'observations': [{
                    'assertion': ref('employee'),
                    'evidence': [{'start': 0, 'end': 14, 'quote': 'I am employed.'}],
                    'interpretation': 'The scenario reports employment',
                }] if number == 2 else [],
            })
        raw = {'parent_pool_sha256': workflow.fingerprint(pool),
               'updates': updates, 'explanation': 'Bounded fixture refinement'}
        if number == 3 and item == 'bad_reply':
            raw = {}  # An invalid first reply remains rejected; no repair or replacement.
        name = f'tasks/{task_id}/response.json'
        envelope = json.loads(members[name])
        envelope.update(provider='deterministic test fixture', model='fixture',
                        settings='no model call', response=raw)
        members[name] = json.dumps(envelope).encode()
    returned = directory / ('returned-' + str(number) + '.zip')
    with zipfile.ZipFile(returned, 'x', zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    workflow.import_pack(run, returned)
    workflow.advance(run)
workflow.verify(run)
print(json.dumps(workflow.status(run)))
"""


@pytest.fixture(scope="module")
def complete_fixture(tmp_path_factory):
    directory = tmp_path_factory.mktemp("actual-grounded-runtime")
    profiles = load_script("policyproof_profiles")
    runtime = directory / "runtime"
    profiles.materialize("grounded-034", runtime, repo_root=ROOT)
    built = directory / "fixture"
    process = subprocess.run(
        [sys.executable, "-B", "-c", BUILD_RUN, str(runtime), str(built)],
        capture_output=True,
        text=True,
        check=False,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["round_completed"] == 3
    return runtime, built / "run"


@pytest.fixture
def checkpoint(complete_fixture, tmp_path):
    runtime, source = complete_fixture
    run = tmp_path / "run"
    shutil.copytree(source, run)
    return runtime, run


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def rehash_history(run, path):
    state = read(run / "state.json")
    for entry in state["history"]:
        if entry["path"] == path:
            entry["sha256"] = hashlib.sha256((run / path).read_bytes()).hexdigest()
    write(run / "state.json", state)


def native_verify(runtime, run):
    process = subprocess.run(
        [
            sys.executable, "-B", str(runtime / "bench/proof_refinement_measurement.py"),
            "--action", "verify", "--out", str(run),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    assert process.returncode == 0, process.stderr


def test_full_two_round_reexecution_is_read_only_and_keeps_invalid_first_reply(
    checkpoint, tmp_path
):
    runtime, run = checkpoint
    before = (replayer._inventory(runtime), replayer._inventory(run))
    report = tmp_path / "replayed.json"
    result = replayer.run_replay(runtime, run, report)
    assert result["verified"] and result["source_and_checkpoint_unchanged"]
    assert result["cohort_items"] == 2
    assert result["completed_refinement_round"] == 3
    assert result["grounding_rounds_reexecuted"] == 2
    assert result["first_responses_reexecuted"] == 4
    assert len(result["imported_history"]) == 2
    assert all("generation not replayed" in row["verification"] for row in result["imported_history"])
    assert result["rounds"][0]["answers"] == {"yes": 2}
    assert result["rounds"][1]["answers"] == {"yes": 1, "abstain": 1}
    assert result["rounds"][1]["accepted_replies"] == 1
    assert result["rounds"][1]["rejected_replies"] == 1
    assert result["normalizations"] == []
    assert not result["annotations_read"]
    assert read(run / "receipts/i_bad_reply-ground-r3.json")["response"] == {}
    assert before == (replayer._inventory(runtime), replayer._inventory(run))
    assert read(report) == result


def test_forged_outcome_is_rejected_even_after_its_freeze_hash_is_repaired(checkpoint, tmp_path):
    runtime, run = checkpoint
    path = "stages/stage-3.json"
    frozen = read(run / path)
    frozen["items"][0]["answer"] = "no"
    write(run / path, frozen)
    rehash_history(run, path)
    native_verify(runtime, run)  # Legacy integrity validation alone accepts this rehashed result.
    report = tmp_path / "must-not-exist.json"
    with pytest.raises(replayer.ReplayError, match="frozen results differs"):
        replayer.run_replay(runtime, run, report)
    assert not report.exists()


def test_forged_pool_is_rejected_even_after_all_recorded_pool_hashes_are_repaired(
    checkpoint, tmp_path
):
    runtime, run = checkpoint
    state = read(run / "state.json")
    pool = read(run / state["pool"])
    pool["case"][0]["origin"] = "unrecorded change"
    write(run / state["pool"], pool)
    state["pool_sha256"] = fingerprint(pool)
    write(run / "state.json", state)
    freeze_path = "stages/stage-3.json"
    frozen = read(run / freeze_path)
    frozen["pool_sha256"] = fingerprint(pool)
    write(run / freeze_path, frozen)
    rehash_history(run, freeze_path)
    native_verify(runtime, run)
    with pytest.raises(replayer.ReplayError, match="Round 3 pool differs"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_canonical_reply_cache_tampering_is_rejected(checkpoint, tmp_path):
    runtime, run = checkpoint
    path = run / "validated/i_case-ground-r2.json"
    value = read(path)
    value["explanation"] = "A substituted canonical reply"
    write(path, value)
    with pytest.raises(replayer.ReplayError, match="Canonical reply changed"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_evaluator_is_not_opened_before_independent_recomputation(checkpoint, tmp_path):
    runtime, run = checkpoint
    path = "stages/stage-3.json"
    frozen = read(run / path)
    frozen["items"][0]["answer"] = "no"
    write(run / path, frozen)
    rehash_history(run, path)
    with pytest.raises(replayer.ReplayError, match="frozen results differs"):
        replayer.run_replay(
            runtime, run, tmp_path / "must-not-exist.json",
            annotations=tmp_path / "nonexistent-annotations.json",
        )


def test_optional_scores_follow_successful_replay_and_reports_cannot_be_overwritten(
    checkpoint, tmp_path
):
    runtime, run = checkpoint
    annotations = tmp_path / "annotations.json"
    write(annotations, {item: {"answers": [["yes", []]]} for item in ("case", "bad_reply")})
    report = tmp_path / "scored.json"
    result = replayer.run_replay(runtime, run, report, annotations=annotations)
    final = result["scores"]["stages"][-1]["unconditional"]
    assert result["annotations_read"] is True
    assert final["counts"]["TP"] == 1 and final["counts"]["ABSTAIN"] == 1
    before = report.read_bytes()
    with pytest.raises(replayer.ReplayError, match="already exists"):
        replayer.run_replay(runtime, run, report, annotations=annotations)
    assert report.read_bytes() == before


def test_report_cannot_be_written_into_checkpoint(checkpoint):
    runtime, run = checkpoint
    with pytest.raises(replayer.ReplayError, match="outside"):
        replayer.run_replay(runtime, run, run / "report.json")


def test_valid_but_substituted_controller_bytecode_is_not_executed(checkpoint, tmp_path):
    original_runtime, run = checkpoint
    runtime = tmp_path / "runtime-with-cache"
    shutil.copytree(original_runtime, runtime)
    source = runtime / "bench/proof_refinement_measurement.py"
    cached = source.parent / "__pycache__" / (
        source.stem + "." + sys.implementation.cache_tag + ".pyc"
    )
    cached.parent.mkdir(exist_ok=True)
    replacement = tmp_path / "replacement.py"
    replacement.write_text("raise RuntimeError('substituted historical bytecode executed')\n")
    py_compile.compile(str(replacement), cfile=str(cached), doraise=True)
    data = cached.read_bytes()
    stat = source.stat()
    cached.write_bytes(
        data[:8] + struct.pack("<II", int(stat.st_mtime) & 0xFFFFFFFF, stat.st_size) + data[16:]
    )
    unisolated = subprocess.run(
        [
            sys.executable, "-B", "-c",
            "import sys; sys.path[:0] = sys.argv[1:]; import proof_refinement_measurement",
            str(runtime / "backend"), str(runtime / "bench"),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    assert unisolated.returncode != 0
    assert "substituted historical bytecode executed" in unisolated.stderr
    before = replayer._inventory(runtime)
    result = replayer.run_replay(runtime, run, tmp_path / "ignored-cache.json")
    assert result["verified"]
    assert result["bytecode_policy"] == "empty isolated cache prefix; bytecode writes disabled"
    assert before == replayer._inventory(runtime)
