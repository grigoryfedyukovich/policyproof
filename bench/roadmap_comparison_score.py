"""Evaluator-only scoring for a paired, registered A/B/C/D roadmap run."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from itertools import combinations
from typing import Any

ARMS = ("A", "B", "C", "D")
REFERENCES = ("yes", "no", "hold", "unadjudicated")
OUTCOMES = ("yes", "no", "abstain", "failure")
BINARY = {"yes", "no"}
ASSESSMENTS = (
    "correct",
    "wrong",
    "abstain_binary",
    "appropriate_hold",
    "unsupported_commitment",
    "unadjudicated",
    "failure",
)
TRANSITIONS = (
    "failure",
    "unadjudicated",
    "reference_changed",
    "correct_commitment_lost",
    "unsupported_commitment",
    "abstention_recovered",
    "wrong_commitment_corrected",
    "grounding_only_support",
    "other",
)
RATE_FIELDS = {
    "binary_coverage": ("binary_commitments", "binary_reference_cases"),
    "correct_binary_coverage": ("correct", "binary_reference_cases"),
    "polarity_correct_coverage": ("polarity_correct", "binary_reference_cases"),
    "wrong_binary_coverage": ("wrong", "binary_reference_cases"),
    "selective_error": ("wrong", "binary_commitments"),
    "appropriate_hold_rate": ("appropriate_hold", "hold_reference_cases"),
    "unsupported_commitment_rate": ("unsupported_commitment", "case_count"),
    "failure_rate": ("failure", "case_count"),
    "grounded_correct_coverage": ("grounded_correct", "binary_reference_cases"),
}


def _register_cases(cases: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    registered: dict[str, dict[str, Any]] = {}
    for case in cases:
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip() or case_id in registered:
            raise ValueError(f"case IDs must be nonempty and unique: {case_id!r}")
        reference = case.get("reference", "unadjudicated")
        references = (
            dict(reference) if isinstance(reference, Mapping) else dict.fromkeys(ARMS, reference)
        )
        if set(references) != set(ARMS) or any(
            ref not in REFERENCES for ref in references.values()
        ):
            raise ValueError(f"invalid evaluator reference on {case_id}")
        cluster_id = case.get("cluster_id")
        if cluster_id is not None and (not isinstance(cluster_id, str) or not cluster_id.strip()):
            raise ValueError(f"invalid cluster ID on {case_id}")
        registered[case_id] = {"references": references, "cluster_id": cluster_id}
    return registered


def _cost(row: Mapping[str, Any], label: str) -> dict[str, int | float]:
    cost = row.get("cost", {})
    if not isinstance(cost, Mapping):
        raise ValueError(f"cost must be a mapping on {label}")
    normalized: dict[str, int | float] = {}
    for unit, value in sorted(cost.items(), key=lambda item: str(item[0])):
        if (
            not isinstance(unit, str)
            or not unit.strip()
            or type(value) not in (int, float)
            or value < 0
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            raise ValueError(f"invalid nonnegative finite cost for {unit!r} on {label}")
        normalized[unit] = value
    return normalized


def _assessment(outcome: str, reference: str, grounded: bool | None) -> str:
    if outcome == "failure":
        return "failure"
    if reference == "unadjudicated":
        return "unadjudicated"
    if reference == "hold":
        return "appropriate_hold" if outcome == "abstain" else "unsupported_commitment"
    if outcome == "abstain":
        return "abstain_binary"
    if outcome != reference:
        return "wrong"
    if grounded is False:
        return "unsupported_commitment"
    return "correct"


def _arm_row(row: Mapping[str, Any] | None, reference: str, *, label: str) -> dict[str, Any]:
    missing = row is None
    if row is None:
        row = {"outcome": "failure"}
    outcome = row.get("outcome")
    grounded = row.get("grounded")
    if outcome not in OUTCOMES:
        raise ValueError(f"invalid terminal outcome on {label}")
    if grounded is not None and (type(grounded) is not bool or outcome not in BINARY):
        raise ValueError(f"grounding applies only to binary commitments on {label}")
    return {
        "reference": reference,
        "outcome": outcome,
        "assessment": _assessment(outcome, reference, grounded),
        "grounded": grounded,
        "missing_result": missing,
        "cost": _cost(row, label),
    }


def _transition(before: Mapping[str, Any], after: Mapping[str, Any]) -> str:
    """Assign one category per pair, with failures and reference changes taking precedence."""
    start, end = before["assessment"], after["assessment"]
    if "failure" in (start, end):
        return "failure"
    if "unadjudicated" in (start, end):
        return "unadjudicated"
    if before["reference"] != after["reference"]:
        return "reference_changed"
    if (
        before["outcome"] == after["outcome"] == after["reference"]
        and before["grounded"] is not True
        and after["grounded"] is True
    ):
        return "grounding_only_support"
    if start == "correct" and end != "correct":
        return "correct_commitment_lost"
    if end == "unsupported_commitment":
        return "unsupported_commitment"
    if start == "abstain_binary" and end == "correct":
        return "abstention_recovered"
    if start == "wrong" and end == "correct":
        return "wrong_commitment_corrected"
    return "other"


def _divide(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _arm_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    refs = Counter(row["reference"] for row in rows)
    outcomes = Counter(row["outcome"] for row in rows)
    assessments = Counter(row["assessment"] for row in rows)
    metrics: dict[str, Any] = {
        **{name: assessments[name] for name in ASSESSMENTS},
        "case_count": len(rows),
        "binary_reference_cases": refs["yes"] + refs["no"],
        "hold_reference_cases": refs["hold"],
        "unadjudicated_reference_cases": refs["unadjudicated"],
        "binary_commitments": sum(
            row["reference"] in BINARY and row["outcome"] in BINARY for row in rows
        ),
        "polarity_correct": sum(row["outcome"] == row["reference"] for row in rows),
        "grounded_correct": sum(
            row["assessment"] == "correct" and row["grounded"] is True for row in rows
        ),
        "grounding_assessed": sum(row["grounded"] is not None for row in rows),
        "explicitly_ungrounded_commitments": sum(row["grounded"] is False for row in rows),
        "missing_results": sum(row["missing_result"] for row in rows),
        "reference_counts": {key: refs[key] for key in REFERENCES},
        "outcome_counts": {key: outcomes[key] for key in OUTCOMES},
    }
    for rate, (numerator, denominator) in RATE_FIELDS.items():
        metrics[rate] = _divide(metrics[numerator], metrics[denominator])
    return metrics


def _cost_summary(rows: list[dict[str, Any]], units: list[str]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[int | float]] = defaultdict(list)
    for row in rows:
        for unit, amount in row["cost"].items():
            grouped[unit].append(amount)
    result = {}
    for unit in units:
        amounts = grouped[unit]
        result[unit] = {
            "observed_cases": len(amounts),
            "missing_cases": len(rows) - len(amounts),
            "observed_total": sum(amounts) if amounts else None,
            "complete_total": sum(amounts) if len(amounts) == len(rows) else None,
        }
    return result


def _paired_cost(
    before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    units = {unit for row in before + after for unit in row["cost"]}
    result = {}
    for unit in sorted(units):
        both = [
            (start["cost"][unit], end["cost"][unit])
            for start, end in zip(before, after, strict=True)
            if unit in start["cost"] and unit in end["cost"]
        ]
        delta = sum(end - start for start, end in both) if both else None
        result[unit] = {
            "paired_cases": len(both),
            "missing_pairs": len(before) - len(both),
            "paired_before_total": sum(start for start, _ in both) if both else None,
            "paired_after_total": sum(end for _, end in both) if both else None,
            "observed_paired_delta": delta,
            "complete_delta": delta if len(both) == len(before) else None,
        }
    return result


def _group_cases(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    clusters: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        cluster = row["cluster_id"]
        key = ("case", row["case_id"]) if cluster is None else ("cluster", cluster)
        clusters[key].append(row)
    return list(clusters.values())


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _clusters(
    groups: list[list[dict[str, Any]]], before: str, after: str, contrast: str
) -> dict[str, Any]:
    """Give each cluster equal weight and pair rates within clusters."""
    differences: dict[str, list[float]] = defaultdict(list)
    transition_rates: dict[str, list[float]] = defaultdict(list)
    for rows in groups:
        start = _arm_metrics([row["arms"][before] for row in rows])
        end = _arm_metrics([row["arms"][after] for row in rows])
        for rate in RATE_FIELDS:
            if start[rate] is not None and end[rate] is not None:
                differences[rate].append(end[rate] - start[rate])
        counts = Counter(row["transitions"][contrast] for row in rows)
        for name in TRANSITIONS:
            transition_rates[name].append(counts[name] / len(rows))
    return {
        "cluster_count": len(groups),
        "equal_weight_rate_deltas": {
            name: {"value": _mean(differences[name]), "clusters": len(differences[name])}
            for name in RATE_FIELDS
        },
        "equal_weight_transition_rates": {
            name: _mean(transition_rates[name]) for name in TRANSITIONS
        },
    }


def score_roadmap_comparison(
    cases: Iterable[Mapping[str, Any]],
    arm_results: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """Score enrolled cases, including unresolved labels and absent terminal rows.

    Each evaluator case supplies a case_id, optional cluster_id, and an optional
    reference shared by all arms or an A–D mapping of references. Each terminal arm
    row supplies its outcome, optional evaluator grounding assessment, and optional
    cost amounts keyed by unit. Explicitly record zero cost where it is known.
    Explicitly ungrounded matches count under polarity correctness and unsupported
    commitments. Providing grounding for an unchanged correct polarity earns only
    the grounding transition category. Changed references retain both arm scores.
    """
    registered = _register_cases(cases)
    for arm, results in arm_results.items():
        if arm not in ARMS:
            raise ValueError(f"unexpected arm: {arm}")
        if set(results) - set(registered):
            raise ValueError(f"unexpected case IDs in arm {arm}")
        if any(not isinstance(row, Mapping) for row in results.values()):
            raise ValueError(f"invalid terminal row in arm {arm}")

    pairs = [(before, after, f"{after}-{before}") for before, after in combinations(ARMS, 2)]
    rows = []
    for case_id, case in registered.items():
        arms = {
            arm: _arm_row(
                arm_results.get(arm, {}).get(case_id),
                case["references"][arm],
                label=f"{arm}/{case_id}",
            )
            for arm in ARMS
        }
        rows.append(
            {
                "case_id": case_id,
                "cluster_id": case["cluster_id"],
                "arms": arms,
                "transitions": {
                    contrast: _transition(arms[before], arms[after])
                    for before, after, contrast in pairs
                },
            }
        )
    by_arm = {arm: [row["arms"][arm] for row in rows] for arm in ARMS}
    metrics = {arm: _arm_metrics(by_arm[arm]) for arm in ARMS}
    units = sorted(
        {unit for arm_rows in by_arm.values() for row in arm_rows for unit in row["cost"]}
    )
    groups = _group_cases(rows)
    contrasts: dict[str, Any] = {}
    for before, after, contrast in pairs:
        case_ids: dict[str, list[str]] = {name: [] for name in TRANSITIONS}
        for row in rows:
            case_ids[row["transitions"][contrast]].append(row["case_id"])
        contrasts[contrast] = {
            "before": before,
            "after": after,
            "case_count": len(rows),
            "transition_counts": {name: len(ids) for name, ids in case_ids.items()},
            "transition_case_ids": case_ids,
            "rate_deltas": {
                rate: metrics[after][rate] - metrics[before][rate]
                if metrics[after][rate] is not None and metrics[before][rate] is not None
                else None
                for rate in RATE_FIELDS
            },
            "clustered": _clusters(groups, before, after, contrast),
            "cost": _paired_cost(by_arm[before], by_arm[after]),
        }
    return {
        "format": "roadmap-comparison-score-v1",
        "case_count": len(rows),
        "arms": {arm: {**metrics[arm], "cost": _cost_summary(by_arm[arm], units)} for arm in ARMS},
        "contrasts": contrasts,
        "cases": rows,
    }
