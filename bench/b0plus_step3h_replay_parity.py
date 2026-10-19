#!/usr/bin/env python3
"""Step 3H: replay-equivalent CAR and full rendered-rule core binding audit.

Diagnostic-only. This rechecks frozen SHA-256 evidence and emits a *new*
Step 3H report; never modifies the prior frozen inputs, replay logs or gates.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import _safe_dest, run as run_core_review


def write_parity_report(output: Path) -> list[dict[str, Any]]:
    dossiers = json.loads((output / "core_dossiers.json").read_text(encoding="utf-8"))
    assessments = json.loads((output / "review_assessments.json").read_text(encoding="utf-8"))
    rows = []
    for d, a in zip(dossiers, assessments, strict=True):
        preprocessing = d.get("effective_car_preprocessing") or {}
        rows.append({
            "item": d["item"], "mode": d["mode"], "finding": d["finding"],
            "replay_core_rule_ids": ",".join(d["replay_core_rule_ids"]),
            "unresolved_rule_ids": ",".join(d["unresolved_core_rule_ids"]),
            "rendered_rule_listing_matches": d.get("core_rules_match_replay_listing") is True,
            "trace_consistent": d["trace_consistent"],
            "effective_rule_count": preprocessing.get("effective_rule_count"),
            "safeguard_changes": len(preprocessing.get("safeguard_diagnostics") or []),
            "quantitative_gaps": preprocessing.get("quantitative_gaps"),
            "reviewed_candidate": a["reviewed_candidate"],
            "release_certified": False,
        })
    if not rows:
        raise ValueError("no Step 3H dossiers produced")
    with (output / "replay_parity.csv").open("w", newline="", encoding="utf-8") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    summary = [
        "# Step 3H — Effective-CAR replay parity and core binding", "",
        "**Evidence audit only. No automatic release or source-fidelity certification.**", "",
        "Unlike raw CAR recomposition, rule numbering now includes Phase-1 initial safeguards,",
        "including dropped/downgraded records and quantitative source diagnostics.",
        "Proof rule ID, name, guard, exceptions and assertion must match the logged rule listing.", "",
        f"Reports: {len(rows)}; trace-consistent: {sum(bool(r['trace_consistent']) for r in rows)}; "
        f"listing matches: {sum(bool(r['rendered_rule_listing_matches']) for r in rows)}", "",
        "| Item | Mode | Core | Listing matches | Trace consistent | Safeguards | Release |",
        "|---|---|---|---|---|---:|---|",
    ]
    for r in rows:
        summary.append(
            f"| {r['item']} | {r['mode']} | {r['replay_core_rule_ids'] or 'missing'} | "
            f"{r['rendered_rule_listing_matches']} | {r['trace_consistent']} | "
            f"{r['safeguard_changes']} | false |"
        )
    summary += ["", "A successful replay-rule match does not establish actor applicability,",
                "governing-scope completeness, or irrelevance of unsupported fragments.",
                "Reviews remain unreviewed unless separately completed; release_certified remains false.", ""]
    (output / "replay_parity.md").write_text("\n".join(summary), encoding="utf-8")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--item", action="append", default=[])
    parser.add_argument("--mode", choices=("classical", "normal-case", "both"), default="both")
    parser.add_argument("--reviews", type=Path, help="Optional completed review files; cannot release answers")
    args = parser.parse_args()
    root = args.root.resolve()
    output = _safe_dest(root, args.output or root / "analysis" / "step3h")
    modes = ["classical", "normal-case"] if args.mode == "both" else [args.mode]
    run_core_review(root, output, args.item, modes, args.reviews.resolve() if args.reviews else None)
    rows = write_parity_report(output)
    print(f"Step 3H: {len(rows)} reports; "
          f"{sum(bool(r['trace_consistent']) for r in rows)} consistent; "
          f"no releases; output {output}")


if __name__ == "__main__":
    main()
