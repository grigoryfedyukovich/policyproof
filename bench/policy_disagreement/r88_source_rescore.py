"""Replay sealed R8.8c admissions under the original and source-aligned references."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import r88_source_reference as reference
from . import r88c_run as run
from . import r88c_score as score
from . import r88c_trial as trial
from .study import file_hash, read, write
from .witness import cedar_domain

ARMS = ("control", "witness")
METHOD = "sol_revised"
FEEDBACK_PROTOCOL = "policyproof-r88-clearance-reader-feedback-v1"


def locked_feedback(feedback, policies):
    study = feedback / "study"
    admissions = study / "admission.json"
    original_score = feedback / "score-3.12.json"
    if original_score.read_bytes() != (feedback / "score-3.14.json").read_bytes():
        raise ValueError("archived feedback scores differ across Python runtimes")
    data, sealed_score = read(admissions), read(original_score)
    freeze = read(study / "freeze.json")
    capture = study / "capture-lock.json"
    if (
        data["protocol"] != FEEDBACK_PROTOCOL
        or data["freeze_sha256"] != file_hash(study / "freeze.json")
        or data["capture_lock_sha256"] != file_hash(capture)
        or read(capture)
        != {phase: file_hash(run.receipt(study, phase)) for phase in freeze["schedule"]}
        or read(study / "admission-lock.json") != {"admission_sha256": file_hash(admissions)}
        or sealed_score["admission_sha256"] != file_hash(admissions)
        or data["families"].keys() != freeze["slots"].keys()
    ):
        raise ValueError("feedback admission does not bind to the archived study")
    choices = {}
    for family, arms in data["families"].items():
        baseline = policies["author-sol"][family]
        original = baseline["original"]
        if arms.keys() != set(ARMS) or not trial.reviewable(original):
            raise ValueError("feedback does not cover the registered scope cases")
        choices[family] = {}
        for arm, selected in arms.items():
            item = selected["admission"]
            if item["original"] != original:
                raise ValueError("feedback changed the original author assessment")
            if item["revised"]["status"] == "accepted":
                if (
                    item["revised"]
                    != original
                    | {"status": "accepted", "formula": original["unchecked"]["formula"]}
                    or (item["source_audit"] or {}).get("status") != "explained"
                ):
                    raise ValueError(
                        "feedback released a formula without the sealed source explanation"
                    )
            elif item["revised"] != original:
                raise ValueError("feedback changed a withheld author submission")
            choices[family][arm] = item
    return choices, sealed_score


def study_scores(policies, stages, references, choices, domain):
    def evaluate(family, sol):
        return score.score_family(
            family,
            {"luna": policies["author-luna"][family], "sol": sol},
            references[family],
            stages,
            domain,
        )

    initial = {family: evaluate(family, row) for family, row in policies["author-sol"].items()}
    return {"archived": initial} | {
        arm: initial | {family: evaluate(family, rows[arm]) for family, rows in choices.items()}
        for arm in ARMS
    }


def summary(rows, baseline):
    fixed = score.totals(row["fixed"][METHOD]["all_profiles"] for row in rows.values())
    narrative = score.totals(row["narrative_outcomes"][METHOD] for row in rows.values())
    regressions = {
        family: row["regressions"]["sol"]
        for family, row in rows.items()
        if (
            baseline[family]["fixed"][METHOD]["status"] != "accepted"
            and row["fixed"][METHOD]["status"] == "accepted"
        )
    }
    return {
        "exact_policies": sum(row["fixed"][METHOD]["exact"] for row in rows.values()),
        "fixed_profiles": fixed,
        "correct_narratives": narrative.get("correct", 0),
        "narrative_outcomes": narrative,
        "newly_admitted_exact": sum(
            rows[family]["fixed"][METHOD]["exact"] for family in regressions
        ),
        "newly_admitted_inexact": sum(
            row["newly_admitted_inexact"] for row in regressions.values()
        ),
        "new_false_allows": sum(row["new_false_allows"] for row in regressions.values()),
        "new_false_denials": sum(row["new_false_denials"] for row in regressions.values()),
        "new_admissions": regressions,
    }


def narrative_sensitivity(frozen, revised):
    changed = {}
    for family, old in frozen.items():
        for case, before in old["requests"].items():
            after = revised[family]["requests"][case]
            if any(before[key] != after[key] for key in ("answers", "formal", "routes")):
                raise ValueError("changing the reference changed a saved verdict or route")
            if before["expected"] != after["expected"]:
                verdict = before["answers"][METHOD]
                changed[case] = {
                    "before": before["expected"],
                    "after": after["expected"],
                    "verdict": verdict,
                    "route": before["routes"][METHOD],
                    "formerly_correct": verdict == before["expected"],
                    "revised_correct": verdict == after["expected"],
                }
    return changed


def replay(archive, feedback, review, version):
    panel_path, policies, stages = run.sealed(archive)
    manifest, original, aligned = reference.load(panel_path, review, version)
    choices, sealed_feedback = locked_feedback(feedback, policies)
    baseline_path = archive.parent / "live/score-3.12.json"
    baseline = read(baseline_path)
    if any(
        baseline[f"{key.replace('-', '_')}_sha256"] != file_hash(archive / f"{key}.json")
        for key in ("freeze", "execution-lock", "policy-lock", "narrative-lock")
    ):
        raise ValueError("archived scoring baseline does not match the trial")
    domain = cedar_domain()
    frozen = study_scores(policies, stages, original, choices, domain)
    revised = study_scores(policies, stages, aligned, choices, domain)
    frozen_counts = {arm: summary(rows, frozen["archived"]) for arm, rows in frozen.items()}
    aligned_counts = {arm: summary(rows, revised["archived"]) for arm, rows in revised.items()}
    if (
        frozen_counts["archived"]["exact_policies"] != baseline["primary_sol_exact"]["revised"]
        or frozen_counts["archived"]["correct_narratives"]
        != baseline["narrative_outcomes"][METHOD]["correct"]
    ):
        raise ValueError("frozen reference did not reproduce the archived Sol scores")
    for arm in ARMS:
        reproduced, recorded = frozen_counts[arm], sealed_feedback["summary"][arm]
        if (
            reproduced["exact_policies"] != recorded["archived_exact_total"]
            or reproduced["correct_narratives"] != recorded["archived_narrative_correct"]
            or any(
                reproduced[key] != recorded[key]
                for key in (
                    "newly_admitted_exact",
                    "newly_admitted_inexact",
                    "new_false_allows",
                    "new_false_denials",
                )
            )
        ):
            raise ValueError("frozen reference did not reproduce the feedback scores")
    sensitivity = {arm: narrative_sensitivity(frozen[arm], revised[arm]) for arm in frozen}
    expected_cases = {f"{reference.FAMILY}/{case}" for case in manifest["request_changes"]}
    if any(sensitivity[arm].keys() != expected_cases for arm in sensitivity):
        raise ValueError("replay changed a narrative label outside the reference version")
    return {
        "reference_version": manifest["version"],
        "reference_freeze_sha256": file_hash(version / "freeze.json"),
        "archive_freeze_sha256": file_hash(archive / "freeze.json"),
        "feedback_admission_lock_sha256": file_hash(feedback / "study/admission-lock.json"),
        "family_count": len(original),
        "request_count": manifest["request_count"],
        "new_study_model_calls": 0,
        "reference_changes": {
            "family": reference.FAMILY,
            "profiles": manifest["fixed_changes"],
            "requests": manifest["request_changes"],
        },
        "frozen_reference": frozen_counts,
        "source_aligned_reference": aligned_counts,
        "changed_request_score_by_arm": sensitivity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("feedback", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("version", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, replay(args.archive, args.feedback, args.review, args.version))


if __name__ == "__main__":
    main()
