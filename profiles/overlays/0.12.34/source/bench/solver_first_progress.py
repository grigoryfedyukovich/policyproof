#!/usr/bin/env python3
"""Measure every sealed check/refinement on the same cohort, with full transitions."""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]
import proof_refinement_measurement as workflow  # noqa: E402
from direct_score import unconditional  # noqa: E402

CATEGORIES = ("TP", "TN", "FP", "FN", "ABSTAIN", "CONDITIONAL", "ERROR")


def normalize(items):
    return {
        r["id"]: {
            **r,
            "status": "ERROR"
            if r["status"] == "ERROR"
            else "COMMITTED"
            if r["answer"] in {"yes", "no"}
            else "ABSTAIN",
        }
        for r in items
    }


def transitions(before, after):
    a = {r["id"]: r for r in before["rows"]}
    b = {r["id"]: r for r in after["rows"]}
    if set(a) != set(b):
        raise ValueError("Stage transition cohorts differ")
    cells = Counter((a[i]["category"], b[i]["category"]) for i in a)
    changed = [
        {"id": i, "before": a[i]["category"], "after": b[i]["category"]}
        for i in a
        if a[i]["category"] != b[i]["category"]
    ]

    def count(source, target):
        return sum(n for (x, y), n in cells.items() if x in source and y in target)

    return {
        "matrix": {x: {y: cells[(x, y)] for y in CATEGORIES} for x in CATEGORIES},
        "changed_items": changed,
        "abstain_to_correct": count({"ABSTAIN"}, {"TP", "TN"}),
        "errors_to_abstain": count({"FP", "FN"}, {"ABSTAIN"}),
        "errors_corrected": count({"FP"}, {"TN"}) + count({"FN"}, {"TP"}),
        "correct_to_abstain": count({"TP", "TN"}, {"ABSTAIN"}),
        "correct_to_wrong": count({"TP", "TN"}, {"FP", "FN"}),
        "abstain_to_wrong": count({"ABSTAIN"}, {"FP", "FN"}),
        "previous_correct_retained": count({"TP", "TN"}, {"TP", "TN"}),
        "net_correct": after["correct"] - before["correct"],
        "net_wrong": after["wrong"] - before["wrong"],
        "net_answers": after["committed"] - before["committed"],
    }


def measure(stages, annotations, baseline=None):
    ids = None
    for stage in stages:
        rows = stage["freeze"]["items"]
        found = {r["id"] for r in rows}
        if len(found) != len(rows) or ids is not None and found != ids:
            raise ValueError("Every stage must cover exactly the same whole cohort")
        ids = found
    reports = []
    previous = None
    replies = 0
    for stage in stages:
        score, conditional = unconditional(normalize(stage["freeze"]["items"]), annotations)
        replies += stage.get("new_replies", 0)
        entry = {
            "stage": stage["stage"],
            "label": stage["label"],
            "kind": stage.get("kind", "refinement"),
            "new_replies": stage.get("new_replies", 0),
            "cumulative_replies": replies,
            "unconditional": score,
            "conditional_items_separate": len(conditional),
            "all_item_states": dict(Counter(r["status"] for r in stage["freeze"]["items"])),
            "frozen_sha256": stage["sha256"],
        }
        if previous is not None:
            entry["from_previous"] = transitions(previous, score)
        reports.append(entry)
        previous = score
    baseline_score = None
    if baseline:
        if {r["id"] for r in baseline["items"]} != ids:
            raise ValueError("Baseline cohort differs")
        baseline_score, _ = unconditional(normalize(baseline["items"]), annotations)
        for r in reports:
            r["from_september"] = transitions(baseline_score, r["unconditional"])
    return {
        "qualification": "Adaptive development; provisional answers, not source-faithfulness certificates. First-check recorded seeds reuse historical model work; new-reply counts are not fresh-generation cost estimates. Refinement improvements are measured, never assumed.",
        "cohort_items": len(ids or []),
        "baseline": baseline_score,
        "stages": reports,
    }


def render(report):
    lines = [
        "# Check-by-check and refinement-by-refinement statistics",
        "",
        "All stages use the same unconditional cohort. Conditional and other items remain separate. Answers are provisional. Initial recorded seeds are not a fresh one-call translation experiment.",
        "",
        "| Stage | TP | TN | FP | FN | Abstain | Error | Answers | Coverage | Accuracy | Correct/wrong | New replies |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    entries = []
    if report["baseline"]:
        entries.append(("September", report["baseline"], 0))
    entries += [(s["label"], s["unconditional"], s["new_replies"]) for s in report["stages"]]
    for label, r, replies in entries:
        c = r["counts"]
        ratio = (
            f"{r['correct_wrong_ratio']:.2f}"
            if r["correct_wrong_ratio"] is not None
            else r["ratio_status"]
        )
        accuracy = (
            f"{r['selective_accuracy']:.2%}" if r["selective_accuracy"] is not None else "undefined"
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    label,
                    *[str(c.get(k, 0)) for k in ("TP", "TN", "FP", "FN", "ABSTAIN", "ERROR")],
                    str(r["committed"]),
                    f"{r['coverage']:.2%}",
                    accuracy,
                    ratio,
                    str(replies),
                ]
            )
            + " |"
        )
    for stage in report["stages"]:
        if "from_previous" not in stage:
            continue
        t = stage["from_previous"]
        lines += [
            "",
            "## " + stage["label"] + " — transitions from the previous check",
            "",
            f"Abstain → correct: {t['abstain_to_correct']}; wrong → abstain: {t['errors_to_abstain']}; wrong → correct: {t['errors_corrected']}; correct → abstain: {t['correct_to_abstain']}; correct → wrong: {t['correct_to_wrong']}; abstain → wrong: {t['abstain_to_wrong']}.",
            "",
            "| Before / after | " + " | ".join(CATEGORIES) + " |",
            "|---|" + "---:|" * len(CATEGORIES),
        ]
        for a in CATEGORIES:
            lines.append(
                "| " + a + " | " + " | ".join(str(t["matrix"][a][b]) for b in CATEGORIES) + " |"
            )
        lines += [
            "",
            f"Net correct {t['net_correct']:+d}; net wrong {t['net_wrong']:+d}; net answers {t['net_answers']:+d}.",
        ]
    return "\n".join(lines) + "\n"


def score_run(run, annotations_path, baseline_path=None):
    state, inputs, pool = workflow.verify(run)
    stages = []
    for h in state["history"]:
        p = run / h["path"]
        f = workflow.read(p)
        if hashlib.sha256(p.read_bytes()).hexdigest() != h["sha256"]:
            raise ValueError("Historical freeze changed")
        if {r["id"] for r in f["items"]} != set(inputs):
            raise ValueError("Frozen cohort changed")
        stages.append({**h, "freeze": f})
    baseline = workflow.read(baseline_path) if baseline_path else None
    if baseline and {r["id"] for r in baseline["items"]} != set(inputs):
        raise ValueError("Baseline cohort differs")
    # First evaluator access is after source, cohort, raw first receipts and freezes.
    annotations = workflow.read(annotations_path)
    result = measure(stages, annotations, baseline)
    result["annotations_sha256"] = hashlib.sha256(annotations_path.read_bytes()).hexdigest()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--baseline-freeze", type=Path)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--markdown", type=Path)
    a = p.parse_args()
    r = score_run(a.run, a.annotations, a.baseline_freeze)
    workflow.immutable(a.report, r)
    if a.markdown:
        if a.markdown.exists():
            raise ValueError("Use a new Markdown report path")
        a.markdown.write_text(render(r))
    print(render(r))


if __name__ == "__main__":
    main()
