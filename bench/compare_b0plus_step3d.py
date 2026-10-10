#!/usr/bin/env python3
"""Paired item-level comparison: original Step 3C vs deterministic Step 3D replay.

Requires identical frozen JSON hashes; refuses a comparison if CAR, scenario or
question answers changed. No LLM calls and no gold-informed gate changes.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
from pathlib import Path

SCORES = ("TP", "TN", "FP", "FN", "ABSTAIN")
KEYS = ("item", "gold", "b0_score")


def load(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    data = {r["item"]: r for r in rows}
    if len(data) != len(rows):
        raise ValueError(f"duplicate item in {path}")
    return data


def compare(old: Path, new: Path) -> tuple[list[dict], dict]:
    old_run = json.loads((old / "run.json").read_text())
    new_run = json.loads((new / "run.json").read_text())
    if old_run["items"] != new_run["items"] or old_run["corpus_sha256"] != new_run["corpus_sha256"]:
        raise ValueError("item order or corpus changed")
    a = json.loads((old / "freeze_manifest.json").read_text())
    b = json.loads((new / "freeze_manifest.json").read_text())
    if a["files"] != b["files"]:
        raise ValueError("frozen input file hashes differ; not a deterministic paired replay")
    old_rows = load(old / "analysis" / "transitions.csv")
    new_rows = load(new / "analysis" / "transitions.csv")
    if set(old_rows) != set(new_rows) or set(new_rows) != set(new_run["binary"]):
        raise ValueError("comparison item sets differ")
    pairs: list[dict] = []
    counts: dict = {}
    for item in new_run["items"]:
        x, y = old_rows[item], new_rows[item]
        if any(x[k] != y[k] for k in KEYS):
            raise ValueError(f"gold or historical baseline changed: {item}")
        row = {k: y[k] for k in KEYS}
        for mode in ("classical", "normal_case"):
            for field in ("score", "finding", "assumptions"):
                col = f"{mode}_{field}"
                row[f"old_{col}"] = x.get(col, "")
                row[f"new_{col}"] = y.get(col, "")
            row[f"{mode}_transition"] = f"{x[f'{mode}_score']}->{y[f'{mode}_score']}"
        pairs.append(row)
    for mode in ("classical", "normal_case"):
        oc = collections.Counter(x[f"old_{mode}_score"] for x in pairs)
        nc = collections.Counter(x[f"new_{mode}_score"] for x in pairs)
        counts[mode] = {
            "old": {k: oc[k] for k in SCORES},
            "new": {k: nc[k] for k in SCORES},
            "transitions": dict(collections.Counter(r[f"{mode}_transition"] for r in pairs)),
            "changed_items": [r["item"] for r in pairs if r[f"old_{mode}_score"] != r[f"new_{mode}_score"]],
        }
    return pairs, counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    args = parser.parse_args()
    rows, summary = compare(args.old.resolve(), args.new.resolve())
    out = args.new.resolve() / "analysis"
    out.mkdir(exist_ok=True)
    columns = list(rows[0]) if rows else []
    with (out / "step3d_paired_transitions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    (out / "step3d_paired_metrics.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    lines = ["# Step 3D: frozen-input deterministic paired replay", "",
             "**Diagnostic development cohort. Identical CAR, scenario, question and prompts.**", "",
             "Different runner source, same input SHA-256 manifest. Gold labels are scores,",
             "not source-fidelity certificates. Classical is the primary configuration.", ""]
    for mode in ("classical", "normal_case"):
        x = summary[mode]
        lines += [f"## {mode}", "", "| Score | Step 3C | Step 3D |", "|---|---:|---:|"]
        for key in SCORES:
            lines.append(f"| {key} | {x['old'][key]} | {x['new'][key]} |")
        lines += ["", "Changed: " + (", ".join(x["changed_items"]) or "none"), ""]
    (out / "step3d_paired_comparison.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Compared {len(rows)} frozen-input items, outputs in {out}")


if __name__ == "__main__":
    main()
