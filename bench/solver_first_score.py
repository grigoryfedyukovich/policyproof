#!/usr/bin/env python3
"""Score a frozen provisional formula experiment; never translate from labels."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import solver_first_measurement as workflow  # noqa: E402
from app.translation.decision import fingerprint  # noqa: E402
from direct_score import unconditional  # noqa: E402


def score(run, annotations_path, *, snapshot=False, baseline_path=None):
    # All integrity/cohort checks precede the first annotation access.
    state, inputs = workflow.load(run)
    path = run / ("snapshot-freeze.json" if snapshot else "decision-freeze.json")
    frozen = workflow.read(path)
    if (
        frozen["code_sha256"] != state["code_sha256"]
        or frozen["inputs_sha256"] != state["inputs_sha256"]
        or frozen["attempts_sha256"] != fingerprint(state["tasks"])
    ):
        raise ValueError("Freeze differs from its source/inputs/attempt journal")
    if len(frozen["items"]) != len(inputs) or {r["id"] for r in frozen["items"]} != set(inputs):
        raise ValueError("Freeze must cover the complete public cohort")
    workflow.verify_receipts(run, state)
    for r in frozen["items"]:
        if (
            r != workflow.read(run / "diagnostics" / (r["id"] + ".json"))
            or r["status"] != state["items"][r["id"]]["status"]
        ):
            raise ValueError("Frozen diagnostics or current item state changed")
    rows = {
        r["id"]: {
            **r,
            "status": "COMMITTED"
            if r["status"] == "PROVISIONAL"
            else "ERROR"
            if r["status"] == "ERROR"
            else "ABSTAIN",
        }
        for r in frozen["items"]
    }
    annotations = workflow.read(annotations_path)
    result, conditional = unconditional(rows, annotations)
    report = {
        "qualification": "Adaptive experimental PROVISIONAL predictions, not verified source-faithful commitments. Conditional gold is separate, never first-label scored.",
        "freeze_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "annotations_sha256": hashlib.sha256(annotations_path.read_bytes()).hexdigest(),
        "snapshot": snapshot,
        "provisional_unconditional": result,
        "conditional_items_separate": len(conditional),
        "verified_commitments": 0,
    }
    if baseline_path:
        baseline, _ = unconditional(
            {r["id"]: r for r in workflow.read(baseline_path)["items"]}, annotations
        )
        report["baseline"] = baseline
        report["higher_provisional_coverage"] = result["committed"] > baseline["committed"]
        report["higher_provisional_correct_wrong_ratio"] = (
            result["correct"] * baseline["wrong"] > baseline["correct"] * result["wrong"]
        )
        report["promoted"] = False
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--baseline-freeze", type=Path)
    p.add_argument("--snapshot", action="store_true")
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    result = score(a.run, a.annotations, snapshot=a.snapshot, baseline_path=a.baseline_freeze)
    workflow.immutable(a.report, result)
    print({k: v for k, v in result["provisional_unconditional"].items() if k != "rows"})


if __name__ == "__main__":
    main()
