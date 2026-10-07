#!/usr/bin/env python3
"""Step 1 — TP-at-risk analysis on stored B0 atoms. No LLM, no Z3.

Looks for a directory of per-item B0 artifacts (formalize_car.json plus a
summary.csv or results.jsonl). Reports how many committed answers sit on
exception atoms, conjunction-OR collapse, swallowed-scope labels, or actor
phrases. Missing artifacts print a skip report instead of failing.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend")]

from app.policy_builder.b0plus import SCOPE_IN_LABEL_RE  # noqa: E402

ACTOR_IN_LABEL_RE = re.compile(
    r"\b(the court|your employer|the employer|agency|authority|only the|only a)\b",
    re.I,
)


def _load_atoms(path: Path) -> list[dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("atoms"), list):
        return [a for a in raw["atoms"] if isinstance(a, dict)]
    if isinstance(raw, list):
        return [a for a in raw if isinstance(a, dict)]
    return []


def _flags(atoms: list[dict], core_rule_ids: list[str] | None = None) -> dict[str, bool]:
    _ = core_rule_ids
    core_uses_exception = any(a.get("relation") == "exception" for a in atoms)
    action_to_conds: dict[str, set[str]] = {}
    scope = False
    actor = False
    for atom in atoms:
        action = atom.get("action") if isinstance(atom.get("action"), dict) else {}
        label = str(action.get("label") or "")
        if label and SCOPE_IN_LABEL_RE.search(label):
            scope = True
        if label and ACTOR_IN_LABEL_RE.search(label):
            actor = True
        outcome = str(action.get("label") or "")
        cond = atom.get("condition") if isinstance(atom.get("condition"), dict) else {}
        cond_label = str(cond.get("label") or "")
        if outcome and cond_label:
            action_to_conds.setdefault(outcome, set()).add(cond_label)
        conds = atom.get("conditions") if isinstance(atom.get("conditions"), list) else []
        for item in conds:
            if isinstance(item, dict) and item.get("label"):
                action_to_conds.setdefault(outcome, set()).add(str(item["label"]))
    or_collapse = any(len(v) >= 2 for v in action_to_conds.values())
    return {
        "core_uses_exception_atom": core_uses_exception,
        "or_collapse_candidate": or_collapse,
        "scope_in_label": scope,
        "actor_in_label": actor,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="B0+ Step 1 TP-at-risk analysis")
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=Path("artifacts/b0-sep16"),
        help="Directory of per-item B0 run artifacts",
    )
    parser.add_argument("--out", type=Path, default=Path("docs/b0plus_tp_at_risk.json"))
    args = parser.parse_args()
    root = args.artifacts
    report: dict = {
        "artifacts": str(root),
        "present": root.is_dir(),
        "items": [],
        "counts": {},
        "note": None,
    }
    if not root.is_dir():
        report["note"] = (
            "B0 Sep-16 run artifacts were not in the uploaded workspace. "
            "Place per-item formalize_car.json files (and optional summary.csv) "
            "under this directory and re-run. Until then the ceiling for "
            "classical coverage is unknown; the six mechanism fixtures are the "
            "soundness evidence."
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(report["note"])
        print(f"wrote {args.out}")
        return

    scores: dict[str, str] = {}
    summary = root / "summary.csv"
    if summary.is_file():
        with summary.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                item_id = row.get("id") or row.get("item") or ""
                scores[item_id] = (row.get("score") or row.get("verdict") or "").upper()

    class_counts: dict[str, Counter] = {
        "TP": Counter(), "TN": Counter(), "FP": Counter(), "FN": Counter(), "OTHER": Counter(),
    }
    for car in sorted(root.rglob("formalize_car.json")):
        item_id = car.parent.name
        atoms = _load_atoms(car)
        flags = _flags(atoms)
        score = scores.get(item_id, "OTHER")
        bucket = score if score in class_counts else "OTHER"
        for key, on in flags.items():
            if on:
                class_counts[bucket][key] += 1
        class_counts[bucket]["n"] += 1
        report["items"].append({"id": item_id, "score": score, **flags})
    report["counts"] = {k: dict(v) for k, v in class_counts.items()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], indent=2))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
