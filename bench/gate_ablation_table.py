#!/usr/bin/env python3
"""Sole-blocker / release-set analysis over arc_bench logs.

DIAGNOSTIC ONLY -- development evidence, not a benchmark result. Do not choose a
configuration by maximising dev TP; confirm on a frozen held-out split.

Reads logs that contain the lines emitted by arc_bench.py's gate instrumentation:

    Gate reasons    : policy_overlap,question_unsupported     (or: none)
    Gate context    : finding=VALID matched=true conclusion_kind=ref
    Legacy gates    : narrow_permission=false polarity=true tautology=false   (optional)

plus the existing ``Ground truth: yes|no`` line. Run the ordinary benchmark ONCE
with the instrumented runner; this single log set supports every release-set
question offline, no per-gate reruns.

Hard gates (sink_load_bearing, audit, question_matched, and anything not in
RELEASABLE) are listed in "Gate reasons" but can never be released here, so an
item they block stays blocked in every release set.

usage:
    gate_ablation_table.py LOG_DIR [--release gate1,gate2] [--legacy]
"""
from __future__ import annotations

import argparse
import collections
import pathlib
import re
import sys

# Gates that --ablate-gate / the --*-gate flags can release. Everything else in a
# "Gate reasons" line (formalization and the hard gates) is never releasable.
RELEASABLE = frozenset({
    "policy_overlap", "scenario_structural", "question_unsupported",
    "question_structural", "fragmentation", "ambiguity", "scenario_unsupported",
})

GATES = re.compile(r"^\s*Gate reasons\s*:\s*(.*)$", re.M)
CTX = re.compile(r"^\s*Gate context\s*:\s*(.*)$", re.M)
LEGACY = re.compile(r"^\s*Legacy gates\s*:\s*(.*)$", re.M)
GOLD = re.compile(r"^\s*Ground truth:\s*(yes|no)\b", re.M | re.I)


def parse(path: pathlib.Path):
    text = path.read_text(errors="replace")
    g, c, t = GATES.findall(text), CTX.findall(text), GOLD.findall(text)
    if not (g and c and t):
        return None  # not binary-scored, or not instrumented
    gates = set() if g[-1].strip() in ("", "none") else {x.strip() for x in g[-1].split(",") if x.strip()}
    ctx = dict(kv.split("=", 1) for kv in c[-1].split() if "=" in kv)
    legacy_lines = LEGACY.findall(text)
    legacy = set()
    if legacy_lines:
        for kv in legacy_lines[-1].split():
            if "=" in kv:
                k, v = kv.split("=", 1)
                if v == "true":
                    legacy.add(k)
    return dict(
        item=path.stem, gates=gates, finding=ctx.get("finding", ""),
        matched=ctx.get("matched") == "true", conclusion_kind=ctx.get("conclusion_kind", ""),
        gold=t[-1].lower(), legacy=legacy, has_legacy=bool(legacy_lines),
    )


def outcome(row):
    ans = {"VALID": "yes", "INVALID": "no"}.get(row["finding"])
    if ans is None:
        return None
    return {("yes", "yes"): "TP", ("yes", "no"): "FP", ("no", "no"): "TN", ("no", "yes"): "FN"}[(ans, row["gold"])]


def tally(rows):
    c = collections.Counter(outcome(r) for r in rows if outcome(r))
    return f"TP={c['TP']} TN={c['TN']} FP={c['FP']} FN={c['FN']}"


def _label(gate: str) -> str:
    return gate if gate in RELEASABLE else f"{gate} (hard)"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log_dir")
    ap.add_argument("--release", default="", help="comma list of gates to treat as released")
    ap.add_argument("--legacy", action="store_true",
                    help="split conclusive items by whether the legacy gates would have vetoed them")
    a = ap.parse_args(argv)
    rows = [r for p in sorted(pathlib.Path(a.log_dir).glob("*.txt")) if (r := parse(p))]
    conclusive = [r for r in rows if r["finding"] in ("VALID", "INVALID")]
    print(f"binary instrumented items: {len(rows)}; conclusive: {len(conclusive)}")
    print("committed now      :", tally([r for r in conclusive if not r["gates"]]))
    print("pre-gate           :", tally(conclusive))
    sole = collections.defaultdict(list)
    for r in conclusive:
        if len(r["gates"]) == 1:
            sole[next(iter(r["gates"]))].append(r)
    print("\nSOLE-BLOCKER release (items blocked by exactly this gate):")
    for g, rs in sorted(sole.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"  {_label(g):30s} n={len(rs):3d}  {tally(rs)}   items={','.join(r['item'] for r in rs)}")
    multi = collections.Counter(tuple(sorted(r["gates"])) for r in conclusive if len(r["gates"]) > 1)
    print("\nMULTI-gate combinations among conclusive items:")
    for k, n in multi.most_common():
        print(f"  {n:3d}  {'+'.join(k)}")
    if a.release:
        rel = {x for x in a.release.split(",") if x}
        bad = sorted(x for x in rel if x not in RELEASABLE)
        if bad:
            print(f"\nwarning: not releasable (hard/unknown), ignored: {bad}", file=sys.stderr)
            rel -= set(bad)
        newly = [r for r in conclusive if r["gates"] and r["gates"] <= rel]
        print(f"\nRELEASE SET {sorted(rel)}: newly committed n={len(newly)}  {tally(newly)}")
        print("  items:", ",".join(r["item"] for r in newly) or "-")
        print("committed after    :", tally([r for r in conclusive if r["gates"] <= rel]))
    if a.legacy:
        have = [r for r in conclusive if r["has_legacy"]]
        print(f"\nLEGACY-GATE PROBE (conclusive items with a 'Legacy gates' line: {len(have)})")
        if not have:
            print("  none -- logs predate the legacy-gate logging")
        else:
            caught = [r for r in have if r["legacy"]]
            print("  legacy would veto  :", f"n={len(caught)}", tally(caught))
            print("  legacy would pass  :", f"n={len(have) - len(caught)}", tally([r for r in have if not r["legacy"]]))
            now = [r for r in have if not r["gates"]]
            now_caught = [r for r in now if r["legacy"]]
            print("  among committed now, legacy would additionally veto:", f"n={len(now_caught)}", tally(now_caught))
            for kind in sorted({k for r in have for k in r["legacy"]}):
                rs = [r for r in have if kind in r["legacy"]]
                print(f"    {kind:18s} n={len(rs):3d}  {tally(rs)}   items={','.join(r['item'] for r in rs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
