#!/usr/bin/env python3
"""Score sealed shared-program cohorts; completion stays a separate encoding."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import shared_program_measurement as workflow
import solver_first_progress as progress
from direct_score import unconditional


def score_run(run, annotations_path, baseline_path=None):
    state, groups = workflow.verify(run)
    if not state["sealed"]:
        raise ValueError("Freeze every public item before evaluator access")
    ids = set(workflow.flatten(groups))
    stages = []
    for h in state["history"]:
        frozen = workflow.read(run / h["path"])
        if len(frozen["items"]) != len(ids) or {r["id"] for r in frozen["items"]} != ids:
            raise ValueError("Historical cohort differs")
        stages.append({**h, "freeze": frozen})
    completed = workflow.read(run / state["completion_freeze"])
    if len(completed["items"]) != len(ids) or {r["id"] for r in completed["items"]} != ids:
        raise ValueError("Completion cohort differs")
    if baseline_path and (
        state["baseline_freeze_sha256"] is None
        or workflow.sha(baseline_path) != state["baseline_freeze_sha256"]
    ):
        raise ValueError("Comparison baseline was not registered before construction")
    baseline = workflow.read(run / "baseline.json") if state["baseline_freeze_sha256"] else None
    if baseline and (
        len(baseline["items"]) != len(ids) or {r["id"] for r in baseline["items"]} != ids
    ):
        raise ValueError("Baseline cohort differs")
    # First annotation read follows request/archive/cache/history/freeze checks.
    annotations = workflow.read(annotations_path)
    report = progress.measure(stages, annotations, baseline)
    literal = report["stages"][-1]["unconditional"]
    alternative, conditional = unconditional(progress.normalize(completed["items"]), annotations)
    report["route_completion_hypothesis"] = {
        "stage": state["round"],
        "label": "Same construction reply with explicit route-completion assumptions",
        "new_replies": 0,
        "shared_first_replies": len(state["tasks"]),
        "frozen_sha256": state["completion_freeze_sha256"],
        "unconditional": alternative,
        "conditional_items_separate": len(conditional),
        "from_literal": progress.transitions(literal, alternative),
        "from_previous_actual_stage": progress.transitions(
            report["stages"][-2]["unconditional"], alternative
        ),
        "qualification": "Alternative encoding of the same first replies, not another refinement or an automatically selected winner",
    }
    if report["baseline"]:
        report["route_completion_hypothesis"]["from_september"] = progress.transitions(
            report["baseline"], alternative
        )
    report["annotations_sha256"] = hashlib.sha256(annotations_path.read_bytes()).hexdigest()
    return report


def render(report):
    text = progress.render(report)
    alternative = report["route_completion_hypothesis"]
    score = alternative["unconditional"]
    counts = score["counts"]
    text += "\n## Alternative encoding of the same construction replies\n\n"
    text += "Explicit route completion is a fallible hypothesis, not another model round or a promoted answer.\n\n"
    text += "| Encoding | TP | TN | FP | FN | Abstain | Error | Answers | Coverage | Accuracy |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
    accuracy = (
        f"{score['selective_accuracy']:.2%}"
        if score["selective_accuracy"] is not None
        else "undefined"
    )
    text += (
        "| Route-completed | "
        + " | ".join(str(counts.get(k, 0)) for k in ("TP", "TN", "FP", "FN", "ABSTAIN", "ERROR"))
        + f" | {score['committed']} | {score['coverage']:.2%} | {accuracy} |\n"
    )
    t = alternative["from_literal"]
    text += f"\nCompared with literal: abstain→correct {t['abstain_to_correct']}; wrong→abstain {t['errors_to_abstain']}; wrong→correct {t['errors_corrected']}; correct→abstain {t['correct_to_abstain']}; correct→wrong {t['correct_to_wrong']}; abstain→wrong {t['abstain_to_wrong']}.\n"
    return text


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--baseline-freeze", type=Path)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--markdown", type=Path)
    a = p.parse_args()
    report = score_run(a.run, a.annotations, a.baseline_freeze)
    workflow.immutable(a.report, report)
    if a.markdown:
        if a.markdown.exists():
            raise ValueError("Use a new report path")
        a.markdown.write_text(render(report))
    print(render(report))


if __name__ == "__main__":
    main()
