import hashlib
import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import test_commitment_repair_v3 as base_fixture
import test_commitment_repair_v32 as fixture

from bench import policyproof_profiles as profiles

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "commitment-repair-034-v32"
SOURCE = "bench/commitment_repair_v32.py"
ARCHIVE = ROOT / "profiles/additions/commitment-repair-v32.zip"
MANIFEST = ROOT / "profiles/additions/commitment-repair-v32-manifest.json"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def test_v32_archive_is_the_exact_code_only_registered_overlay():
    manifest_bytes = MANIFEST.read_bytes()
    manifest = json.loads(manifest_bytes)
    registry = json.loads((ROOT / "profiles/registry.json").read_bytes())
    descriptor = registry["source_manifests"]["commitment-repair-v32"]

    assert descriptor["sha256"] == sha256(manifest_bytes)
    assert (
        descriptor["archive_sha256"] == manifest["archive_sha256"] == sha256(ARCHIVE.read_bytes())
    )
    assert [entry["path"] for entry in manifest["files"]] == [SOURCE]

    source = (ROOT / SOURCE).read_bytes()
    entry = manifest["files"][0]
    assert entry == {
        "path": SOURCE,
        "sha256": sha256(source),
        "size": len(source),
        "source": SOURCE,
    }
    with zipfile.ZipFile(ARCHIVE) as archive:
        assert archive.namelist() == [SOURCE]
        info = archive.getinfo(SOURCE)
        assert not stat.S_ISLNK(info.external_attr >> 16)
        assert stat.S_IMODE(info.external_attr >> 16) == 0o644
        assert info.date_time == (2026, 11, 3, 0, 0, 0)
        assert info.extra == b"" and info.comment == b""
        assert archive.read(SOURCE) == source


def test_v32_is_one_file_beyond_v31_and_old_profile_inventories_are_stable():
    expected = {
        "commitment-repair-034-v1": (
            649,
            "f9a7d41f0302325d4beda719a4f7fec3233b8d6b361c413019f9b54bbc1102b0",
        ),
        "commitment-repair-034-v2": (
            650,
            "0fc3810416d61b7753fc9bb45b1120db43ed9d59ecc763b41f5ed094001e78ce",
        ),
        "commitment-repair-034-v3": (
            651,
            "7496b6d587cf390277010646d453829806ac2b8737824aa810993d0c3795b4fa",
        ),
        "commitment-repair-034-v31": (
            652,
            "6ef7e9c2a8de2f713b6053b3d4fdc1aff773340a7841f15a56f44978ac15189f",
        ),
    }
    for profile_id, (count, inventory) in expected.items():
        info = profiles.profile_info(profile_id, repo_root=ROOT)
        assert len(info["files"]) == count
        assert info["inventory_sha256"] == inventory

    previous = profiles.profile_info("commitment-repair-034-v31", repo_root=ROOT)
    current = profiles.profile_info(PROFILE, repo_root=ROOT)
    old = {entry["path"]: entry for entry in previous["files"]}
    new = {entry["path"]: entry for entry in current["files"]}
    assert len(new) == 653
    assert set(new) - set(old) == {SOURCE}
    assert all(new[path] == entry for path, entry in old.items())


def test_materialized_v32_executes_prepare_collect_from_foreign_directory(tmp_path):
    runtime = tmp_path / "runtime"
    profiles.materialize(PROFILE, runtime, repo_root=ROOT)
    public, parent = base_fixture.paths(tmp_path)
    job = tmp_path / "job"
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    command = [sys.executable, "-B", str((runtime / SOURCE).resolve())]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    subprocess.run(
        [
            *command,
            "prepare",
            "--public",
            str(public.resolve()),
            "--parent",
            str(parent.resolve()),
            "--development",
            "--requested-model",
            "synthetic-no-model-call",
            "--out",
            str(job.resolve()),
        ],
        cwd=foreign,
        env=environment,
        check=True,
        capture_output=True,
    )
    response = json.dumps(fixture.proposal()).encode() + b"\\n"
    (job / "response.json").write_bytes(response)
    subprocess.run(
        [*command, "collect", "--out", str(job.resolve())],
        cwd=foreign,
        env=environment,
        check=True,
        capture_output=True,
    )
    result = json.loads((job / "result.json").read_bytes())
    registration = json.loads((job / "registration.json").read_bytes())
    assert result["applied"] and result["answer"] == "yes"
    assert result["protocol"] == "parent-bound-commitment-repair-v3.2"
    assert result["transport_receipt"]["adapter"] == "single-json-object-literal-backslash-n-v1"
    assert SOURCE in registration["source_identity"]["files"]
    assert registration["robustness_check_budget"] == 64
    assert profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)["verified"]
