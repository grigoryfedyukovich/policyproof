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
PROFILE = "commitment-repair-034-v36"


def test_registered_overlay_preserves_v35_and_lists_both_semantic_dependencies():
    previous = profiles.profile_info("commitment-repair-034-v35", repo_root=ROOT)
    assert (
        previous["inventory_sha256"]
        == "7632b8336a2872e1cc7ec2e3f97ef25c6d1881ea8a4c15d8738b7dbd1c955cb1"
    )
    current = profiles.profile_info(PROFILE, repo_root=ROOT)
    old = {row["path"]: row for row in previous["files"]}
    new = {row["path"]: row for row in current["files"]}
    added = {"bench/commitment_repair_v36_semantics.py", "bench/commitment_repair_v36.py"}
    assert set(new) - set(old) == added
    assert all(new[name] == value for name, value in old.items())

    manifest_path = ROOT / "profiles/additions/commitment-repair-v36-manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    archive_path = ROOT / "profiles/additions/commitment-repair-v36.zip"
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest["archive_sha256"]
    assert {row["path"] for row in manifest["files"]} == added
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == added
        for name in archive.namelist():
            assert archive.read(name) == (ROOT / name).read_bytes()
            assert archive.getinfo(name).external_attr >> 16 == 0o100644


def test_pinned_v36_initial_and_bound_repair_from_foreign_directory(tmp_path):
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
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v36.py")]

    def run(*args):
        completed = subprocess.run(
            [*command, *map(str, args)], cwd=foreign, env=env, capture_output=True, text=True
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    job = tmp_path / "initial"
    run(
        "prepare",
        "--initial",
        "--public",
        public,
        "--target",
        target,
        "--out",
        job,
        "--development",
        "--requested-model",
        "synthetic-no-model-call",
    )
    identity = run("identity")
    args_path = tmp_path / "args.json"
    args_path.write_text(json.dumps(dict(model="synthetic-no-model-call")))
    ledger = evaluation.DispatchLedger(tmp_path / "dispatch")
    ledger.create(
        [dict(tag="initial", request=job / "request.json", args=args_path)],
        identity,
        diagnostic=True,
    )
    ledger.reserve("initial", identity)
    raw = new_fixture.proposal()
    initial = {k: raw[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    initial.update(action="initial", declarations=fixture.parent()["declarations"])
    initial["declarations"] = [
        *initial["declarations"],
        dict(
            symbol_id="unused_days",
            sort="Int",
            role="fact",
            description="Unreported irrelevant days.",
        ),
    ]
    initial["uncertainties"] = [
        dict(
            kind="primitive_fact",
            uncertainty_id="unused_days",
            affected_symbol_ids=["unused_days"],
            issue="No value is supplied.",
            missingness="not_supplied",
        )
    ]
    (job / "response.json").write_text(json.dumps(initial))
    ledger.finish("initial", job / "response.json")
    first = run("collect", "--out", job)
    assert ledger.verify_collection("initial", first)
    assert ledger.complete()["evaluation_complete"]
    assert first["answer"] == "yes", first
    assert first["uncertainty_receipts"][0]["domain_kind"] == "full_declared_sort"
    assert run("collect", "--out", job) == first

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
        job,
        "--certificate",
        job / "certificate.json",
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
    assert second["answer"] == "yes", second
    assert second["answer_origin"] == "parent_preserved"
    assert second["candidate"] == first["candidate"]
    assert profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)["verified"]
