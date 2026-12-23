"""Behavioral and provenance boundaries of additive historical profile selection."""

import hashlib
import json
import os
import py_compile
import subprocess
import sys
import warnings
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "bench"))
import policyproof_profiles as profiles  # noqa: E402


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def mini_repo(tmp_path, *, destination="bench/probe.py", source="bench/probe.py"):
    """A real subprocess with distinct stdout/stderr and nonzero exit semantics."""
    root = tmp_path / "source"
    root.mkdir()
    data = (
        b"import json, os, sys\n"
        b"print(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd()}))\n"
        b"print('native stderr', file=sys.stderr)\n"
        b"raise SystemExit(7)\n"
    )
    script = root / "bench/probe.py"
    script.parent.mkdir()
    script.write_bytes(data)
    manifest = {
        "format": profiles.INVENTORY_FORMAT,
        "label": "fixture",
        "archive_sha256": "a" * 64,
        "files": [{"path": destination, "source": source, "sha256": digest(data), "size": len(data)}],
    }
    manifest_path = root / "profiles/base.json"
    write_json(manifest_path, manifest)
    definition = {
        "description": "Subprocess boundary fixture",
        "lineage": "test-fixture",
        "overlays": [],
        "default_command": "controller",
        "commands": {"controller": destination},
    }
    registry = {
        "format": profiles.REGISTRY_FORMAT,
        "base_manifest": "base",
        "source_manifests": {
            "base": {
                "path": "profiles/base.json",
                "sha256": digest(manifest_path.read_bytes()),
                "archive_sha256": "a" * 64,
            }
        },
        "profiles": {"fixture": definition, "different": definition},
    }
    write_json(root / "profiles/registry.json", registry)
    return root


@pytest.mark.parametrize(
    "profile_id",
    [
        "legacy-arc-033",
        "solver-first-033",
        "grounded-034",
        "shared-program-composite-038",
        "signed-target-composite-039",
    ],
)
def test_real_profiles_keep_every_base_path_and_refactored_arc(tmp_path, profile_id):
    runtime = tmp_path / "runtime"
    created = profiles.materialize(profile_id, runtime, repo_root=REPO)
    verified = profiles.verify_runtime(profile_id, runtime, repo_root=REPO)
    base = json.loads((REPO / "profiles/base-stage2-manifest.json").read_bytes())
    expected_paths = {entry["path"] for entry in base["files"]}
    assert len(expected_paths) == 641
    assert all((runtime / path).is_file() for path in expected_paths)
    assert verified["inventory_sha256"] == created["inventory_sha256"]
    for entry in base["files"]:
        if entry["path"] == "bench/arc_bench.py" or entry["path"].startswith("bench/arcbench/"):
            assert digest((runtime / entry["path"]).read_bytes()) == entry["sha256"]
    if "composite" in profile_id:
        assert verified["lineage"] == "composition-not-complete-historical-release"


@pytest.mark.parametrize("bad", ["../escape.py", "/tmp/escape.py", "a/../escape.py", "a\\b.py", "."])
@pytest.mark.parametrize("field", ["source", "destination"])
def test_inventory_path_traversal_is_rejected_before_materializing(tmp_path, bad, field):
    root = mini_repo(tmp_path, **{field: bad})
    runtime = tmp_path / "runtime"
    with pytest.raises(profiles.ProfileError, match="Unsafe registered relative path"):
        profiles.materialize("fixture", runtime, repo_root=root)
    assert not runtime.exists()


def test_source_symlink_and_destination_parent_symlink_are_rejected(tmp_path):
    root = mini_repo(tmp_path)
    source = root / "bench/probe.py"
    saved = tmp_path / "original.py"
    saved.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(saved)
    with pytest.raises(profiles.ProfileError, match="Symlink"):
        profiles.materialize("fixture", tmp_path / "first-runtime", repo_root=root)
    source.unlink()
    source.write_bytes(saved.read_bytes())
    target_parent = tmp_path / "target"
    target_parent.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(target_parent, target_is_directory=True)
    with pytest.raises(profiles.ProfileError, match="Symlink"):
        profiles.materialize("fixture", link / "runtime", repo_root=root)
    assert not (target_parent / "runtime").exists()


def test_source_or_manifest_changes_are_rejected_before_destination_creation(tmp_path):
    root = mini_repo(tmp_path)
    script = root / "bench/probe.py"
    original = script.read_bytes()
    script.write_bytes(original + b"# changed\n")
    with pytest.raises(profiles.ProfileError, match="Registered source bytes changed"):
        profiles.materialize("fixture", tmp_path / "first", repo_root=root)
    assert not (tmp_path / "first").exists()
    script.write_bytes(original)
    manifest = root / "profiles/base.json"
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    with pytest.raises(profiles.ProfileError, match="Source manifest hash changed"):
        profiles.materialize("fixture", tmp_path / "second", repo_root=root)
    assert not (tmp_path / "second").exists()


def retired_fixture(tmp_path, *, archived=b"original log\n", member=None):
    root = mini_repo(tmp_path)
    name = "docs/refactor-validation/old.log"
    manifest_path = root / "profiles/base.json"
    manifest = json.loads(manifest_path.read_bytes())
    original = b"original log\n"
    manifest["files"].append(
        {"path": name, "source": name, "sha256": digest(original), "size": len(original)}
    )
    write_json(manifest_path, manifest)
    registry_path = root / "profiles/registry.json"
    registry = json.loads(registry_path.read_bytes())
    registry["source_manifests"]["base"]["sha256"] = digest(manifest_path.read_bytes())
    write_json(registry_path, registry)
    archive = root / profiles.RETIRED_BASE_ARCHIVE
    archive.parent.mkdir(parents=True)
    with zipfile.ZipFile(archive, "w") as saved:
        saved.writestr(member or name, archived)
    return root, name


def test_retired_diagnostics_restore_exact_bytes_without_live_logs(tmp_path):
    root, name = retired_fixture(tmp_path)
    before = profiles.profile_info("fixture", repo_root=root)["inventory_sha256"]
    live = root / name
    live.parent.mkdir(parents=True)
    live.write_text("Current documentation does not change historical source.\n")
    runtime = tmp_path / "runtime"
    made = profiles.materialize("fixture", runtime, repo_root=root)
    assert made["inventory_sha256"] == before
    assert (runtime / name).read_bytes() == b"original log\n"
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]


def test_corrupt_retired_diagnostic_fails_before_writing_runtime(tmp_path):
    root, _ = retired_fixture(tmp_path, archived=b"modified log\n")
    with pytest.raises(profiles.ProfileError, match="Retired artifact bytes changed"):
        profiles.materialize("fixture", tmp_path / "runtime", repo_root=root)
    assert not (tmp_path / "runtime").exists()


@pytest.mark.parametrize("member", ["../escape.log", "backend/app/override.py"])
def test_retired_archive_cannot_add_paths_or_override_executable_source(tmp_path, member):
    root, _ = retired_fixture(tmp_path, member=member)
    with pytest.raises(profiles.ProfileError):
        profiles.materialize("fixture", tmp_path / "runtime", repo_root=root)
    assert not (tmp_path / "runtime").exists()


def test_retired_archive_rejects_symlink_members(tmp_path):
    member = zipfile.ZipInfo("docs/refactor-validation/old.log")
    member.external_attr = 0o120777 << 16
    root, _ = retired_fixture(tmp_path, member=member)
    with pytest.raises(profiles.ProfileError, match="Symlink"):
        profiles.materialize("fixture", tmp_path / "runtime", repo_root=root)
    assert not (tmp_path / "runtime").exists()


def test_retired_arc_split_tooling_preserves_historical_bytes_without_weakening_runtime_sources(tmp_path):
    root = mini_repo(tmp_path)
    name = "tools/arcbench_split/split_cli.py"
    historical = b"EXPECTED_MAIN_AST_SHA256 = 'old'\n"
    live = b"EXPECTED_MAIN_AST_SHA256 = 'current'\n"
    manifest_path = root / "profiles/base.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["files"].append(
        {"path": name, "source": name, "sha256": digest(historical), "size": len(historical)}
    )
    write_json(manifest_path, manifest)
    registry_path = root / "profiles/registry.json"
    registry = json.loads(registry_path.read_bytes())
    registry["source_manifests"]["base"]["sha256"] = digest(manifest_path.read_bytes())
    write_json(registry_path, registry)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(live)
    archive = root / profiles.RETIRED_BASE_TOOLING_ARCHIVE
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as saved:
        saved.writestr(name, historical)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    assert (runtime / name).read_bytes() == historical
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]
    probe = root / "bench/probe.py"
    probe.write_bytes(probe.read_bytes() + b"# tampered\n")
    with pytest.raises(profiles.ProfileError, match="Registered source bytes changed"):
        profiles.materialize("fixture", tmp_path / "tampered", repo_root=root)


ROOT_METADATA = {
    "CHANGELOG.md": b"historical changelog\n",
    "README.md": b"historical readme\n",
    "pyproject.toml": b"[project]\nname = \"historical\"\n",
}


def retired_metadata_fixture(tmp_path, members=None):
    root = mini_repo(tmp_path)
    manifest_path = root / "profiles/base.json"
    manifest = json.loads(manifest_path.read_bytes())
    for name, data in ROOT_METADATA.items():
        manifest["files"].append(
            {"path": name, "source": name, "sha256": digest(data), "size": len(data)}
        )
        (root / name).write_bytes(b"live development bytes for " + name.encode() + b"\n")
    write_json(manifest_path, manifest)
    registry_path = root / "profiles/registry.json"
    registry = json.loads(registry_path.read_bytes())
    registry["source_manifests"]["base"]["sha256"] = digest(manifest_path.read_bytes())
    write_json(registry_path, registry)
    archive = root / profiles.RETIRED_BASE_METADATA_ARCHIVE
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as saved:
        for member, data in (members if members is not None else ROOT_METADATA.items()):
            saved.writestr(member, data)
    return root


def test_retired_root_metadata_materializes_exact_pinned_bytes(tmp_path):
    root = retired_metadata_fixture(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    for name, data in ROOT_METADATA.items():
        assert (runtime / name).read_bytes() == data
        assert (root / name).read_bytes() != data
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]


@pytest.mark.parametrize("kind", ["extra", "duplicate", "symlink"])
def test_retired_root_metadata_archive_fails_closed_on_member_shape(tmp_path, kind):
    members = list(ROOT_METADATA.items())
    if kind == "extra":
        members.append(("docs/unexpected.md", b"extra"))
    elif kind == "duplicate":
        members.append(("README.md", ROOT_METADATA["README.md"]))
    else:
        link = zipfile.ZipInfo("README.md")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        members = [(name, data) for name, data in members if name != "README.md"]
        members.append((link, ROOT_METADATA["README.md"]))
    root = retired_metadata_fixture(tmp_path, members)
    with pytest.raises(profiles.ProfileError):
        profiles.materialize("fixture", tmp_path / "runtime", repo_root=root)
    assert not (tmp_path / "runtime").exists()


RELEASE_SOURCE = "backend/app/translation/sat_diagnostics.py"
RELEASE_HISTORICAL_BYTES = b"WITNESS_PROTOCOL = 'historical'\n"


def retired_release_fixture(tmp_path):
    root = mini_repo(tmp_path)
    manifest_path = root / "profiles/base.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["files"].append(
        {
            "path": RELEASE_SOURCE,
            "source": RELEASE_SOURCE,
            "sha256": digest(RELEASE_HISTORICAL_BYTES),
            "size": len(RELEASE_HISTORICAL_BYTES),
        }
    )
    write_json(manifest_path, manifest)
    registry_path = root / "profiles/registry.json"
    registry = json.loads(registry_path.read_bytes())
    registry["source_manifests"]["base"]["sha256"] = digest(manifest_path.read_bytes())
    write_json(registry_path, registry)
    archive = root / profiles.RETIRED_BASE_RELEASE_ARCHIVE
    archive.parent.mkdir(parents=True)
    return root, archive


@pytest.mark.parametrize("live_exists", [True, False])
def test_retired_release_source_replays_with_newer_or_missing_live_bytes(tmp_path, live_exists):
    root, archive = retired_release_fixture(tmp_path)
    live = root / RELEASE_SOURCE
    live.parent.mkdir(parents=True)
    if live_exists:
        live.write_bytes(b"WITNESS_PROTOCOL = 'live'\n")
    with pytest.raises(profiles.ProfileError, match="Registered source"):
        profiles.profile_info("fixture", repo_root=root)
    with zipfile.ZipFile(archive, "w") as saved:
        saved.writestr(RELEASE_SOURCE, RELEASE_HISTORICAL_BYTES)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    assert (runtime / RELEASE_SOURCE).read_bytes() == RELEASE_HISTORICAL_BYTES
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]
    if live_exists:
        assert live.read_bytes() == b"WITNESS_PROTOCOL = 'live'\n"
    else:
        assert not live.exists()


@pytest.mark.parametrize("kind", ["missing", "hash", "extra", "duplicate", "damaged", "symlink"])
def test_retired_release_archive_rejects_invalid_members(tmp_path, kind):
    root, archive = retired_release_fixture(tmp_path)
    members = [(RELEASE_SOURCE, RELEASE_HISTORICAL_BYTES)]
    if kind == "missing":
        members = []
    elif kind == "hash":
        members = [(RELEASE_SOURCE, b"X" * len(RELEASE_HISTORICAL_BYTES))]
    elif kind == "extra":
        members.append(("backend/app/unregistered.py", b"x = 1\n"))
    elif kind == "duplicate":
        members *= 2
    elif kind == "symlink":
        link = zipfile.ZipInfo(RELEASE_SOURCE)
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        members = [(link, b"target")]
    if kind == "damaged":
        archive.write_bytes(b"not a zip file")
    else:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:")
            with zipfile.ZipFile(archive, "w") as saved:
                for name, data in members:
                    saved.writestr(name, data)
    runtime = tmp_path / "runtime"
    with pytest.raises(profiles.ProfileError):
        profiles.materialize("fixture", runtime, repo_root=root)
    assert not runtime.exists()


def test_runtime_changes_cannot_be_hidden_by_editing_its_manifest(tmp_path):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    script = runtime / "bench/probe.py"
    script.write_bytes(script.read_bytes() + b"# changed\n")
    with pytest.raises(profiles.ProfileError, match="Registered runtime bytes changed"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)
    manifest_path = runtime / profiles.RUNTIME_MANIFEST
    manifest = json.loads(manifest_path.read_bytes())
    manifest["files"][0]["sha256"] = digest(script.read_bytes())
    manifest["files"][0]["size"] = script.stat().st_size
    write_json(manifest_path, manifest)
    with pytest.raises(profiles.ProfileError, match="Runtime profile or registered source inventory differs"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)


def test_profile_mixing_and_existing_destinations_are_rejected(tmp_path):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    with pytest.raises(profiles.ProfileError, match="Runtime profile"):
        profiles.verify_runtime("different", runtime, repo_root=root)
    before = (runtime / profiles.RUNTIME_MANIFEST).read_bytes()
    with pytest.raises(profiles.ProfileError, match="already exists"):
        profiles.materialize("different", runtime, repo_root=root)
    assert (runtime / profiles.RUNTIME_MANIFEST).read_bytes() == before


@pytest.mark.parametrize("relative", ["backend/app/injected.py", "backend/z3.py", "bench/injected.py", "json.py"])
def test_unregistered_runtime_python_is_rejected_but_normal_outputs_are_allowed(tmp_path, relative):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    write_json(runtime / "results/case/result.json", {"answer": "abstain"})
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]
    added = runtime / relative
    added.parent.mkdir(parents=True, exist_ok=True)
    added.write_text("# unexpected executable code\n")
    with pytest.raises(profiles.ProfileError, match="Unregistered Python source"):
        profiles.verify_runtime("fixture", runtime, repo_root=root)


def test_native_arguments_streams_exit_code_and_execution_receipt(tmp_path, capfd):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    receipt = tmp_path / "receipt.json"
    arguments = ["--example", "value with spaces", "--", "literal;$(not-a-shell)"]
    code = profiles.run_profile("fixture", runtime, arguments, receipt=receipt, repo_root=root)
    captured = capfd.readouterr()
    assert code == 7
    assert json.loads(captured.out) == {"argv": arguments, "cwd": str(runtime)}
    assert captured.err == "native stderr\n"
    saved = json.loads(receipt.read_bytes())
    assert saved["returncode"] == 7
    assert saved["argv"][:3] == [sys.executable, "-B", "-X"]
    assert saved["argv"][3].startswith("pycache_prefix=")
    assert saved["argv"][4:] == [str(runtime / "bench/probe.py"), *arguments]
    assert saved["profile_id"] == "fixture" and saved["verified"] is True
    before = receipt.read_bytes()
    with pytest.raises(FileExistsError):
        profiles.run_profile("fixture", runtime, [], receipt=receipt, repo_root=root)
    assert receipt.read_bytes() == before
    assert capfd.readouterr() == ("", "")


def fingerprints(root):
    script = (
        "import json,sys; from pathlib import Path; r=Path(sys.argv[1]); "
        "sys.path[:0]=[str(r/'backend'),str(r/'bench')]; "
        "import direct_measurement as d, solver_first_measurement as s; "
        "print(json.dumps({'direct':d.code_fingerprint(),'solver':s.code_fingerprint()}))"
    )
    completed = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, check=True)
    return json.loads(completed.stdout)


@pytest.mark.parametrize("destination", ["source", "runtime"])
def test_receipt_cannot_inject_files_into_a_verified_source_tree(tmp_path, destination, capfd):
    root = mini_repo(tmp_path)
    runtime = tmp_path / "runtime"
    profiles.materialize("fixture", runtime, repo_root=root)
    parent = root if destination == "source" else runtime
    receipt = parent / "backend/app/unregistered.py"
    with pytest.raises(profiles.ProfileError, match="outside the source checkout and runtime"):
        profiles.run_profile("fixture", runtime, [], receipt=receipt, repo_root=root)
    assert not receipt.exists()
    assert capfd.readouterr() == ("", "")
    assert profiles.verify_runtime("fixture", runtime, repo_root=root)["verified"]


def test_legacy_fingerprints_and_native_cli_behavior_are_preserved(tmp_path):
    runtime = tmp_path / "legacy"
    profiles.materialize("legacy-arc-033", runtime, repo_root=REPO)
    # The live checkout can contain later backend modules that are deliberately
    # absent from this historical runtime. Its oracle is the pinned inventory.
    inventory = {
        entry["path"]: entry["sha256"]
        for entry in profiles.profile_info("legacy-arc-033", repo_root=REPO)["files"]
    }
    backend = {name for name in inventory if name.startswith("backend/app/") and name.endswith(".py")}
    expected = {}
    for method, scripts in {
        "direct": {"bench/direct_measurement.py"},
        "solver": {
            "bench/solver_first_measurement.py",
            "bench/solver_first_score.py",
            "bench/direct_measurement.py",
        },
    }.items():
        registered = {name: inventory[name] for name in backend | scripts}
        expected[method] = digest(
            json.dumps(registered, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        )
    assert fingerprints(runtime) == expected
    dispatcher = REPO / "bench/policyproof_profiles.py"
    for native_args in (["--help"], ["--unknown-native-option"]):
        direct = subprocess.run(
            [sys.executable, str(runtime / "bench/arc_bench.py"), *native_args],
            cwd=runtime,
            capture_output=True,
        )
        wrapped = subprocess.run(
            [sys.executable, str(dispatcher), "run", "legacy-arc-033", "--runtime", str(runtime), "--", *native_args],
            cwd=tmp_path,
            capture_output=True,
        )
        assert (wrapped.returncode, wrapped.stdout, wrapped.stderr) == (
            direct.returncode,
            direct.stdout,
            direct.stderr,
        )


def test_execution_ignores_tampered_but_timestamp_valid_bytecode(tmp_path):
    runtime = tmp_path / "legacy"
    profiles.materialize("legacy-arc-033", runtime, repo_root=REPO)
    source = runtime / "backend/app/__init__.py"
    old_stat = source.stat()
    bad = tmp_path / "bad.py"
    code = b"raise RuntimeError('unverified bytecode was used')\n"
    assert len(code) <= old_stat.st_size
    bad.write_bytes(code + b" " * (old_stat.st_size - len(code)))
    os.utime(bad, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
    cache = source.parent / "__pycache__" / ("__init__." + sys.implementation.cache_tag + ".pyc")
    cache.parent.mkdir()
    py_compile.compile(str(bad), cfile=str(cache), dfile=str(source), doraise=True)
    unprotected = subprocess.run(
        [sys.executable, str(runtime / "bench/arc_bench.py"), "--help"],
        cwd=runtime,
        capture_output=True,
    )
    assert unprotected.returncode != 0 and b"unverified bytecode was used" in unprotected.stderr
    protected = subprocess.run(
        [sys.executable, str(REPO / "bench/policyproof_profiles.py"), "run", "legacy-arc-033", "--runtime", str(runtime), "--", "--help"],
        cwd=tmp_path,
        capture_output=True,
    )
    assert protected.returncode == 0, protected.stderr.decode()
    assert b"Run one ConditionalQA item" in protected.stdout
