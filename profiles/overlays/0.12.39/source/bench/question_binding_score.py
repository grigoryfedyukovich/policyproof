#!/usr/bin/env python3
"""Score each frozen signed-binding check while retaining the closed parent."""

from __future__ import annotations

import argparse
from pathlib import Path

import question_binding_measurement as workflow
import solver_first_progress as progress
from direct_score import unconditional


def score_run(run, annotations_path):
    state, inputs, groups, definition = workflow.verify(run)
    if state["completed_stage"] < 0:
        raise ValueError("Freeze the whole new-method cohort before evaluator access")
    parent_state = workflow.read(run / "parent/state.json")
    old_stages = []
    ids = set(workflow.parent_api.flatten(groups))
    for h in parent_state["history"]:
        frozen = workflow.read(workflow.parent_api.safe_path(run / "parent", h["path"]))
        if (
            len(frozen["items"]) != len(ids)
            or {r["id"] for r in frozen["items"]} != ids
            or workflow.sha(workflow.parent_api.safe_path(run / "parent", h["path"])) != h["sha256"]
        ):
            raise ValueError("Closed parent cohort/freeze differs")
        old_stages.append({**h, "freeze": frozen})
    baseline = None
    if definition["baseline_freeze_sha256"] is not None:
        path = run / "parent/baseline.json"
        if workflow.sha(path) != definition["baseline_freeze_sha256"]:
            raise ValueError("Registered September comparison changed")
        baseline = workflow.read(path)
        if len(baseline["items"]) != len(ids) or {r["id"] for r in baseline["items"]} != ids:
            raise ValueError("Baseline comparison cohort differs")
    # First evaluator access follows BOTH view freezes and all provenance checks.
    annotations = workflow.read(annotations_path)
    parent = progress.measure(old_stages, annotations, baseline)
    previous = parent["stages"][-1]["unconditional"]
    cumulative = definition["prior_first_replies"]
    stages = []
    for h in state["history"]:
        frozen, fallback = workflow.read(run / h["path"]), workflow.read(run / h["fallback_path"])
        score, conditional = unconditional(progress.normalize(frozen["items"]), annotations)
        alternative, separate = unconditional(progress.normalize(fallback["items"]), annotations)
        cumulative += h["new_replies"]
        result = {
            "method_stage": h["method_stage"],
            "label": "Signed-target first check"
            if h["method_stage"] == 0
            else "After signed-target refinement 1",
            "new_replies": h["new_replies"],
            "cumulative_replies_including_parent": cumulative,
            "unconditional": score,
            "conditional_items_separate": len(conditional),
            "frozen_sha256": h["sha256"],
            "from_previous_actual_check": progress.transitions(previous, score),
            "all_item_states": {
                k: sum(r["status"] == k for r in frozen["items"])
                for k in {r["status"] for r in frozen["items"]}
            },
            "execution_fallback": {
                "new_replies": 0,
                "unconditional": alternative,
                "conditional_items_separate": len(separate),
                "frozen_sha256": h["fallback_sha256"],
                "from_compiled": progress.transitions(score, alternative),
                "qualification": "Separate reuse of inherited SAT after an unexecutable new binding only; never a new semantic success or an override of abstention",
            },
        }
        if parent["baseline"]:
            result["from_september"] = progress.transitions(parent["baseline"], score)
        stages.append(result)
        previous = score
    return {
        "qualification": definition["qualification"],
        "method_id": workflow.METHOD_ID,
        "parent_closed_budget": {
            "completed": definition["parent_closed_round"],
            "maximum": definition["parent_registered_maximum"],
        },
        "prior_first_replies": definition["prior_first_replies"],
        "maximum_new_method_refinements": workflow.MAX_REFINEMENTS,
        "parent_actual": parent,
        "stages": stages,
        "annotations_sha256": workflow.sha(annotations_path),
        "no_automatic_promotion_or_label_based_binding_selection": True,
    }


def render(report):
    text = progress.render(report["parent_actual"])
    text += "\n## Registered signed-target method on the same exposed cohort\n\n"
    text += report["qualification"] + ". The closed parent budget is unchanged.\n\n"
    text += "| New-method check | TP | TN | FP | FN | Abstain | Error | Answers | Coverage | Accuracy | Correct/wrong | New replies | Cumulative replies including parent |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
    for stage in report["stages"]:
        for label, score, replies in (
            (stage["label"], stage["unconditional"], stage["new_replies"]),
            (
                stage["label"] + " — execution-fallback view",
                stage["execution_fallback"]["unconditional"],
                0,
            ),
        ):
            accuracy = (
                f"{score['selective_accuracy']:.2%}"
                if score["selective_accuracy"] is not None
                else "undefined"
            )
            ratio = (
                f"{score['correct_wrong_ratio']:.2f}"
                if score["correct_wrong_ratio"] is not None
                else score["ratio_status"]
            )
            text += (
                "| "
                + " | ".join(
                    [
                        label,
                        *[
                            str(score["counts"].get(k, 0))
                            for k in ("TP", "TN", "FP", "FN", "ABSTAIN", "ERROR")
                        ],
                        str(score["committed"]),
                        f"{score['coverage']:.2%}",
                        accuracy,
                        ratio,
                        str(replies),
                        str(stage["cumulative_replies_including_parent"]),
                    ]
                )
                + " |\n"
            )
    for stage in report["stages"]:
        t = stage["from_previous_actual_check"]
        text += f"\n{stage['label']}: abstain→correct {t['abstain_to_correct']}; wrong→abstain {t['errors_to_abstain']}; wrong→correct {t['errors_corrected']}; correct→abstain {t['correct_to_abstain']}; correct→wrong {t['correct_to_wrong']}; abstain→wrong {t['abstain_to_wrong']}. Net correct {t['net_correct']:+d}, wrong {t['net_wrong']:+d}, answers {t['net_answers']:+d}.\n"
        text += "\nThe full matrix also exposes transitions to/from execution errors.\n\n"
        text += "| Before / after | " + " | ".join(progress.CATEGORIES) + " |\n"
        text += "|---|" + "---:|" * len(progress.CATEGORIES) + "\n"
        for before in progress.CATEGORIES:
            text += (
                "| "
                + before
                + " | "
                + " | ".join(str(t["matrix"][before][after]) for after in progress.CATEGORIES)
                + " |\n"
            )
    text += "\nBoth views reuse the same first replies. Formal consistency/equivalence does not certify English meaning. No numerical result alone promotes a translation.\n"
    return text


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--markdown", type=Path)
    a = p.parse_args()
    result = score_run(a.run, a.annotations)
    workflow.immutable(a.report, result)
    if a.markdown:
        if a.markdown.exists():
            raise ValueError("Use a fresh report filename")
        a.markdown.write_text(render(result))
    print(render(result))


if __name__ == "__main__":
    main()
