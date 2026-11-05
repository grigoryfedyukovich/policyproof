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
PROFILE = "commitment-repair-034-v37"


def test_registered_authoring_overlay_preserves_v36_and_adds_only_v37_wrapper():
    previous = profiles.profile_info("commitment-repair-034-v36", repo_root=ROOT)
    assert (
        previous["inventory_sha256"]
        == "f58eb1afe5bd516d9d0ba598a2837133351c3a6d63016cc2aa7bb2579f569a8f"
    )
    current = profiles.profile_info(PROFILE, repo_root=ROOT)
    old = {row["path"]: row for row in previous["files"]}
    new = {row["path"]: row for row in current["files"]}
    added = {"bench/commitment_repair_v37.py"}
    assert set(new) - set(old) == added
    assert all(new[name] == value for name, value in old.items())

    manifest_path = ROOT / "profiles/additions/commitment-repair-v37-manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    archive_path = ROOT / "profiles/additions/commitment-repair-v37.zip"
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest["archive_sha256"]
    assert {row["path"] for row in manifest["files"]} == added
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == added
        assert (
            archive.read("bench/commitment_repair_v37.py")
            == (ROOT / "bench/commitment_repair_v37.py").read_bytes()
        )


def test_pinned_v37_initial_and_repair_requests_from_foreign_directory(tmp_path):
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
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v37.py")]

    def run(*args):
        completed = subprocess.run(
            [*command, *map(str, args)], cwd=foreign, env=env, capture_output=True, text=True
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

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
    initial_request = json.loads((initial_job / "request.json").read_bytes())
    assert initial_request["kind"] == "initial"
    assert "observed events from policy conclusions" in initial_request["prompt"]
    assert "authoring_view" not in initial_request["payload"]
    assert "symbol_roles" not in initial_request["payload"]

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
    assert first["answer"] == "yes", first
    assert ledger.verify_collection("initial", first)

    parent = tmp_path / "parent.json"
    parent.write_text(json.dumps(first["candidate"]))
    repair_job = tmp_path / "repair"
    run(
        "prepare",
        "--public",
        public,
        "--parent",
        parent,
        "--target",
        target,
        "--initial-job",
        initial_job,
        "--certificate",
        initial_job / "certificate.json",
        "--out",
        repair_job,
        "--development",
        "--requested-model",
        "synthetic-no-model-call",
    )
    repair_request = json.loads((repair_job / "request.json").read_bytes())
    assert repair_request["kind"] == "repair"
    assert "authoring_view" in repair_request["payload"]
    assert repair_request["payload"]["symbol_roles"]
    assert "For repair, authoring_view" in repair_request["prompt"]

    (repair_job / "response.json").write_text(
        json.dumps(dict(action="retain", certificate_sha256=first["certificate"]["sha256"]))
    )
    second = run("collect", "--out", repair_job)
    assert second["answer"] == "yes", second
    assert second["answer_origin"] == "parent_preserved"
    assert profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)["verified"]
