#!/usr/bin/env python3
"""Refresh bundles, run the current refinement frontier, and collect fresh fill packs.

For each work/dev-N bundle this script:
  1. runs --advance-bundle to rebuild scenario/question prompts from the current CAR;
     unchanged fills are preserved and semantically changed fills are reset by arc_bench;
  2. if scenario/question now need filling, collects only those isolated zips;
  3. otherwise runs --refine-bundle and collects every *current* awaiting-fill
     refinement zip recorded in manifest.json;
  4. writes a manifest plus a convenience archive containing the isolated zips.

Each collected zip remains an isolated model session.  Do not upload the convenience
archive, or multiple isolated packs, into one model conversation.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

BASE_PHASES = ("formalize_car", "scenario", "question")
DEV_BUNDLE_RE = re.compile(r"^dev-(\d+)$")
REFINEMENT_PREVIEW_DIR = ".refinement_preview"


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


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _filled(path: Path) -> bool:
    raw = _read_json(path)
    return isinstance(raw, dict) and raw.get("_fill_me") is not True


def _run(cmd: list[str], log: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as fh:
        proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True)
    return int(proc.returncode)


def _manifest(bundle: Path) -> dict:
    raw = _read_json(bundle / "manifest.json")
    return raw if isinstance(raw, dict) else {}


def _phase_zip(bundle: Path, phase: str, rec: dict) -> Path:
    declared = rec.get("zip") if isinstance(rec, dict) else None
    if declared:
        p = Path(str(declared))
        if not p.is_absolute():
            # arc_bench normally records a path relative to the invocation cwd.
            cwd_candidate = Path.cwd() / p
            if cwd_candidate.exists():
                return cwd_candidate
    return bundle.parent / f"{bundle.name}_{phase}.zip"


def _collect_phase(bundle: Path, phase: str, rec: dict, packs_dir: Path, rows: list[dict]) -> bool:
    output_file = str((rec or {}).get("output_file") or f"{phase}.json")
    output_path = bundle / output_file
    if _filled(output_path):
        return False
    z = _phase_zip(bundle, phase, rec or {})
    if not z.exists():
        return False
    dst = packs_dir / z.name
    shutil.copy2(z, dst)
    rows.append({
        "item": bundle.name,
        "phase": phase,
        "zip": str(dst),
        "destination_json": str(output_path),
    })
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="../ConditionalQA/v1_0", type=Path)
    ap.add_argument("--work-dir", default="work-gpt8", type=Path)
    ap.add_argument("--out-dir", default="next-fill-packs", type=Path)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--arc-bench", default="bench/arc_bench.py", type=Path)
    ap.add_argument("--keep-out-dir", action="store_true", help="Do not clear a previous output directory.")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Exit nonzero when any item runner fails. By default failures are reported but packs are still usable.",
    )
    args = ap.parse_args()

    work = args.work_dir.resolve()
    out = args.out_dir.resolve()
    arc = args.arc_bench.resolve()
    base = args.base.resolve()
    if not args.keep_out_dir and out.exists():
        shutil.rmtree(out)
    packs_dir = out / "packs"
    logs_dir = out / "logs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    bundles = _bundle_dirs(work)
    if not bundles:
        raise SystemExit(f"No canonical dev-N bundle directories found under {work}")

    rows: list[dict] = []
    failures: list[dict] = []
    terminal_states: list[dict] = []

    for idx, bundle in enumerate(bundles, 1):
        item = bundle.name
        print(f"[{idx:03d}/{len(bundles):03d}] {item}")
        common = [
            args.python, str(arc), "--base", str(base), "--item", item,
            "--formalize-mode", "car_monolithic",
        ]

        controller_path = bundle / ".refinement_controller.json"
        if controller_path.is_file():
            try:
                state = json.loads(controller_path.read_text(encoding="utf-8"))
                reason = state.get("stop_reason")
                pending = any(r.get("status") == "pending" for r in state.get("requests", []))
                if reason and (reason != "exhausted" or not pending):
                    terminal_states.append({"item": item, "reason": reason})
                    continue
            except (ValueError, TypeError, AttributeError) as exc:
                failures.append({"item": item, "stage": "controller_state", "reason": str(exc)})
                continue

        # A CAR preview is a transaction-in-progress. Do not call --advance-bundle
        # over it: that would operate on the old live CAR rather than the provisional
        # CAR used to generate refine_scenario/refine_question.
        preview_dir = bundle / REFINEMENT_PREVIEW_DIR
        if (preview_dir / "preview_meta.json").exists():
            phase2_missing = False
            for phase in ("refine_scenario", "refine_question"):
                if _collect_phase(bundle, phase, {}, packs_dir, rows):
                    phase2_missing = True
            if phase2_missing:
                continue

            # If the current preview's Phase-2 rebuilds are filled, finish the
            # transaction automatically. Arc_bench performs the freshness/hash
            # validation; a stale or incompatible preview therefore fails closed.
            if all(
                _filled(bundle / name)
                for name in ("refine_car.json", "refine_scenario.json", "refine_question.json")
            ):
                auxiliary = [
                    p.name
                    for p in bundle.glob("refine_*.json")
                    if p.name not in {
                        "refine_car.json",
                        "refine_scenario.json",
                        "refine_question.json",
                    }
                    and _filled(p)
                ]
                if auxiliary:
                    failures.append({
                        "item": item,
                        "stage": "apply_refine_all",
                        "returncode": None,
                        "reason": (
                            "filled auxiliary refinement(s) coexist with a CAR preview: "
                            + ", ".join(sorted(auxiliary))
                        ),
                    })
                    continue

                rc = _run(
                    common + ["--apply-refine-all", str(bundle)],
                    logs_dir / f"{item}.apply_refine_all.log",
                )
                if rc != 0:
                    failures.append({"item": item, "stage": "apply_refine_all", "returncode": rc})
                    continue

                # --apply-refine-all immediately runs a fresh refine round.
                man = _manifest(bundle)
                for phase, rec in (man.get("phases") or {}).items():
                    if phase in BASE_PHASES or not isinstance(rec, dict):
                        continue
                    if rec.get("status") not in (None, "awaiting_fill"):
                        continue
                    _collect_phase(bundle, phase, rec, packs_dir, rows)
                continue

            failures.append({
                "item": item,
                "stage": "car_preview",
                "returncode": None,
                "reason": "CAR preview exists but its expected top-level files are incomplete",
            })
            continue

        # Refresh Phase 2 first. _write_isolated_phase_pack preserves valid fills
        # and resets only those whose semantic prompt changed.
        rc = _run(common + ["--advance-bundle", str(bundle)], logs_dir / f"{item}.advance.log")
        if rc != 0:
            failures.append({"item": item, "stage": "advance", "returncode": rc})
            # If formalize_car itself needs a fill, surface its existing isolated zip.
            man = _manifest(bundle)
            rec = (man.get("phases") or {}).get("formalize_car") or {}
            _collect_phase(bundle, "formalize_car", rec, packs_dir, rows)
            continue

        man = _manifest(bundle)
        phases = man.get("phases") or {}
        base_missing = False
        for phase in ("scenario", "question"):
            rec = phases.get(phase) or {}
            if _collect_phase(bundle, phase, rec, packs_dir, rows):
                base_missing = True
        if base_missing:
            continue

        rc = _run(common + ["--refine-bundle", str(bundle)], logs_dir / f"{item}.refine.log")
        if rc != 0:
            failures.append({"item": item, "stage": "refine", "returncode": rc})
            continue

        man = _manifest(bundle)
        phases = man.get("phases") or {}

        # A filled *current* CAR review must be previewed before another workload
        # is emitted. This closes the lifecycle gap where a filled refine_car.json
        # could otherwise sit indefinitely while repeated --refine-bundle runs
        # regenerated or obscured downstream work.
        car_rec = phases.get("refine_car")
        if isinstance(car_rec, dict) and car_rec.get("status") in (None, "awaiting_fill"):
            car_output = bundle / str(car_rec.get("output_file") or "refine_car.json")
            if _filled(car_output):
                rc = _run(
                    common + ["--apply-refine-car", str(bundle)],
                    logs_dir / f"{item}.apply_refine_car.log",
                )
                if rc != 0:
                    failures.append({"item": item, "stage": "apply_refine_car", "returncode": rc})
                    continue

                if (preview_dir / "preview_meta.json").exists():
                    for phase in ("refine_scenario", "refine_question"):
                        _collect_phase(bundle, phase, {}, packs_dir, rows)
                    continue

                # Semantic CAR no-op: no provisional Phase-2 generation exists.
                # Continue with any other current refinement work from this run.
                man = _manifest(bundle)
                phases = man.get("phases") or {}

        for phase, rec in phases.items():
            if phase in BASE_PHASES:
                continue
            if not isinstance(rec, dict):
                continue
            # Status is authoritative when present; _collect_phase also checks the
            # output JSON to avoid recopying a filled current pack.
            if rec.get("status") not in (None, "awaiting_fill"):
                continue
            _collect_phase(bundle, phase, rec, packs_dir, rows)

    rows.sort(key=lambda r: (_dev_key(Path(r["item"])), r["phase"]))
    out.mkdir(parents=True, exist_ok=True)
    (out / "next_fill_manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (out / "next_fill_manifest.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["item", "phase", "zip", "destination_json"])
        writer.writeheader()
        writer.writerows(rows)
    (out / "failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    (out / "terminal_states.json").write_text(
        json.dumps(terminal_states, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    readme = [
        "PolicyProof next-fill packs",
        "",
        "Each file under packs/ is an ISOLATED pack. Fill each zip in a separate model session.",
        "Copy the completed JSON to the destination_json path listed in next_fill_manifest.csv.",
        "Then rerun this script; it will advance to the next currently valid frontier.",
        "Do not upload next_fill_packs_bundle.zip itself to a model; it is only a transport archive.",
        "",
        f"Fresh packs: {len(rows)}",
        f"Runner failures: {len(failures)}",
        f"Terminal controller states: {len(terminal_states)} (see terminal_states.json)",
    ]
    (out / "README.txt").write_text("\n".join(readme) + "\n", encoding="utf-8")

    transport = out / "next_fill_packs_bundle.zip"
    with zipfile.ZipFile(transport, "w", zipfile.ZIP_DEFLATED) as zf:
        for row in rows:
            p = Path(row["zip"])
            zf.write(p, arcname=f"packs/{p.name}")
        zf.write(out / "next_fill_manifest.csv", arcname="next_fill_manifest.csv")
        zf.write(out / "next_fill_manifest.json", arcname="next_fill_manifest.json")
        zf.write(out / "README.txt", arcname="README.txt")

    by_phase: dict[str, int] = {}
    for row in rows:
        by_phase[row["phase"]] = by_phase.get(row["phase"], 0) + 1
    print("\n=== Next fill frontier ===")
    print(f"packs: {len(rows)}")
    for phase, count in sorted(by_phase.items()):
        print(f"  {phase}: {count}")
    print(f"failures: {len(failures)} (see {out / 'failures.json'})")
    print(f"manifest: {out / 'next_fill_manifest.csv'}")
    print(f"packs dir: {packs_dir}")
    print(f"transport archive: {transport}")
    return 1 if (args.strict and failures) else 0


if __name__ == "__main__":
    raise SystemExit(main())
