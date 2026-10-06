#!/usr/bin/env python3
"""Archive stale live refinement artifacts while preserving base translations.

This is an operator cleanup tool for iterative offline refinement runs.  By
default it removes *top-level refinement state* from each dev-N bundle and
moves it under that bundle's refinement_history/ directory.  It deliberately
preserves the three base phase fills:

    formalize_car.json, scenario.json, question.json

The companion prepare_next_fill_packs.py script refreshes the scenario/question
prompts and automatically invalidates either base fill when its semantic input
has changed.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

REFINEMENT_PHASES = (
    "refine_car",
    "core_check",
    "refine_action_identity",
    "refine_scenario_grounding",
    "refine_policy_materiality",
    "refine_proof_trust",
    "refine_target_fidelity",
    "refine_scenario",
    "refine_question",
)
PREVIEW_FILES = (
    "action_identity_preview.json",
    "scenario_grounding_preview.json",
    "policy_materiality_preview.json",
    "proof_trust_preview.json",
    "target_fidelity_preview.json",
    "consolidated_trust_preview.json",
)
BASE_PHASES = ("formalize_car", "scenario", "question")
DEV_BUNDLE_RE = re.compile(r"^dev-(\d+)$")


def _dev_key(path: Path) -> tuple[int, str]:
    match = DEV_BUNDLE_RE.fullmatch(path.name)
    if match is None:
        return 10**9, path.name
    return int(match.group(1)), path.name


def _bundle_dirs(work: Path) -> list[Path]:
    """Return only canonical work bundles named exactly dev-N."""
    return sorted(
        (
            p for p in work.iterdir()
            if p.is_dir() and DEV_BUNDLE_RE.fullmatch(p.name)
        ),
        key=_dev_key,
    )


def _live_artifacts(bundle: Path) -> Iterable[Path]:
    for phase in REFINEMENT_PHASES:
        for suffix in (".json", ".prompt.txt"):
            p = bundle / f"{phase}{suffix}"
            if p.exists():
                yield p
        z = bundle.parent / f"{bundle.name}_{phase}.zip"
        if z.exists():
            yield z
    for name in PREVIEW_FILES:
        p = bundle / name
        if p.exists():
            yield p


def _archive_one(src: Path, bundle: Path, dst_root: Path, *, delete: bool) -> None:
    if delete:
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
        return
    dst_root.mkdir(parents=True, exist_ok=True)
    # Parent-level isolated zips are placed beside the bundle, so make their
    # archive names explicit rather than trying to preserve "..".
    dst = dst_root / src.name
    if dst.exists():
        stem, suffix = dst.stem, dst.suffix
        n = 2
        while (dst_root / f"{stem}.{n}{suffix}").exists():
            n += 1
        dst = dst_root / f"{stem}.{n}{suffix}"
    shutil.move(str(src), str(dst))


def _prune_manifest(bundle: Path) -> bool:
    path = bundle / "manifest.json"
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    phases = data.get("phases")
    if not isinstance(phases, dict):
        return False
    new_phases = {k: v for k, v in phases.items() if k in BASE_PHASES}
    if new_phases == phases:
        return False
    data["phases"] = new_phases
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work-dir", default="work-gpt8", type=Path)
    ap.add_argument(
        "--delete",
        action="store_true",
        help="Permanently delete stale refinement artifacts instead of archiving them.",
    )
    ap.add_argument(
        "--reset-phase2",
        action="store_true",
        help=(
            "Also archive scenario/question JSON+prompts+zips. Normally unnecessary: "
            "prepare_next_fill_packs.py refreshes them and resets only stale fills."
        ),
    )
    args = ap.parse_args()

    work = args.work_dir.resolve()
    bundles = _bundle_dirs(work)
    if not bundles:
        raise SystemExit(f"No canonical dev-N bundle directories found under {work}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    moved = deleted = manifests = phase2 = 0
    for bundle in bundles:
        dst_root = bundle / "refinement_history" / f"operator-sanitize-{stamp}"
        seen: set[Path] = set()
        for src in list(_live_artifacts(bundle)):
            src = src.resolve()
            if src in seen or not src.exists():
                continue
            seen.add(src)
            _archive_one(src, bundle, dst_root, delete=args.delete)
            if args.delete:
                deleted += 1
            else:
                moved += 1

        if args.reset_phase2:
            for phase in ("scenario", "question"):
                for src in (
                    bundle / f"{phase}.json",
                    bundle / f"{phase}.prompt.txt",
                    bundle.parent / f"{bundle.name}_{phase}.zip",
                ):
                    if src.exists():
                        _archive_one(src.resolve(), bundle, dst_root, delete=args.delete)
                        phase2 += 1

        if _prune_manifest(bundle):
            manifests += 1

    action = "deleted" if args.delete else "archived"
    print(f"Bundles scanned: {len(bundles)}")
    print(f"Refinement artifacts {action}: {deleted if args.delete else moved}")
    print(f"Manifest phase tables pruned: {manifests}")
    if args.reset_phase2:
        print(f"Phase-2 artifacts reset: {phase2}")
    if not args.delete:
        print(f"Archive bucket: refinement_history/operator-sanitize-{stamp}")
    print("Base formalize_car/scenario/question fills were preserved unless --reset-phase2 was used.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
