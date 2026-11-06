"""Historical overlays recover exact pinned bytes after live development changes."""

import hashlib
import stat
import warnings
import zipfile

import pytest
import test_policyproof_profiles_v2 as fixture

from bench import policyproof_profiles_v2 as profiles

PROFILE = "successor-fixture"
MANIFEST = "profiles/additions/overlay-manifest.json"
ARCHIVE = "profiles/additions/overlay.zip"
SOURCE = "bench/overlay.py"
ORIGINAL = b"VALUE = 'historical'\n"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def repin_overlay(root):
    manifest = fixture.read(root / MANIFEST)
    manifest["archive_sha256"] = fixture.sha(root / ARCHIVE)
    fixture.write_json(root / MANIFEST, manifest)
    registry = fixture.read(root / fixture.REGISTRY)
    registry["source_manifests"]["overlay"] = dict(
        path=MANIFEST,
        sha256=fixture.sha(root / MANIFEST),
        archive_sha256=fixture.sha(root / ARCHIVE),
    )
    fixture.write_json(root / fixture.REGISTRY, registry)


def replace_archive(root, members):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(root / ARCHIVE, "w") as archive:
            for member, data in members:
                archive.writestr(member, data)
    repin_overlay(root)


def source_repo(tmp_path):
    root = fixture.mini_repo(tmp_path)
    (root / SOURCE).write_bytes(ORIGINAL)
    manifest = dict(
        format=profiles.INVENTORY_FORMAT,
        archive_sha256="0" * 64,
        files=[dict(path=SOURCE, source=SOURCE, sha256=digest(ORIGINAL), size=len(ORIGINAL))],
    )
    fixture.write_json(root / MANIFEST, manifest)
    registry = fixture.read(root / fixture.REGISTRY)
    registry["profiles"][PROFILE]["overlays"] = ["overlay"]
    fixture.write_json(root / fixture.REGISTRY, registry)
    replace_archive(root, [(SOURCE, ORIGINAL)])
    return root


def assert_rejected(root, runtime):
    with pytest.raises(profiles.ProfileError):
        profiles.materialize(PROFILE, runtime, repo_root=root)
    assert not runtime.exists()


@pytest.mark.parametrize("live_state", ["changed", "missing"])
def test_exact_archive_bytes_preserve_runtime_inventory_after_live_change(tmp_path, live_state):
    root = source_repo(tmp_path)
    original_inventory = profiles.profile_info(PROFILE, repo_root=root)
    live = root / SOURCE
    if live_state == "changed":
        live.write_bytes(b"VALUE = 'new development'\n")
    else:
        live.unlink()
    before = live.read_bytes() if live.exists() else None
    runtime = tmp_path / "runtime"
    result = profiles.materialize(PROFILE, runtime, repo_root=root)
    assert (runtime / SOURCE).read_bytes() == ORIGINAL
    assert profiles.verify_runtime(PROFILE, runtime, repo_root=root)["verified"]
    assert result["inventory_sha256"] == original_inventory["inventory_sha256"]
    assert (live.read_bytes() if live.exists() else None) == before


def test_matching_live_bytes_do_not_require_an_archive_read(tmp_path):
    root = source_repo(tmp_path)
    (root / ARCHIVE).write_bytes(b"unneeded archive deliberately corrupt")
    runtime = tmp_path / "runtime"
    profiles.materialize(PROFILE, runtime, repo_root=root)
    assert (runtime / SOURCE).read_bytes() == ORIGINAL


def test_unpinned_archive_cannot_supply_changed_live_source(tmp_path):
    root = source_repo(tmp_path)
    (root / SOURCE).write_bytes(b"changed")
    (root / ARCHIVE).write_bytes((root / ARCHIVE).read_bytes() + b"not pinned")
    assert_rejected(root, tmp_path / "runtime")


@pytest.mark.parametrize("replacement", [b"X" * len(ORIGINAL), ORIGINAL + b"X"])
def test_even_repinned_archive_must_match_exact_entry_hash_and_size(tmp_path, replacement):
    root = source_repo(tmp_path)
    (root / SOURCE).write_bytes(b"changed")
    replace_archive(root, [(SOURCE, replacement)])
    assert_rejected(root, tmp_path / "runtime")


@pytest.mark.parametrize(
    "bad_name", ["../bench/overlay.py", "/bench/overlay.py", "bench/./overlay.py"]
)
def test_unsafe_archive_paths_are_rejected_even_when_exact_member_is_present(tmp_path, bad_name):
    root = source_repo(tmp_path)
    (root / SOURCE).unlink()
    replace_archive(root, [(SOURCE, ORIGINAL), (bad_name, ORIGINAL)])
    assert_rejected(root, tmp_path / "runtime")


def test_duplicate_archive_member_is_rejected(tmp_path):
    root = source_repo(tmp_path)
    (root / SOURCE).unlink()
    replace_archive(root, [(SOURCE, ORIGINAL), (SOURCE, ORIGINAL)])
    assert_rejected(root, tmp_path / "runtime")


@pytest.mark.parametrize("mode", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFDIR])
def test_nonregular_overlay_members_are_rejected(tmp_path, mode):
    root = source_repo(tmp_path)
    (root / SOURCE).unlink()
    member = zipfile.ZipInfo(SOURCE)
    member.create_system = 3
    member.external_attr = (mode | 0o644) << 16
    replace_archive(root, [(member, ORIGINAL)])
    assert_rejected(root, tmp_path / "runtime")


@pytest.mark.parametrize("link_target", [SOURCE, ARCHIVE])
def test_live_source_and_archive_symlinks_remain_rejected(tmp_path, link_target):
    root = source_repo(tmp_path)
    original = root / link_target
    copy = root / "copied-bytes"
    copy.write_bytes(original.read_bytes())
    original.unlink()
    original.symlink_to(copy)
    if link_target == ARCHIVE:
        (root / SOURCE).write_bytes(b"changed")
    assert_rejected(root, tmp_path / "runtime")


def test_changed_base_executable_is_not_recovered_from_an_overlay(tmp_path):
    root = source_repo(tmp_path)
    (root / "bench/probe.py").write_bytes(b"changed base executable")
    assert_rejected(root, tmp_path / "runtime")
