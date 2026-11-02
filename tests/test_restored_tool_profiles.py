"""New tools must not change the source identity of an existing profile."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def profiles_module():
    spec = importlib.util.spec_from_file_location(
        "_restored_tool_profiles", ROOT / "bench/policyproof_profiles.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_profile_definitions_and_manifests_are_unchanged():
    previous = json.loads((ROOT / "profiles/history/stage3-registry.json").read_bytes())
    current = json.loads((ROOT / "profiles/registry.json").read_bytes())
    assert current["base_manifest"] == previous["base_manifest"]
    for group in ("profiles", "source_manifests"):
        for key, value in previous[group].items():
            assert current[group][key] == value


def test_tools_profile_adds_files_and_keeps_all_original_runtime_bytes(tmp_path):
    profiles = profiles_module()
    old_runtime, new_runtime = tmp_path / "original", tmp_path / "with-tools"
    profiles.materialize("grounded-034", old_runtime, repo_root=ROOT)
    profiles.materialize("grounded-034-with-tools", new_runtime, repo_root=ROOT)
    original = profiles.profile_info("grounded-034", repo_root=ROOT)
    restored = profiles.profile_info("grounded-034-with-tools", repo_root=ROOT)
    original_files = {row["path"] for row in original["files"]}
    restored_files = {row["path"] for row in restored["files"]}
    assert restored_files - original_files == {
        "bench/summarize_bench_logs.py",
        "bench/make_heldout_split.py",
        "bench/restore_refinement_round.py",
    }
    for name in original_files:
        assert (old_runtime / name).read_bytes() == (new_runtime / name).read_bytes()
    assert profiles.verify_runtime("grounded-034", old_runtime, repo_root=ROOT)["verified"]
    assert profiles.verify_runtime("grounded-034-with-tools", new_runtime, repo_root=ROOT)["verified"]
    for command in ("summarize", "heldout-split", "restore-round", "ordinary", "paired"):
        assert profiles.run_profile(
            "grounded-034-with-tools", new_runtime, ["--help"], command=command, repo_root=ROOT
        ) == 0
