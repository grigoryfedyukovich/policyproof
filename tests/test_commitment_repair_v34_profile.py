import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import test_commitment_repair as fixture
import test_commitment_repair_v33 as new_fixture

from bench import policyproof_profiles as profiles
from bench import repair_evaluation_v2 as evaluation

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "commitment-repair-034-v34"


def test_registered_overlay_is_exact_code_only_and_old_inventory_is_unchanged():
    previous = profiles.profile_info("commitment-repair-034-v33", repo_root=ROOT)
    assert (
        previous["inventory_sha256"]
        == "1e8ad082d7069bb09931c0e815d91bffa8e9b5112eb088e93a318285cb1e8ed2"
    )
    current = profiles.profile_info(PROFILE, repo_root=ROOT)
    old = {r["path"]: r for r in previous["files"]}
    new = {r["path"]: r for r in current["files"]}
    assert set(new) - set(old) == {
        "bench/commitment_repair_v34.py",
        "bench/repair_evaluation_v2.py",
    }
    assert all(new[name] == value for name, value in old.items())
    manifest_path = ROOT / "profiles/additions/commitment-repair-v34-manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    archive_path = ROOT / "profiles/additions/commitment-repair-v34.zip"
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest["archive_sha256"]
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == set(new) - set(old)
        for name in archive.namelist():
            assert archive.read(name) == (ROOT / name).read_bytes()
            assert archive.getinfo(name).external_attr >> 16 == 0o100644


def test_pinned_initial_and_repair_round_trip_from_foreign_directory(tmp_path):
    runtime = tmp_path / "runtime"
    profiles.materialize(PROFILE, runtime, repo_root=ROOT)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    public, target = tmp_path / "public.json", tmp_path / "target.json"
    public.write_text(json.dumps(fixture.PUBLIC))
    target.write_text(json.dumps(new_fixture.sealed()))
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v34.py")]

    def run(*args):
        result = subprocess.run(
            [*command, *map(str, args)], cwd=foreign, env=env, capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    initial_job = tmp_path / "initial"
    run(
        "prepare",
        "--initial",
        "--public",
        public,
        "--target",
        target,
        "--out",
        initial_job,
        "--development",
        "--requested-model",
        "synthetic-no-model-call",
    )
    identity = run("identity")
    args_path = tmp_path / "args.json"
    args_path.write_text(json.dumps(dict(model="synthetic-no-model-call")))
    ledger = evaluation.DispatchLedger(tmp_path / "dispatch")
    ledger.create(
        [dict(tag="initial", request=initial_job / "request.json", args=args_path)],
        identity,
        diagnostic=True,
    )
    ledger.reserve("initial", identity)
    raw = new_fixture.proposal()
    initial = {k: raw[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    initial.update(action="initial", declarations=fixture.parent()["declarations"])
    (initial_job / "response.json").write_text(json.dumps(initial))
    ledger.finish("initial", initial_job / "response.json")
    first = run("collect", "--out", initial_job)
    assert ledger.verify_collection("initial", first)
    assert ledger.complete()["diagnostic"]
    assert first["answer"] == "yes", first
    assert run("collect", "--out", initial_job) == first
    parent = tmp_path / "parent.json"
    parent.write_text(json.dumps(first["candidate"]))
    cert = initial_job / "certificate.json"
    repair_job = tmp_path / "repair"
    run(
        "prepare",
        "--public",
        public,
        "--parent",
        parent,
        "--target",
        target,
        "--certificate",
        cert,
        "--out",
        repair_job,
        "--development",
        "--requested-model",
        "synthetic-no-model-call",
    )
    (repair_job / "response.json").write_text(
        json.dumps(dict(action="retain", certificate_sha256=first["certificate"]["sha256"]))
    )
    second = run("collect", "--out", repair_job)
    assert second["answer_origin"] == "parent_preserved" and second["answer"] == "yes"
    assert second["candidate"] == first["candidate"]
    assert profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)["verified"]
