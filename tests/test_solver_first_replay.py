"""Native solver replay detects forged caches/results without changing originals."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import py_compile
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(
        "_solver_replay_test_" + name, ROOT / "bench" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


replayer = load_script("solver_first_replay")

BUILD_RUN = r"""
import json, sys, zipfile
from pathlib import Path
runtime, directory = map(Path, sys.argv[1:])
sys.path[:0] = [str(runtime / 'backend'), str(runtime / 'bench')]
import solver_first_measurement as workflow
directory.mkdir()
public = dict(policy_text='Employees may act.', question='May I act?', scenario='I am employed.')
inputs = directory / 'inputs.json'
inputs.write_text(json.dumps([{'id': item, **public, 'candidates': []} for item in ('case', 'bad_reply')]))
run = directory / 'run'
workflow.prepare(inputs, run)
issued = directory / 'issued.zip'
workflow.export_pack(run, issued, scope='all')
with zipfile.ZipFile(issued) as z:
    members = {name: z.read(name) for name in z.namelist()}
formula = {
    'declarations': [
        {'symbol_id': 'employee', 'description': 'Is employed', 'role': 'fact'},
        {'symbol_id': 'right', 'description': 'Has permission to act', 'role': 'decision'},
    ],
    'rules': [{'rule_id': 'grant', 'assertion': {'op': 'implies',
              'antecedent': {'op': 'ref', 'symbol_id': 'employee'},
              'consequent': {'op': 'ref', 'symbol_id': 'right'}},
              'evidence': [{'start': 0, 'end': 18, 'quote': public['policy_text']}]}],
    'premise': {'op': 'ref', 'symbol_id': 'employee'},
    'query': {'op': 'ref', 'symbol_id': 'right'},
    'premise_evidence': [{'start': 0, 'end': 14, 'quote': public['scenario']}],
    'question_evidence': [{'start': 0, 'end': 10, 'quote': public['question']}],
    'interpretation': 'Employment entails the permission asked about.',
}
for tid, task in json.loads(members['manifest.json'])['tasks'].items():
    name = f'tasks/{tid}/response.json'
    envelope = json.loads(members[name])
    envelope.update(provider='deterministic test fixture', model='fixture', settings='no model call',
                    response=formula if task['item'] == 'case' else {})
    members[name] = json.dumps(envelope).encode()
returned = directory / 'returned.zip'
with zipfile.ZipFile(returned, 'x', zipfile.ZIP_DEFLATED) as z:
    for name, data in members.items():
        z.writestr(name, data)
workflow.import_pack(run, returned)
workflow.freeze(run)
workflow.freeze(run, snapshot=True)
state, _ = workflow.load(run)
workflow.verify_receipts(run, state)
print(json.dumps(workflow.read(run / 'status.json')))
"""


@pytest.fixture(scope="module")
def complete_fixture(tmp_path_factory):
    directory = tmp_path_factory.mktemp("solver-first-native-runtime")
    runtime = directory / "runtime"
    load_script("policyproof_profiles").materialize("grounded-034", runtime, repo_root=ROOT)
    built = directory / "fixture"
    process = subprocess.run(
        [sys.executable, "-B", "-c", BUILD_RUN, str(runtime), str(built)],
        capture_output=True,
        text=True,
        check=False,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["recorded_first_replies"] == 2
    return runtime, built / "run"


@pytest.fixture
def checkpoint(complete_fixture, tmp_path):
    runtime, original = complete_fixture
    run = tmp_path / "run"
    shutil.copytree(original, run)
    return runtime, run


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def native_verify(runtime, run):
    code = """
import sys
from pathlib import Path
runtime, run = map(Path, sys.argv[1:])
sys.path[:0] = [str(runtime / 'backend'), str(runtime / 'bench')]
import solver_first_measurement as w
s, _ = w.load(run)
w.verify_receipts(run, s)
f = w.read(run / 'decision-freeze.json')
assert f['attempts_sha256'] == w.fingerprint(s['tasks'])
for r in f['items']:
    assert r == w.read(run / 'diagnostics' / (r['id'] + '.json'))
    assert r['status'] == s['items'][r['id']]['status']
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", code, str(runtime), str(run)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_full_native_replay_is_read_only_and_preserves_invalid_first_reply(checkpoint, tmp_path):
    runtime, run = checkpoint
    before = (replayer._inventory(runtime), replayer._inventory(run))
    report = tmp_path / "replay.json"
    result = replayer.run_replay(runtime, run, report)
    assert result["verified"] and result["source_and_checkpoint_unchanged"]
    assert result["cohort_items"] == 2
    assert result["first_responses_reexecuted"] == result["requests_reconstructed"] == 2
    assert result["accepted_replies"] == result["rejected_replies"] == 1
    assert result["answers"] == {"yes": 1, "abstain": 1}
    assert result["statuses"] == {"PROVISIONAL": 1, "ERROR": 1}
    assert result["normalizations"] == []
    assert not result["annotations_read"] and result["model_calls"] == 0
    assert read(run / "receipts/i_bad_reply-sat-calibration-0.json")["response"] == {}
    assert before == (replayer._inventory(runtime), replayer._inventory(run))
    assert read(report) == result


def test_native_snapshot_is_replayed_only_when_explicitly_selected(checkpoint, tmp_path):
    runtime, run = checkpoint
    result = replayer.run_replay(runtime, run, tmp_path / "snapshot.json", snapshot=True)
    assert result["snapshot"] is True and result["verified"] is True


def test_consistently_forged_outcome_cannot_pass_by_rehashing_the_freeze(checkpoint, tmp_path):
    runtime, run = checkpoint
    frozen = read(run / "decision-freeze.json")
    for row in frozen["items"]:
        if row["id"] == "case":
            row["answer"] = "no"
            write(run / "diagnostics/case.json", row)
    write(run / "decision-freeze.json", frozen)
    state = read(run / "state.json")
    state["items"]["case"]["answer"] = "no"
    write(run / "state.json", state)
    native_verify(runtime, run)  # Hash/receipt/cohort checks alone do not recompute an outcome.
    before = replayer._inventory(run)
    with pytest.raises(replayer.ReplayError, match="Recomputed task/item state differs"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")
    assert before == replayer._inventory(run)
    assert not (tmp_path / "must-not-exist.json").exists()


def test_forged_sat_diagnostics_fail_even_when_final_answer_is_unchanged(checkpoint, tmp_path):
    runtime, run = checkpoint
    frozen = read(run / "decision-freeze.json")
    for row in frozen["items"]:
        if row["id"] == "case":
            row["candidates"][0]["global"]["answer"] = "no"
            write(run / "diagnostics/case.json", row)
    write(run / "decision-freeze.json", frozen)
    native_verify(runtime, run)
    with pytest.raises(replayer.ReplayError, match="Recomputed frozen diagnostics differs"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_rehashed_request_must_still_reconstruct_from_native_public_inputs(checkpoint, tmp_path):
    runtime, run = checkpoint
    tid = "i_case-sat-calibration-0"
    state = read(run / "state.json")
    frame = read(run / "requests" / f"{tid}.json")
    frame["prompt"] += "\nUnrecorded prompt instruction."
    frame["request_sha256"] = fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
    write(run / "requests" / f"{tid}.json", frame)
    receipt = read(run / "receipts" / f"{tid}.json")
    receipt["request_sha256"] = frame["request_sha256"]
    write(run / "receipts" / f"{tid}.json", receipt)
    archive_path = run / "returned" / f"{state['tasks'][tid]['archive_sha256']}.zip"
    with zipfile.ZipFile(archive_path) as z:
        members = {name: z.read(name) for name in z.namelist()}
    members[f"tasks/{tid}/request.json"] = json.dumps(frame).encode()
    members[f"tasks/{tid}/response.json"] = json.dumps(receipt).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    (run / "returned" / f"{digest}.zip").write_bytes(data)
    for task in state["tasks"].values():
        task["archive_sha256"] = digest
    state["tasks"][tid]["request_sha256"] = frame["request_sha256"]
    write(run / "state.json", state)
    frozen = read(run / "decision-freeze.json")
    frozen["attempts_sha256"] = fingerprint(state["tasks"])
    write(run / "decision-freeze.json", frozen)
    native_verify(runtime, run)
    with pytest.raises(replayer.ReplayError, match="Reconstructed native request .* differs"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_canonical_first_response_substitution_is_rejected(checkpoint, tmp_path):
    runtime, run = checkpoint
    path = run / "validated/i_case-sat-calibration-0.json"
    canonical = read(path)
    canonical["interpretation"] = "Substituted canonical response"
    write(path, canonical)
    with pytest.raises(replayer.ReplayError, match="Canonical formula differs"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_report_is_exclusive_and_outside_inputs(checkpoint, tmp_path):
    runtime, run = checkpoint
    with pytest.raises(replayer.ReplayError, match="outside"):
        replayer.run_replay(runtime, run, run / "report.json")
    report = tmp_path / "existing.json"
    report.write_text("prior evidence")
    with pytest.raises(replayer.ReplayError, match="already exists"):
        replayer.run_replay(runtime, run, report)
    assert report.read_text() == "prior evidence"


def test_modified_native_source_is_refused(checkpoint, tmp_path):
    original, run = checkpoint
    runtime = tmp_path / "changed-runtime"
    shutil.copytree(original, runtime)
    path = runtime / "bench/solver_first_measurement.py"
    path.write_bytes(path.read_bytes() + b"\n# Unregistered source change\n")
    with pytest.raises(replayer.ReplayError, match="Registered runtime bytes changed"):
        replayer.run_replay(runtime, run, tmp_path / "must-not-exist.json")


def test_poisoned_valid_pyc_is_ignored_without_changing_cache_or_source(checkpoint, tmp_path):
    original, run = checkpoint
    runtime = tmp_path / "cached-runtime"
    shutil.copytree(original, runtime)
    source = runtime / "bench/solver_first_measurement.py"
    cached = source.parent / "__pycache__" / f"{source.stem}.{sys.implementation.cache_tag}.pyc"
    cached.parent.mkdir(exist_ok=True)
    replacement = tmp_path / "replacement.py"
    replacement.write_text("raise RuntimeError('poisoned solver bytecode executed')\n")
    py_compile.compile(str(replacement), cfile=str(cached), doraise=True)
    data, info = cached.read_bytes(), source.stat()
    cached.write_bytes(
        data[:8] + struct.pack("<II", int(info.st_mtime) & 0xFFFFFFFF, info.st_size) + data[16:]
    )
    unisolated = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import sys; sys.path[:0] = sys.argv[1:]; import solver_first_measurement",
            str(runtime / "backend"),
            str(runtime / "bench"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert unisolated.returncode != 0 and "poisoned solver bytecode executed" in unisolated.stderr
    before = replayer._inventory(runtime)
    result = replayer.run_replay(runtime, run, tmp_path / "cache-ignored.json")
    assert (
        result["verified"]
        and result["bytecode_policy"] == "empty isolated cache prefix; bytecode writes disabled"
    )
    assert before == replayer._inventory(runtime)
