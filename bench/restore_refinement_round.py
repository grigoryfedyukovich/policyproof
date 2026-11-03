#!/usr/bin/env python3
"""Preview or restore one archived generation of a mutable refinement bundle.

This is a new implementation of the recovery contract described by the existing
runbooks and tests; the historical utility's source was absent from the supplied
archives. Nothing is changed without ``--apply``. Recovery preserves the source
round and first copies every affected live artifact to a unique backup. It does
not reset refinement-controller history or budgets. The controller's directory
lock excludes cooperating writers, but a multi-file restore is not a filesystem
transaction: an interruption may require manual recovery from the printed backup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FORMAT = "policyproof-refinement-restore-plan-v1"
ROUND = re.compile(r"round-([0-9]{4,})\Z")
REQUIRED_FILES = ("formalize_car.json", "scenario.json", "question.json", "manifest.json")
GENERATION_FILES = (
    *REQUIRED_FILES,
    "formalize_car.prompt.txt",
    "scenario.prompt.txt",
    "question.prompt.txt",
    "OPERATOR.md",
)
PREVIEW_FILES = {
    "action_identity_preview.json",
    "scenario_grounding_preview.json",
    "policy_materiality_preview.json",
    "proof_trust_preview.json",
    "target_fidelity_preview.json",
    "consolidated_trust_preview.json",
    ".refinement_preview",
}
CONTROLLER = ".refinement_controller.json"
LOCK = ".refinement_controller.lock"


def _path(value: str | Path) -> Path:
    """Normalize a path without following symlinks, including in its parents."""
    path = Path(os.path.abspath(value))
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise ValueError(f"symlink paths are not allowed: {part}")
    return path


def _inventory(path: Path) -> dict[str, dict[str, Any]] | None:
    """Hash regular files and include directory membership, including empty dirs."""
    if not path.exists() and not path.is_symlink():
        return None
    result: dict[str, dict[str, Any]] = {}
    pending = [path]
    while pending:
        entry = pending.pop()
        info = entry.lstat()
        name = "." if entry == path else entry.relative_to(path).as_posix()
        if stat.S_ISREG(info.st_mode):
            with entry.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            result[name] = {"kind": "file", "size": info.st_size, "sha256": digest}
        elif stat.S_ISDIR(info.st_mode):
            result[name] = {"kind": "directory"}
            pending.extend(sorted(entry.iterdir(), reverse=True))
        else:
            raise ValueError(f"symlinks and non-regular artifacts are not allowed: {entry}")
    return dict(sorted(result.items()))


def _select_round(bundle: Path, round_dir: str | Path | None) -> Path:
    history = _path(bundle / "refinement_history")
    if not history.is_dir():
        raise ValueError(f"refinement history directory is missing: {history}")
    if round_dir is None:
        candidates = [p for p in history.iterdir() if ROUND.fullmatch(p.name)]
        if not candidates:
            raise ValueError(f"no round-NNNN archive exists in {history}")
        selected = max(candidates, key=lambda p: int(ROUND.fullmatch(p.name).group(1)))
    else:
        selected = Path(round_dir)
        if not selected.is_absolute() and len(selected.parts) == 1:
            selected = history / selected
    selected = _path(selected)
    if selected.parent != history or not ROUND.fullmatch(selected.name):
        raise ValueError("the selected round-NNNN must belong to this bundle's refinement_history")
    if not selected.is_dir():
        raise ValueError(f"selected round is not a directory: {selected}")
    return selected


def _collect_plan(
    bundle: str | Path, round_dir: str | Path | None, *, require_unlocked: bool
) -> dict[str, Any]:
    bundle = _path(bundle)
    if not bundle.is_dir():
        raise ValueError(f"bundle is not a directory: {bundle}")
    if require_unlocked and (bundle / LOCK).exists():
        raise ValueError("refinement controller is locked; do not restore an active bundle")
    _path(bundle / LOCK)
    selected = _select_round(bundle, round_dir)
    originals = _path(selected / "originals")
    if not originals.is_dir():
        raise ValueError(f"archived originals directory is missing: {originals}")
    names = sorted(p.name for p in originals.iterdir())
    if missing := set(REQUIRED_FILES) - set(names):
        raise ValueError(f"incomplete archived generation; missing: {', '.join(sorted(missing))}")
    if unknown := set(names) - set(GENERATION_FILES):
        raise ValueError(f"unrecognized archived generation files: {', '.join(sorted(unknown))}")
    for name in names:
        source = _path(originals / name)
        if not source.is_file():
            raise ValueError(f"archived generation member is not a regular file: {source}")

    live = {name: _inventory(bundle / name) for name in sorted(GENERATION_FILES)}
    for name, entries in live.items():
        if entries is not None and entries.get(".", {}).get("kind") != "file":
            raise ValueError(f"live generation member is not a regular file: {bundle / name}")
    retired = sorted(
        p.name
        for p in bundle.iterdir()
        if p.name.startswith("refine_")
        or p.name in PREVIEW_FILES
        or p.name in {"core_check.json", "core_check.prompt.txt", "core_check.reviews.json"}
    )
    prefix = f"{bundle.name}_refine_"
    siblings = sorted(
        p.name
        for p in bundle.parent.iterdir()
        if (p.name.startswith(prefix) and p.name.endswith(".zip"))
        or p.name == f"{bundle.name}_core_check.zip"
    )
    sibling_inventory = {name: _inventory(bundle.parent / name) for name in siblings}
    for name, entries in sibling_inventory.items():
        if entries is None or entries.get(".", {}).get("kind") != "file":
            raise ValueError(f"sibling refinement ZIP is not a regular file: {name}")
    backup_root = _path(bundle / "refinement_history" / "recovery-backups")
    if backup_root.exists() and not backup_root.is_dir():
        raise ValueError(f"recovery backup root is not a directory: {backup_root}")
    controller = _inventory(bundle / CONTROLLER)
    if controller is not None and controller.get(".", {}).get("kind") != "file":
        raise ValueError("refinement controller state is not a regular file")
    return {
        "format": FORMAT,
        "bundle": str(bundle),
        "round": str(selected),
        "restore_files": names,
        "remove_live_files": sorted(
            name for name, entries in live.items() if entries is not None and name not in names
        ),
        "retire_artifacts": retired,
        "retire_sibling_zips": siblings,
        "snapshots": {
            "archive": _inventory(selected),
            "live": live,
            "retired": {name: _inventory(bundle / name) for name in retired},
            "siblings": sibling_inventory,
            "controller": controller,
        },
    }


def build_restore_plan(
    bundle: str | Path, round_dir: str | Path | None = None
) -> dict[str, Any]:
    """Return a JSON-serializable, read-only preview bound to the current bytes.

    With no round argument, select the numerically latest round-NNNN. An explicit
    round may be a name or path, but must be a direct child of this bundle's
    refinement_history. Missing optional generation files are restored as absent,
    with any current copies retained in the backup. Unrelated files are untouched.
    """
    return _collect_plan(bundle, round_dir, require_unlocked=True)


def _copy_checked(source: Path, destination: Path, expected: dict[str, Any]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if expected["."]["kind"] == "directory":
        shutil.copytree(source, destination, symlinks=True)
    else:
        shutil.copy2(source, destination, follow_symlinks=False)
    if _inventory(destination) != expected:
        raise ValueError(f"input changed during backup: {source}")


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _install(source: Path, destination: Path) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".restore-", dir=destination.parent)
    os.close(fd)
    try:
        shutil.copy2(source, temporary, follow_symlinks=False)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply_restore(plan: dict[str, Any]) -> Path:
    """Revalidate a preview, back up all affected bytes, then install the archive.

    The plan is never trusted as a list of arbitrary filesystem operations: its
    entire structure must equal a freshly derived plan. Every source, destination
    and retirement set is checked again under the controller lock. A failed copy
    or interrupted installation retains a backup and reports its absolute path.
    """
    if not isinstance(plan, dict) or plan.get("format") != FORMAT:
        raise ValueError("invalid restore plan; build a fresh preview")
    try:
        current = build_restore_plan(plan["bundle"], plan["round"])
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid restore plan; build a fresh preview") from exc
    if current != plan:
        raise ValueError("bundle or archive changed since preview; build a fresh restore plan")
    bundle, selected = Path(current["bundle"]), Path(current["round"])
    lock = bundle / LOCK
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise ValueError("refinement controller is locked; no restoration was started") from exc
    backup: Path | None = None
    changing_live = False
    try:
        if _collect_plan(bundle, selected, require_unlocked=False) != current:
            raise ValueError("bundle or archive changed since preview; no restoration was started")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        backup = bundle / "refinement_history" / "recovery-backups" / f"{stamp}-{uuid.uuid4().hex[:12]}"
        backup.mkdir(parents=True, exist_ok=False)
        _write_json(backup / "restore-plan.json", current)
        (backup / "RESTORED_FROM.txt").write_text(
            f"Archived round: {selected}\nBundle: {bundle}\n"
            "Controller budgets and history are preserved.\n",
            encoding="utf-8",
        )
        _write_json(backup / "recovery-status.json", {"status": "copying_backup"})
        snapshots = current["snapshots"]
        for name, entries in snapshots["live"].items():
            if entries is not None:
                _copy_checked(bundle / name, backup / "live_before_restore" / name, entries)
        if snapshots["controller"] is not None:
            _copy_checked(
                bundle / CONTROLLER,
                backup / "live_before_restore" / CONTROLLER,
                snapshots["controller"],
            )
        for name, entries in snapshots["retired"].items():
            _copy_checked(bundle / name, backup / "top_level_refinement_before_restore" / name, entries)
        for name, entries in snapshots["siblings"].items():
            _copy_checked(bundle.parent / name, backup / "sibling_zips_before_restore" / name, entries)
        for name in current["restore_files"]:
            source = selected / "originals" / name
            expected = {".": snapshots["archive"][f"originals/{name}"]}
            _copy_checked(source, backup / "restore_source" / name, expected)
        if _collect_plan(bundle, selected, require_unlocked=False) != current:
            raise ValueError("bundle or archive changed during backup; live files were not restored")
        _write_json(backup / "recovery-status.json", {"status": "installing"})
        changing_live = True
        for name in current["restore_files"]:
            _install(backup / "restore_source" / name, bundle / name)
        for name in current["remove_live_files"]:
            (bundle / name).unlink()
        for name in current["retire_artifacts"]:
            path = bundle / name
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        for name in current["retire_sibling_zips"]:
            (bundle.parent / name).unlink()
        if _inventory(selected) != snapshots["archive"]:
            raise ValueError("source round changed during restoration")
        if _inventory(bundle / CONTROLLER) != snapshots["controller"]:
            raise ValueError("controller state changed during restoration")
        for name in current["restore_files"]:
            if _inventory(bundle / name) != _inventory(backup / "restore_source" / name):
                raise ValueError(f"restored file failed verification: {name}")
        _write_json(backup / "recovery-status.json", {"status": "complete"})
        return backup
    except Exception as exc:
        if backup is not None:
            try:
                _write_json(
                    backup / "recovery-status.json",
                    {"status": "interrupted", "live_changes_started": changing_live, "error": str(exc)},
                )
            except OSError:
                pass  # Preserve the original failure and report the backup location.
            raise RuntimeError(
                f"recovery interrupted; backup retained at {backup}; "
                f"live changes started: {changing_live}: {exc}"
            ) from exc
        raise
    finally:
        lock.rmdir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--round", dest="round_dir", help="round-NNNN name or path; defaults to latest")
    parser.add_argument("--apply", action="store_true", help="apply after revalidating the printed plan")
    args = parser.parse_args(argv)
    try:
        plan = build_restore_plan(args.bundle, args.round_dir)
        print(json.dumps(plan, indent=2, sort_keys=True))
        if args.apply:
            print(f"Restored archived generation. Backup: {apply_restore(plan)}")
        else:
            print("Preview only; no files changed. Use --apply to restore this generation.")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Recovery refused or interrupted: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
