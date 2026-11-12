"""Scoring helpers for the bounded V3.4.1 vs V3.4.2 reading comparison."""

from __future__ import annotations

from typing import Any, Literal

Answer = Literal["yes", "no", "abstain"]
Reference = Literal["yes", "no"]
Outcome = Literal["tp", "tn", "fp", "fn", "abstain", "operational_failure"]


def classify(answer: Answer, reference: Reference) -> Outcome:
    if answer == "abstain":
        return "abstain"
    if answer == "yes":
        return "tp" if reference == "yes" else "fp"
    return "tn" if reference == "no" else "fn"


def _counts(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts = {name: 0 for name in ("tp", "tn", "fp", "fn", "abstain", "operational_failure")}
    for row in rows:
        counts[_outcome(row, key)] += 1
    counts["correct"] = counts["tp"] + counts["tn"]
    counts["wrong"] = counts["fp"] + counts["fn"]
    counts["binary"] = counts["correct"] + counts["wrong"]
    return counts


def _outcome(row: dict[str, Any], key: str) -> Outcome:
    if row.get(key.replace("_answer", "_status")) == "operational_failure":
        return "operational_failure"
    return classify(row[key], row["reference"])


def score_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score original Boolean commitments and separately report scoped reading coverage."""

    ids = [row["case_id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("comparison case IDs must be unique")
    for row in rows:
        if row.get("reference") not in {"yes", "no"}:
            raise ValueError("comparison references must be frozen Boolean labels")
        for key in ("baseline_answer", "treatment_answer"):
            status = row.get(key.replace("_answer", "_status"))
            if status is not None and status not in {
                "binary",
                "model_abstention",
                "interpretation_abstention",
                "review_rejected",
                "operational_failure",
            }:
                raise ValueError("unknown comparison outcome status")
            if status == "operational_failure":
                if row.get(key) is not None:
                    raise ValueError("operational failures cannot carry an answer")
            elif row.get(key) not in {"yes", "no", "abstain"}:
                raise ValueError("comparison answers must be yes/no/abstain")
            elif status == "binary" and row[key] == "abstain":
                raise ValueError("binary outcome requires a binary answer")
            elif (
                status in {"model_abstention", "interpretation_abstention", "review_rejected"}
                and row[key] != "abstain"
            ):
                raise ValueError("abstention status cannot carry a binary answer")
        if (
            type(row.get("validated_binary_reading_count")) is not int
            or row["validated_binary_reading_count"] < 0
        ):
            raise ValueError("validated reading count must be a nonnegative integer")

    baseline = _counts(rows, "baseline_answer")
    treatment = _counts(rows, "treatment_answer")
    recovered = []
    lost_correct = []
    new_fp = []
    new_fn = []
    useful_scoped = []
    for row in rows:
        before = _outcome(row, "baseline_answer")
        after = _outcome(row, "treatment_answer")
        if before == "abstain" and after in {"tp", "tn"}:
            recovered.append(row["case_id"])
        if before in {"tp", "tn"} and after not in {"tp", "tn"}:
            lost_correct.append(row["case_id"])
        if after == "fp" and before != "fp":
            new_fp.append(row["case_id"])
        if after == "fn" and before != "fn":
            new_fn.append(row["case_id"])
        if before == "abstain" and row["validated_binary_reading_count"] > 0:
            useful_scoped.append(row["case_id"])

    return {
        "denominator": len(rows),
        "baseline": baseline,
        "treatment": treatment,
        "recovered_abstentions": len(recovered),
        "recovered_abstention_case_ids": recovered,
        "lost_correct_commitments": len(lost_correct),
        "lost_correct_commitment_case_ids": lost_correct,
        "new_fp": len(new_fp),
        "new_fp_case_ids": new_fp,
        "new_fn": len(new_fn),
        "new_fn_case_ids": new_fn,
        "new_wrong_binary": len(set(new_fp + new_fn)),
        "useful_scoped_answer_cases_from_baseline_abstentions": len(useful_scoped),
        "useful_scoped_answer_case_ids": useful_scoped,
        "validated_binary_readings": sum(row["validated_binary_reading_count"] for row in rows),
        "scope_changed_primary_commitments": sum(
            row["treatment_answer"] in {"yes", "no"} and bool(row.get("scope_changed_primary"))
            for row in rows
        ),
        "operational_failure_cases": sum(
            bool(row.get("operational_failure"))
            or row.get("baseline_status") == "operational_failure"
            or row.get("treatment_status") == "operational_failure"
            for row in rows
        ),
    }
