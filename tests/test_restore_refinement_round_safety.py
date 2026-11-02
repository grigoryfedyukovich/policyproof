"""New recovery implementation: ownership, stale previews and retained evidence."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from bench import restore_refinement_round as recovery


def _bundle(tmp_path: Path) -> tuple[Path, Path]:
    bundle = tmp_path / "work" / "opaque-item"
    originals = bundle / "refinement_history" / "round-0001" / "originals"
    originals.mkdir(parents=True)
    for name in recovery.REQUIRED_FILES:
        (bundle / name).write_text(f"current:{name}")
        (originals / name).write_text(f"original:{name}")
    (bundle / "refine_question.json").write_text("review")
    (bundle / "question.prompt.txt").write_text("new prompt, absent from old generation")
    (bundle / "unrelated.txt").write_text("keep")
    (bundle / recovery.CONTROLLER).write_text('{"budget": 6, "used": 4}')
    return bundle, originals.parent


def _assert_no_backup(bundle: Path) -> None:
    assert not (bundle / "refinement_history" / "recovery-backups").exists()
    assert not (bundle / recovery.LOCK).exists()


def test_latest_round_is_numeric_and_explicit_selection_is_preserved(tmp_path):
    bundle, first = _bundle(tmp_path)
    second = first.with_name("round-0002") / "originals"
    second.mkdir(parents=True)
    for name in recovery.REQUIRED_FILES:
        (second / name).write_text(f"second:{name}")
    assert recovery.build_restore_plan(bundle)["round"] == str(second.parent)
    assert recovery.build_restore_plan(bundle, "round-0001")["round"] == str(first)
    _assert_no_backup(bundle)


def test_foreign_round_is_refused_before_mutation(tmp_path):
    bundle, _ = _bundle(tmp_path / "one")
    _, other_round = _bundle(tmp_path / "two")
    with pytest.raises(ValueError, match="belong to this bundle"):
        recovery.build_restore_plan(bundle, other_round)
    _assert_no_backup(bundle)


def test_incomplete_archive_is_refused_before_mutation(tmp_path):
    bundle, selected = _bundle(tmp_path)
    (selected / "originals" / "question.json").unlink()
    with pytest.raises(ValueError, match="incomplete archived generation"):
        recovery.build_restore_plan(bundle, selected)
    _assert_no_backup(bundle)


@pytest.mark.parametrize("location", ["archive", "preview", "backup_root", "bundle_parent"])
def test_symlinks_are_rejected_before_mutation(tmp_path, location):
    bundle, selected = _bundle(tmp_path / "source")
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "marker"
    marker.write_text("untouched")
    if location == "archive":
        target = selected / "originals" / "scenario.json"
        target.unlink()
        target.symlink_to(marker)
    elif location == "preview":
        preview = bundle / ".refinement_preview"
        preview.mkdir()
        (preview / "unsafe").symlink_to(external, target_is_directory=True)
    elif location == "backup_root":
        (bundle / "refinement_history" / "recovery-backups").symlink_to(
            external, target_is_directory=True
        )
    else:
        alias = tmp_path / "alias"
        alias.symlink_to(bundle.parent, target_is_directory=True)
        bundle = alias / bundle.name
    with pytest.raises(ValueError, match="symlink"):
        recovery.build_restore_plan(bundle)
    assert marker.read_text() == "untouched"
    assert list(external.iterdir()) == [marker]


@pytest.mark.parametrize("change", ["source", "new_review", "new_zip", "controller"])
def test_every_relevant_preview_input_is_bound(tmp_path, change):
    bundle, selected = _bundle(tmp_path)
    plan = recovery.build_restore_plan(bundle)
    if change == "source":
        (selected / "originals" / "scenario.json").write_text("changed source")
    elif change == "new_review":
        (bundle / "refine_car.json").write_text("new review")
    elif change == "new_zip":
        (bundle.parent / f"{bundle.name}_refine_question.zip").write_bytes(b"new zip")
    else:
        (bundle / recovery.CONTROLLER).write_text('{"budget": 6, "used": 5}')
    with pytest.raises(ValueError, match="changed since preview"):
        recovery.apply_restore(plan)
    assert (bundle / "scenario.json").read_text() == "current:scenario.json"
    _assert_no_backup(bundle)


def test_arbitrary_operations_cannot_be_injected_into_a_plan(tmp_path):
    bundle, _ = _bundle(tmp_path)
    plan = recovery.build_restore_plan(bundle)
    plan["restore_files"].append("../../outside")
    with pytest.raises(ValueError, match="changed since preview"):
        recovery.apply_restore(plan)
    _assert_no_backup(bundle)


def test_optional_absence_is_restored_and_controller_and_archive_are_preserved(tmp_path):
    bundle, selected = _bundle(tmp_path)
    archive_before = recovery._inventory(selected)
    controller_before = (bundle / recovery.CONTROLLER).read_bytes()
    (bundle / "core_check.json").write_text("core review")
    (bundle / "consolidated_trust_preview.json").write_text("preview")
    sibling = bundle.parent / f"{bundle.name}_core_check.zip"
    sibling.write_bytes(b"isolated review")
    other = bundle.parent / f"{bundle.name}-other_refine_question.zip"
    other.write_bytes(b"other item")
    backup = recovery.apply_restore(recovery.build_restore_plan(bundle))
    assert (bundle / "question.json").read_text() == "original:question.json"
    assert not (bundle / "question.prompt.txt").exists()
    assert (backup / "live_before_restore" / "question.prompt.txt").read_text().startswith("new prompt")
    assert not (bundle / "core_check.json").exists()
    assert not (bundle / "consolidated_trust_preview.json").exists()
    assert (backup / "top_level_refinement_before_restore" / "core_check.json").read_text() == "core review"
    assert (backup / "sibling_zips_before_restore" / sibling.name).read_bytes() == b"isolated review"
    assert not sibling.exists()
    assert other.read_bytes() == b"other item"
    assert (bundle / "unrelated.txt").read_text() == "keep"
    assert (bundle / recovery.CONTROLLER).read_bytes() == controller_before
    assert recovery._inventory(selected) == archive_before
    assert json.loads((backup / "recovery-status.json").read_text())["status"] == "complete"
    assert not (bundle / recovery.LOCK).exists()


def test_active_controller_lock_refuses_preview(tmp_path):
    bundle, _ = _bundle(tmp_path)
    (bundle / recovery.LOCK).mkdir()
    with pytest.raises(ValueError, match="locked"):
        recovery.build_restore_plan(bundle)
    assert (bundle / recovery.LOCK).is_dir()
    assert not (bundle / "refinement_history" / "recovery-backups").exists()


def test_interrupted_install_keeps_complete_before_state_and_source(tmp_path, monkeypatch):
    bundle, selected = _bundle(tmp_path)
    before = {name: (bundle / name).read_bytes() for name in recovery.REQUIRED_FILES}
    archive_before = recovery._inventory(selected)
    install = recovery._install
    calls = 0

    def interrupt_on_second_file(source, destination):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated interrupted write")
        install(source, destination)

    monkeypatch.setattr(recovery, "_install", interrupt_on_second_file)
    with pytest.raises(RuntimeError, match="backup retained at"):
        recovery.apply_restore(recovery.build_restore_plan(bundle))
    backups = list((bundle / "refinement_history" / "recovery-backups").iterdir())
    assert len(backups) == 1
    backup = backups[0]
    assert {name: (backup / "live_before_restore" / name).read_bytes() for name in before} == before
    assert (backup / "top_level_refinement_before_restore" / "refine_question.json").read_text() == "review"
    assert recovery._inventory(selected) == archive_before
    status = json.loads((backup / "recovery-status.json").read_text())
    assert status["status"] == "interrupted" and status["live_changes_started"] is True
    assert not (bundle / recovery.LOCK).exists()


def test_cli_defaults_to_read_only_and_apply_is_explicit(tmp_path):
    bundle, _ = _bundle(tmp_path)
    before = recovery._inventory(bundle)
    command = [sys.executable, str(Path(recovery.__file__)), "--bundle", str(bundle)]
    preview = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "Preview only; no files changed" in preview.stdout
    assert recovery._inventory(bundle) == before
    applied = subprocess.run([*command, "--apply"], capture_output=True, text=True, check=True)
    assert "Backup:" in applied.stdout
    assert (bundle / "scenario.json").read_text() == "original:scenario.json"
