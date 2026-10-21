#!/usr/bin/env python3
"""Create a NEW replay workdir from a previous B0+ frozen experiment.

Never edits the original experiment or the frozen files. Only the *runner*
source hashes in copied metadata change, preserving the original hashes in
``step3d_lineage.json``. Fails on any mismatch to the old frozen file manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.b0plus_local_eval import runtime_versions, source_files  # noqa: E402


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-root", type=Path, required=True)
    parser.add_argument("--new-root", type=Path, required=True)
    args = parser.parse_args()
    old, new = args.old_root.resolve(), args.new_root.resolve()
    if new == old or old in new.parents or new.exists():
        parser.error("new-root must be a separate, nonexistent directory outside old-root")
    run = json.loads((old / "run.json").read_text())
    manifest = json.loads((old / "freeze_manifest.json").read_text())
    if set(run["items"]) != {Path(f).parts[0] for f in manifest["files"]}:
        parser.error("run items and freeze manifest item set differ")
    for filename, sha in manifest["files"].items():
        p = old / "frozen" / filename
        if not p.is_file() or p.is_symlink() or digest(p) != sha:
            parser.error(f"frozen artifact missing, symlinked, or modified: {p}")
    # Corpus hashes are not updated and must still match actual local source data.
    for filename, sha in run["corpus_sha256"].items():
        p = Path(run["base"]) / filename
        if not p.is_file() or digest(p) != sha:
            parser.error(f"corpus source changed: {p}")
    current_hashes = {name: digest(ROOT / name) for name in source_files()}
    temp = new.with_name(new.name + ".preparing")
    if temp.exists():
        parser.error(f"temporary destination already exists: {temp}")
    try:
        temp.mkdir(parents=True)
        for filename in manifest["files"]:
            source, target = old / "frozen" / filename, temp / "frozen" / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        (temp / "run.json").write_text(
            json.dumps(
                {
                    **run,
                    "source_sha256": current_hashes,
                    "source_manifest_version": 2,
                    "runtime": runtime_versions(),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        (temp / "freeze_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        )
        (temp / "step3d_lineage.json").write_text(
            json.dumps(
                {
                    "original_root": str(old),
                    "original_source_sha256": run["source_sha256"],
                    "original_runtime": run.get("runtime"),
                    "replay_runtime": runtime_versions(),
                    "step3d_source_sha256": current_hashes,
                    "frozen_files_sha256": digest(temp / "freeze_manifest.json"),
                    "mode": "deterministic_code_replay; no translations regenerated",
                    "limitations": "new runner differs; diagnostic development cohort only",
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        for filename, sha in manifest["files"].items():
            if digest(temp / "frozen" / filename) != sha:
                raise ValueError(f"copy changed frozen input: {filename}")
        temp.rename(new)
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    print(f"Prepared {new} with {len(manifest['files'])} checksum-verified frozen files")
    print("Original inputs untouched. Replay with:")
    print(f"  python bench/b0plus_local_eval.py replay --root '{new}' --mode both")
    print(f"  python bench/b0plus_local_eval.py report --root '{new}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
