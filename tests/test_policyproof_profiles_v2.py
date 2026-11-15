"""Pinned metadata recovery controls; no historical edits or model calls."""

import copy
import hashlib
import importlib.util
import json
import os
import py_compile
import stat
import subprocess
import sys
import warnings
import zipfile
from pathlib import Path

import pytest
import test_policyproof_profiles as previous

from bench import policyproof_profiles as historical
from bench import policyproof_profiles_v2 as profiles

ROOT = Path(__file__).resolve().parents[1]
RECOVERY = "profiles/additions/stage2-changelog-recovery.zip"
REGISTRY = "profiles/registry-v2.json"
ORIGINAL_CHANGELOG = b"Preserved historical project changelog.\n"
LIVE_CHANGELOG = b"Current project changelog remains unchanged.\n"
V37_INVENTORY = "b35fa2a5e4121b5459d4e0c1f0d433c0d10e1281871525513831492e5d1b9cc9"
V38_INVENTORY = "4e12c5a6c1501475e429dfeed2c625b87789877a533141bef943d54b44009529"
V39_ADDED = {
    "bench/commitment_repair_v39.py",
    "bench/commitment_repair_v39_semantics.py",
    "bench/model_job_requests_v2.py",
    "bench/source_fidelity_review.py",
    "bench/source_fidelity_review_v2.py",
    "bench/source_fidelity_review_v3.py",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def repin_parent(root):
    path = root / REGISTRY
    successor = read(path)
    successor["parent_registry"]["sha256"] = sha(root / "profiles/registry.json")
    write_json(path, successor)


def repin_recovery(root):
    path = root / REGISTRY
    successor = read(path)
    successor["base_metadata_recovery"]["sha256"] = sha(root / RECOVERY)
    write_json(path, successor)


def replace_archive(root, members):
    archive = root / RECOVERY
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as saved:
            for member, data in members:
                saved.writestr(member, data)
    repin_recovery(root)


def edit_base(root, change):
    path = root / "profiles/base.json"
    value = read(path)
    change(value)
    write_json(path, value)
    parent_path = root / "profiles/registry.json"
    parent = read(parent_path)
    parent["source_manifests"]["base"]["sha256"] = sha(path)
    write_json(parent_path, parent)
    repin_parent(root)


def mini_repo(tmp_path):
    root = previous.mini_repo(tmp_path)
    base_path = root / "profiles/base.json"
    base = read(base_path)
    base["files"].append(
        dict(
            path="CHANGELOG.md",
            source="CHANGELOG.md",
            sha256=hashlib.sha256(ORIGINAL_CHANGELOG).hexdigest(),
            size=len(ORIGINAL_CHANGELOG),
        )
    )
    write_json(base_path, base)
    parent_path = root / "profiles/registry.json"
    parent = read(parent_path)
    parent["source_manifests"]["base"]["sha256"] = sha(base_path)
    write_json(parent_path, parent)
    (root / "CHANGELOG.md").write_bytes(LIVE_CHANGELOG)
    archive = root / RECOVERY
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as saved:
        saved.writestr("CHANGELOG.md", ORIGINAL_CHANGELOG)
    write_json(
        root / REGISTRY,
        dict(
            format="policyproof-profile-registry-v2",
            parent_registry=dict(path="profiles/registry.json", sha256=sha(parent_path)),
            base_metadata_recovery=dict(path=RECOVERY, sha256=sha(archive)),
            source_manifests={},
            profiles={"successor-fixture": copy.deepcopy(parent["profiles"]["fixture"])},
        ),
    )
    return root


def reject_materialization(root, runtime):
    with pytest.raises(profiles.ProfileError):
        profiles.materialize("fixture", runtime, repo_root=root)
    assert not runtime.exists()


@pytest.fixture(scope="module", autouse=True)
def preserve_python_binary():
    executable = Path(sys.executable).resolve()
    before = (sha(executable), stat.S_IMODE(executable.stat().st_mode))
    yield
    assert (sha(executable), stat.S_IMODE(executable.stat().st_mode)) == before


def test_recovery_materializes_exact_old_metadata_without_rewriting_current_sources(tmp_path):
    root = mini_repo(tmp_path)
    before = {str(p.relative_to(root)): sha(p) for p in root.rglob("*") if p.is_file()}
    with pytest.raises(historical.ProfileError, match="Registered source bytes changed"):
        historical.profile_info("fixture", repo_root=root)
    runtime = tmp_path / "runtime"
    made = profiles.materialize("fixture", runtime, repo_root=root)
    verified = profiles.verify_runtime("fixture", runtime, repo_root=root)
    assert made["inventory_sha256"] == verified["inventory_sha256"]
    assert (runtime / "CHANGELOG.md").read_bytes() == ORIGINAL_CHANGELOG
    assert (root / "CHANGELOG.md").read_bytes() == LIVE_CHANGELOG
    assert before == {str(p.relative_to(root)): sha(p) for p in root.rglob("*") if p.is_file()}
    assert profiles.ProfileError is historical.ProfileError
    assert read(runtime / profiles.RUNTIME_MANIFEST)["format"] == historical.RUNTIME_FORMAT


def test_deleted_live_metadata_can_be_recovered_but_existing_destinations_stay_exclusive(tmp_path):
    root = mini_repo(tmp_path)
    (root / "CHANGELOG.md").unlink()
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    before = sha(runtime / profiles.RUNTIME_MANIFEST)
    with pytest.raises(profiles.ProfileError, match="already exists"):
        profiles.materialize("fixture", runtime, repo_root=root)
    assert sha(runtime / profiles.RUNTIME_MANIFEST) == before
    assert not (root / "CHANGELOG.md").exists()


@pytest.mark.parametrize("change", ["hash", "path", "extra_field", "parent_bytes"])
def test_parent_registry_is_exactly_named_and_pinned(tmp_path, change):
    root = mini_repo(tmp_path)
    path = root / REGISTRY
    value = read(path)
    if change == "hash":
        value["parent_registry"]["sha256"] = "0" * 64
    elif change == "path":
        value["parent_registry"]["path"] = "../registry.json"
    elif change == "extra_field":
        value["parent_registry"]["replacement_allowed"] = True
    else:
        parent = root / "profiles/registry.json"
        parent.write_bytes(parent.read_bytes() + b"\n")
    write_json(path, value)
    reject_materialization(root, tmp_path / "runtime")


def test_parent_registry_is_parsed_from_the_single_captured_pinned_read(tmp_path, monkeypatch):
    root = mini_repo(tmp_path)
    parent_path = root / "profiles/registry.json"
    original = parent_path.read_bytes()
    expected = json.loads(original)
    substituted = copy.deepcopy(expected)
    substituted["profiles"]["fixture"]["description"] = "Different parent after hash verification"
    replacement = json.dumps(substituted).encode()
    read_bytes = Path.read_bytes
    parent_reads = 0

    def replace_after_first_read(path):
        nonlocal parent_reads
        if path == parent_path:
            parent_reads += 1
            return original if parent_reads == 1 else replacement
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", replace_after_first_read)
    merged = profiles._registry(root)
    assert parent_reads == 1
    assert merged["profiles"]["fixture"] == expected["profiles"]["fixture"]
    assert merged["source_manifests"] == expected["source_manifests"]
    assert read_bytes(parent_path) == original


@pytest.mark.parametrize("field", ["profiles", "source_manifests"])
def test_successor_registry_cannot_replace_even_identical_historical_entries(tmp_path, field):
    root = mini_repo(tmp_path)
    parent = read(root / "profiles/registry.json")
    path = root / REGISTRY
    successor = read(path)
    key = "fixture" if field == "profiles" else "base"
    successor[field][key] = parent[field][key]
    write_json(path, successor)
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize("change", ["format", "extra", "missing", "bad_hash", "unsafe_path"])
def test_successor_registry_and_recovery_descriptor_fail_closed(tmp_path, change):
    root = mini_repo(tmp_path)
    path = root / REGISTRY
    value = read(path)
    if change == "format":
        value["format"] = historical.REGISTRY_FORMAT
    elif change == "extra":
        value["base_manifest"] = "weaker-base"
    elif change == "missing":
        del value["base_metadata_recovery"]
    elif change == "bad_hash":
        value["base_metadata_recovery"]["sha256"] = "0" * 64
    else:
        value["base_metadata_recovery"]["path"] = "../recovery.zip"
    write_json(path, value)
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize(
    "members",
    [
        [],
        [("../CHANGELOG.md", ORIGINAL_CHANGELOG)],
        [("/CHANGELOG.md", ORIGINAL_CHANGELOG)],
        [("docs/CHANGELOG.md", ORIGINAL_CHANGELOG)],
        [("bench/probe.py", ORIGINAL_CHANGELOG)],
        [("CHANGELOG.md", ORIGINAL_CHANGELOG), ("extra.txt", b"extra")],
        [("CHANGELOG.md", ORIGINAL_CHANGELOG), ("CHANGELOG.md", ORIGINAL_CHANGELOG)],
    ],
    ids=["missing", "traversal", "absolute", "other_metadata", "code", "extra", "duplicate"],
)
def test_recovery_archive_has_exactly_the_single_allowed_metadata_member(tmp_path, members):
    root = mini_repo(tmp_path)
    replace_archive(root, members)
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize("mode", [0o120777, 0o040755, 0o010644])
def test_recovery_archive_cannot_encode_symlinks_directories_or_special_files(tmp_path, mode):
    root = mini_repo(tmp_path)
    member = zipfile.ZipInfo("CHANGELOG.md")
    member.create_system = 3
    member.external_attr = mode << 16
    replace_archive(root, [(member, ORIGINAL_CHANGELOG)])
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize("change", ["bytes", "size", "crc", "container", "unpinned_container"])
def test_recovery_bytes_size_crc_and_container_hash_are_verified(tmp_path, change):
    root = mini_repo(tmp_path)
    archive = root / RECOVERY
    if change == "bytes":
        replacement = b"X" + ORIGINAL_CHANGELOG[1:]
        replace_archive(root, [("CHANGELOG.md", replacement)])
    elif change == "size":
        replace_archive(root, [("CHANGELOG.md", ORIGINAL_CHANGELOG + b"X")])
    elif change == "crc":
        with zipfile.ZipFile(archive) as saved:
            member = saved.getinfo("CHANGELOG.md")
            offset = member.header_offset + 30 + len(member.filename.encode()) + len(member.extra)
        raw = bytearray(archive.read_bytes())
        raw[offset] ^= 1
        archive.write_bytes(raw)
        repin_recovery(root)
    elif change == "container":
        archive.write_bytes(b"not an archive")
        repin_recovery(root)
    else:
        archive.write_bytes(archive.read_bytes() + b"unpinned")
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize("change", ["missing", "different_destination", "second_destination"])
def test_recovered_metadata_cannot_alias_another_inventory_destination(tmp_path, change):
    root = mini_repo(tmp_path)

    def update(manifest):
        entry = next(v for v in manifest["files"] if v["source"] == "CHANGELOG.md")
        if change == "missing":
            manifest["files"].remove(entry)
        elif change == "different_destination":
            entry["path"] = "bench/recovered_metadata.py"
        else:
            manifest["files"].append(dict(entry, path="docs/another-copy.md"))

    edit_base(root, update)
    reject_materialization(root, tmp_path / "runtime")


@pytest.mark.parametrize("change", ["changed", "deleted"])
def test_metadata_recovery_never_substitutes_or_ignores_registered_executable_source(tmp_path, change):
    root = mini_repo(tmp_path)
    source = root / "bench/probe.py"
    if change == "changed":
        source.write_bytes(source.read_bytes() + b"# unregistered change\n")
    else:
        source.unlink()
    reject_materialization(root, tmp_path / "runtime")


def test_unregistered_live_backend_source_is_excluded_from_isolated_runtime(tmp_path):
    root = mini_repo(tmp_path)
    extra = root / "backend/app/injected.py"
    extra.parent.mkdir(parents=True)
    extra.write_bytes(b"raise RuntimeError('unexpected source')\n")
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    assert not (runtime / "backend/app/injected.py").exists()
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]


def test_current_metadata_symlink_and_recovery_archive_symlink_are_rejected(tmp_path):
    root = mini_repo(tmp_path)
    metadata = root / "CHANGELOG.md"
    external = tmp_path / "external.md"
    external.write_bytes(ORIGINAL_CHANGELOG)
    metadata.unlink()
    metadata.symlink_to(external)
    reject_materialization(root, tmp_path / "metadata-link")
    metadata.unlink()
    metadata.write_bytes(LIVE_CHANGELOG)
    archive = root / RECOVERY
    copy = tmp_path / "external.zip"
    copy.write_bytes(archive.read_bytes())
    archive.unlink()
    archive.symlink_to(copy)
    reject_materialization(root, tmp_path / "archive-link")


@pytest.mark.parametrize(
    "name", ["backend/app/injected.py", "bench/injected.py", "probe.pyc", "json.py"]
)
def test_runtime_extra_executable_files_are_rejected(tmp_path, name):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    result = runtime / "results/case/result.json"
    write_json(result, {"answer": "abstain"})
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]
    added = runtime / name
    added.parent.mkdir(parents=True, exist_ok=True)
    added.write_bytes(b"# unexpected executable\n")
    with pytest.raises(profiles.ProfileError, match="Unregistered Python source"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)


def test_runtime_tampering_cannot_be_laundered_by_rehashing_runtime_metadata(tmp_path):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    script = runtime / "bench/probe.py"
    script.write_bytes(script.read_bytes() + b"# changed\n")
    with pytest.raises(profiles.ProfileError, match="Registered runtime bytes changed"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)
    path = runtime / profiles.RUNTIME_MANIFEST
    manifest = read(path)
    entry = next(v for v in manifest["files"] if v["path"] == "bench/probe.py")
    entry.update(sha256=sha(script), size=script.stat().st_size)
    write_json(path, manifest)
    with pytest.raises(profiles.ProfileError, match="Runtime profile"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)


def test_native_streams_arguments_exit_status_and_exclusive_receipts_are_preserved(tmp_path, capfd):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    receipt = tmp_path / "execution.json"
    arguments = ["--literal", "value with spaces", "$(not-a-shell)"]
    assert profiles.run_profile("fixture", runtime, arguments, receipt=receipt, repo_root=root) == 7
    captured = capfd.readouterr()
    assert json.loads(captured.out) == {"argv": arguments, "cwd": str(runtime)}
    assert captured.err == "native stderr\n"
    before = receipt.read_bytes()
    with pytest.raises(FileExistsError):
        profiles.run_profile("fixture", runtime, [], receipt=receipt, repo_root=root)
    assert receipt.read_bytes() == before
    assert capfd.readouterr() == ("", "")


def test_valid_timestamp_unregistered_bytecode_cannot_replace_verified_source(tmp_path, capfd):
    root = mini_repo(tmp_path)
    entry = root / "bench/probe.py"
    entry.write_bytes(b"import helper\nprint(helper.VALUE)\nraise SystemExit(7)\n")
    helper = root / "bench/helper.py"
    helper.write_bytes(b"VALUE = 'verified helper'\n" + b"# padding\n" * 20)

    def update(manifest):
        current = next(v for v in manifest["files"] if v["path"] == "bench/probe.py")
        current.update(sha256=sha(entry), size=entry.stat().st_size)
        manifest["files"].append(
            dict(
                path="bench/helper.py",
                source="bench/helper.py",
                sha256=sha(helper),
                size=helper.stat().st_size,
            )
        )

    edit_base(root, update)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    source = runtime / "bench/helper.py"
    source_stat = source.stat()
    bad = tmp_path / "bad.py"
    code = b"raise RuntimeError('unregistered cached bytecode executed')\n"
    bad.write_bytes(code + b" " * (source_stat.st_size - len(code)))
    os.utime(bad, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
    cache = Path(importlib.util.cache_from_source(str(source)))
    cache.parent.mkdir()
    py_compile.compile(str(bad), cfile=str(cache), dfile=str(source), doraise=True)
    unprotected = subprocess.run(
        [sys.executable, "-B", str(runtime / "bench/probe.py")], capture_output=True, text=True
    )
    assert (
        unprotected.returncode != 7
        and "unregistered cached bytecode executed" in unprotected.stderr
    )
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]
    assert profiles.run_profile("fixture", runtime, [], repo_root=root) == 7
    captured = capfd.readouterr()
    assert captured.out == "verified helper\n" and captured.err == ""


def test_real_parent_inventory_identities_and_new_profile_dependency_closure():
    old = read(ROOT / "profiles/registry.json")
    successor = read(ROOT / REGISTRY)
    assert successor["parent_registry"]["sha256"] == sha(ROOT / "profiles/registry.json")
    before = {
        name: hashlib.sha256(historical._canonical(value)).hexdigest()
        for name, value in old["profiles"].items()
    }
    merged = {
        entry["profile_id"]: {k: v for k, v in entry.items() if k != "profile_id"}
        for entry in profiles.list_profiles(repo_root=ROOT)
    }
    assert all(
        hashlib.sha256(historical._canonical(merged[name])).hexdigest() == digest
        for name, digest in before.items()
    )
    v37 = profiles.profile_info("commitment-repair-034-v37", repo_root=ROOT)
    v38 = profiles.profile_info("commitment-repair-034-v38", repo_root=ROOT)
    assert v37["inventory_sha256"] == V37_INVENTORY
    assert v38["inventory_sha256"] == V38_INVENTORY
    current = profiles.profile_info("commitment-repair-034-v39", repo_root=ROOT)
    previous_files = {entry["path"]: entry for entry in v38["files"]}
    current_files = {entry["path"]: entry for entry in current["files"]}
    assert set(current_files) - set(previous_files) == V39_ADDED
    assert all(current_files[name] == entry for name, entry in previous_files.items())
    historical_v38 = historical.profile_info("commitment-repair-034-v38", repo_root=ROOT)
    assert historical_v38["inventory_sha256"] == V38_INVENTORY
