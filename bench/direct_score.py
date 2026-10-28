#!/usr/bin/env python3
"""Score a completed direct-policy run after its immutable decision freeze."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text())


def unconditional(rows, annotations):
    scored, conditional = [], []
    for item, annotation in annotations.items():
        if item not in rows:
            raise ValueError("frozen result is missing an annotated item: " + item)
        expected = annotation.get("answers") or []
        row = rows[item]
        if annotation.get("not_answerable") or not expected:
            continue
        if (
            len(expected) != 1
            or expected[0][1]
            or expected[0][0].lower().strip() not in {"yes", "no"}
        ):
            conditional.append({"id": item, "status": row["status"], "answer": row["answer"]})
            continue
        actual, gold = row["answer"], expected[0][0].lower().strip()
        if row["status"] == "ERROR":
            category = "ERROR"
        elif actual not in {"yes", "no"}:
            category = "CONDITIONAL" if actual == "conditional" else "ABSTAIN"
        else:
            category = {
                ("yes", "yes"): "TP",
                ("no", "no"): "TN",
                ("yes", "no"): "FP",
                ("no", "yes"): "FN",
            }[(actual, gold)]
        scored.append({"id": item, "answer": actual, "category": category, "gold": gold})
    counts = Counter(r["category"] for r in scored)
    correct, wrong = counts["TP"] + counts["TN"], counts["FP"] + counts["FN"]
    committed = correct + wrong
    by_gold = {
        gold: dict(Counter(r["category"] for r in scored if r["gold"] == gold))
        for gold in ("yes", "no")
    }
    positives = sum(r["gold"] == "yes" for r in scored)
    negatives = sum(r["gold"] == "no" for r in scored)
    return {
        "items": len(scored),
        "counts": dict(counts),
        "committed": committed,
        "correct": correct,
        "wrong": wrong,
        "coverage": committed / len(scored) if scored else None,
        "selective_accuracy": correct / committed if committed else None,
        "correct_wrong_ratio": correct / wrong if wrong else None,
        "ratio_status": "finite"
        if wrong
        else "no_committed_errors"
        if correct
        else "no_commitments",
        "by_gold_class": by_gold,
        "rates_over_all_gold_class_items": {
            "TPR": counts["TP"] / positives if positives else None,
            "FNR": counts["FN"] / positives if positives else None,
            "TNR": counts["TN"] / negatives if negatives else None,
            "FPR": counts["FP"] / negatives if negatives else None,
        },
        "rows": scored,
    }, conditional


def score(run, annotations_path, baseline_path=None):
    # The freeze must already exist and cover every public item. Only THEN
    # consult evaluator annotations. Never translate or repair from this tool.
    freeze_path = run / "decision-freeze.json"
    frozen = read(freeze_path)
    state = read(run / "state.json")
    public = read(run / "public.json")
    rows = {r["id"]: r for r in frozen["items"]}
    if len(rows) != len(frozen["items"]) or set(rows) != {r["id"] for r in public}:
        raise ValueError("decision freeze does not cover the entire public cohort")
    if any(
        r["status"] not in {"COMMITTED", "ABSTAIN", "CONDITIONAL", "ERROR"} for r in rows.values()
    ):
        raise ValueError("decision freeze contains pending/unknown states")
    if any(r["status"] != rows[item]["status"] for item, r in state["items"].items()):
        raise ValueError("run state differs from its decision freeze")
    annotations = read(annotations_path)
    result, conditional = unconditional(rows, annotations)
    report = {
        "qualification": "Development measurement; conditional answers are never scored by first-label Boolean agreement.",
        "freeze_sha256": hashlib.sha256(freeze_path.read_bytes()).hexdigest(),
        "annotations_sha256": hashlib.sha256(Path(annotations_path).read_bytes()).hexdigest(),
        "unconditional": result,
        "conditional_or_other": {
            "items": len(conditional),
            "states": dict(Counter(r["answer"] for r in conditional)),
            "strict_conditional_score": None,
            "qualification": "Not scored here. Requires independent alignment of the predicted factual branches with all official conditions.",
            "rows": conditional,
        },
    }
    if baseline_path:
        digest = hashlib.sha256(Path(baseline_path).read_bytes()).hexdigest()
        if digest != frozen["acceptance"]["baseline_freeze_sha256"]:
            raise ValueError("comparison baseline differs from the preregistered freeze")
        baseline_rows = {r["id"]: r for r in read(baseline_path)["items"]}
        if set(baseline_rows) != set(rows):
            raise ValueError("baseline comparison needs exactly the same item cohort")
        baseline, _ = unconditional(baseline_rows, annotations)
        higher_coverage = result["committed"] > baseline["committed"]
        # Compare ratios without division by zero; no commitments never qualify.
        higher_ratio = result["correct"] > 0 and (
            result["correct"] * baseline["wrong"] > baseline["correct"] * result["wrong"]
        )
        report["comparison"] = {
            "baseline": baseline,
            "higher_coverage": higher_coverage,
            "higher_correct_wrong_ratio": higher_ratio,
            "qualified": higher_coverage and higher_ratio,
            "transitions": dict(
                Counter(
                    a["category"] + "->" + b["category"]
                    for a, b in zip(baseline["rows"], result["rows"], strict=True)
                )
            ),
        }
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--baseline-freeze", type=Path)
    p.add_argument("--report", type=Path, required=True)
    args = p.parse_args()
    report = score(args.run, args.annotations, args.baseline_freeze)
    if args.report.exists():
        raise ValueError("use a new report path; prior measurements are immutable")
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "unconditional": {k: v for k, v in report["unconditional"].items() if k != "rows"},
                "qualified": report.get("comparison", {}).get("qualified"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
