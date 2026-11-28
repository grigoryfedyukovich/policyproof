"""Offline scoring for the frozen November 17 portfolio experiment."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from typing import Any, Literal, TypedDict, cast

from bench.portfolio_replay import BINARY, Answer, reduce_portfolio

CANDIDATE_LANES = ("N", "R", "R2", "B", "C")
REFERENCE_LANES = {"N": "N", "R": "N", "R2": "N", "B": "B", "C": "C"}
REFERENCE_PACKETS = ("N", "B", "C")
ADMISSION_LANES = CANDIDATE_LANES
SKIPPED = {"not_applicable", "not_run"}
REFERENCES = {"yes", "no", "hold", "unadjudicated"}
DISPOSITIONS = {"admit", "hold", "reject"}
CONFUSION = ("TP", "TN", "FP", "FN", "abstain", "failure")


class Policy(TypedDict):
    order: list[str]
    preserve_failures: bool
    admission: Literal["none", "additions", "all"]


def _policy(
    *order: str,
    preserve_failures: bool = False,
    admission: Literal["none", "additions", "all"] = "none",
) -> Policy:
    return {"order": list(order), "preserve_failures": preserve_failures, "admission": admission}


POLICIES: dict[str, Policy] = {
    "N": _policy("N", preserve_failures=True),
    "R": _policy("R", preserve_failures=True),
    "B": _policy("B", preserve_failures=True),
    "C": _policy("C", preserve_failures=True),
    "N>R": _policy("N", "R"),
    "N>R>R2": _policy("N", "R", "R2"),
    "N>B": _policy("N", "B"),
    "N>C": _policy("N", "C"),
    "N>B>C": _policy("N", "B", "C"),
    "B>N_keep_failure": _policy("B", "N", preserve_failures=True),
    "C>N_keep_failure": _policy("C", "N", preserve_failures=True),
    "C>B>N_keep_failure": _policy("C", "B", "N", preserve_failures=True),
    "N>R_admit_additions": _policy("N", "R", admission="additions"),
    "N>R>R2_admit_additions": _policy("N", "R", "R2", admission="additions"),
    "N>B_admit_additions": _policy("N", "B", admission="additions"),
    "N>C_admit_additions": _policy("N", "C", admission="additions"),
    "N>B>C_admit_additions": _policy("N", "B", "C", admission="additions"),
    "N>B>C_verify_all": _policy("N", "B", "C", admission="all"),
}

CaseRows = Mapping[str, Mapping[str, Any]]
Ledgers = Mapping[str, CaseRows]


def _terminal(row: Mapping[str, Any], allowed: set[str], field: str) -> tuple[str, str | None]:
    status = row.get("status")
    if not isinstance(status, str) or status in {"", "untouched", "pending"}:
        raise ValueError(f"expected terminal status, got {status!r}")
    result = row.get("result")
    if status != "completed":
        if result is not None:
            raise ValueError(f"failed terminal row carries a result: {status}")
        return status, None
    value = result.get(field) if isinstance(result, Mapping) else None
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"completed terminal row has invalid {field}: {value!r}")
    return status, value


def _metric(answer: Answer, reference: str) -> str:
    if answer == "failure":
        return "failure"
    if reference == "unadjudicated":
        return "unadjudicated"
    if reference == "hold":
        return "appropriate_hold" if answer == "abstain" else "commitment_on_hold"
    if answer == "yes":
        return "TP" if reference == "yes" else "FP"
    if answer == "no":
        return "TN" if reference == "no" else "FN"
    return "abstain"


def _confusion(outcomes: Iterable[str]) -> dict[str, int]:
    counts = Counter(outcomes)
    return {
        "case_count": counts.total(),
        **{key: counts[key] for key in CONFUSION},
        "correct": counts["TP"] + counts["TN"],
        "wrong": counts["FP"] + counts["FN"],
    }


def _source_metrics(rows: Iterable[tuple[Answer, str]]) -> dict[str, Any]:
    grouped: dict[str, list[str]] = defaultdict(list)
    for answer, reference in rows:
        key = "binary" if reference in BINARY else reference
        grouped[key].append(_metric(answer, reference))
    hold_counts = Counter(grouped["hold"])
    unknown_counts = Counter(grouped["unadjudicated"])
    return {
        "case_count": sum(map(len, grouped.values())),
        "binary": _confusion(grouped["binary"]),
        "hold": {
            "case_count": hold_counts.total(),
            **{
                key: hold_counts[key]
                for key in ("appropriate_hold", "commitment_on_hold", "failure")
            },
        },
        "unadjudicated": {
            "case_count": unknown_counts.total(),
            "failure": unknown_counts["failure"],
        },
    }


def _category(metric: str) -> str:
    if metric in {"TP", "TN"}:
        return "correct"
    if metric in {"FP", "FN"}:
        return "wrong"
    return metric


def _transitions(
    before: CaseRows, after: CaseRows, case_ids: Iterable[str], *, source_matched: bool = False
) -> dict[str, Any]:
    transitions: dict[str, list[str]] = defaultdict(list)
    reference_changes = []
    field = "source_matched_result" if source_matched else "published_result"
    for case_id in case_ids:
        old, new = before[case_id], after[case_id]
        if source_matched and old["source_reference"] != new["source_reference"]:
            reference_changes.append(case_id)
        key = f"{_category(old[field])}_to_{_category(new[field])}"
        transitions[key].append(case_id)
    return {
        "counts": {key: len(ids) for key, ids in transitions.items()},
        "case_ids": dict(transitions),
        **({"reference_changed_case_ids": reference_changes} if source_matched else {}),
    }


def _meter(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    totals: Counter[str] = Counter()
    observed: Counter[str] = Counter()
    row_count = 0
    for row in rows:
        cost = row.get("cost", {})
        if not isinstance(cost, Mapping):
            raise ValueError("terminal cost must be a mapping")
        row_count += 1
        for unit, amount in cost.items():
            if amount is None:
                continue
            if (
                not isinstance(unit, str)
                or not unit.strip()
                or type(amount) not in (int, float)
                or amount < 0
                or (isinstance(amount, float) and not math.isfinite(amount))
            ):
                raise ValueError(f"invalid cost observation {unit!r}: {amount!r}")
            totals[unit] += amount
            observed[unit] += 1
    return {
        unit: {
            "observed_total": totals[unit],
            "observed_rows": count,
            "registered_rows": row_count,
        }
        for unit, count in sorted(observed.items())
    }


def _candidate_union(
    ids: Iterable[str],
    published: Mapping[str, str],
    answers: Mapping[str, Mapping[str, Answer]],
    lanes: Sequence[str],
) -> dict[str, Any]:
    correct_by_polarity: dict[str, dict[str, list[str]]] = {"TP": {}, "TN": {}}
    for case_id in ids:
        matched = [lane for lane in lanes if answers[case_id][lane] == published[case_id]]
        if matched:
            polarity = "TP" if published[case_id] == "yes" else "TN"
            correct_by_polarity[polarity][case_id] = matched
    return {
        "TP": len(correct_by_polarity["TP"]),
        "TN": len(correct_by_polarity["TN"]),
        "correct": sum(map(len, correct_by_polarity.values())),
        "case_ids_by_polarity": correct_by_polarity,
    }


def evaluate(
    cases: CaseRows,
    labels: CaseRows,
    candidates: Ledgers,
    references: Ledgers,
    admissions: Ledgers,
    historical_sources: Mapping[str, str],
) -> dict[str, Any]:
    """Score registered terminal ledgers after label-blind policy selection.

    An independent reference follows the selected binary answer's evidence packet.
    Without a commitment, the policy's base packet supplies the source reference.
    Candidate and admission cost fields cover the corresponding offline slate.
    The runner accounts separately for the physical calls and acquisition.
    """
    ids = sorted(cases)
    registered = set(ids)
    if set(labels) != registered:
        raise ValueError("labels must include exactly the registered cases")
    if set(candidates) != set(CANDIDATE_LANES) or any(
        set(rows) != registered for rows in candidates.values()
    ):
        raise ValueError("all five candidate ledgers must cover every registered case")
    if set(references) != set(REFERENCE_PACKETS) or set(admissions) - set(ADMISSION_LANES):
        raise ValueError("unexpected or missing adjudication lanes")
    if (
        set(historical_sources) - registered
        or any(set(rows) - registered for rows in references.values())
        or any(set(rows) - registered for rows in admissions.values())
    ):
        raise ValueError("evaluator ledgers contain unregistered cases")

    answers: dict[str, dict[str, Answer]] = {}
    statuses: dict[str, dict[str, str]] = {}
    reviewed: dict[str, dict[str, tuple[str, str | None]]] = {}
    decisions = {}
    for case_id in ids:
        statuses[case_id], answers[case_id] = {}, {}
        for lane in CANDIDATE_LANES:
            status, answer = _terminal(
                candidates[lane][case_id], {"yes", "no", "abstain"}, "answer"
            )
            statuses[case_id][lane] = status
            answers[case_id][lane] = cast(Answer, answer or "failure")
        reviewed[case_id] = {
            lane: _terminal(admissions[lane][case_id], DISPOSITIONS, "decision")
            for lane in ADMISSION_LANES
            if case_id in admissions.get(lane, {})
        }
        if any(answers[case_id][lane] not in BINARY for lane in reviewed[case_id]):
            raise ValueError(f"admission receipt on nonbinary candidate: {case_id}")
        allowed = {lane: decision == "admit" for lane, (_, decision) in reviewed[case_id].items()}
        decisions[case_id] = {
            name: reduce_portfolio(
                answers[case_id],
                policy["order"],
                preserve_failures=policy["preserve_failures"],
                admissions=allowed if policy["admission"] != "none" else None,
                verify_base=policy["admission"] == "all",
            )
            for name, policy in POLICIES.items()
        }

    published = {case_id: labels[case_id]["published"] for case_id in ids}
    if any(ref not in REFERENCES for ref in published.values()):
        raise ValueError("invalid published label")
    by_split: dict[str, list[str]] = defaultdict(list)
    for case_id in ids:
        by_split[labels[case_id]["split"]].append(case_id)
    dev_ids = by_split.get("dev", [])
    binary_ids = [case_id for case_id in dev_ids if published[case_id] in BINARY]
    hold_ids = [case_id for case_id in dev_ids if published[case_id] == "hold"]
    preservation_ids = [case_id for case_id in ids if historical_sources.get(case_id) in BINARY]
    reference_by_case: dict[str, dict[str, str]] = {}
    for case_id in ids:
        reference_by_case[case_id] = {}
        for lane, ledger in references.items():
            ref = ledger.get(case_id, {}).get("answer", "unadjudicated")
            if ref not in REFERENCES:
                raise ValueError(f"invalid independent reference on {lane}/{case_id}")
            reference_by_case[case_id][lane] = ref

    def score_case(case_id: str, name: str, policy: Policy) -> dict[str, Any]:
        decision = decisions[case_id][name]
        reference_lane = REFERENCE_LANES[decision.selected_lane or policy["order"][0]]
        reference = reference_by_case[case_id][reference_lane]
        failed = next(
            (
                lane
                for lane in policy["order"]
                if answers[case_id][lane] == "failure" and statuses[case_id][lane] not in SKIPPED
            ),
            None,
        )
        old_ref = historical_sources.get(case_id)
        return {
            **asdict(decision),
            "source_reference_lane": reference_lane,
            "source_reference": reference,
            "source_matched_result": _metric(decision.answer, reference),
            "published_result": _metric(decision.answer, published[case_id]),
            "original_preservation_result": (
                _metric(decision.answer, cast(str, old_ref)) if old_ref in BINARY else None
            ),
            "first_candidate_failure": (
                {"lane": failed, "status": statuses[case_id][failed]} if failed else None
            ),
        }

    results = {}
    for name, policy in POLICIES.items():
        rows = {case_id: score_case(case_id, name, policy) for case_id in ids}
        first_failures: dict[str, list[str]] = defaultdict(list)
        for case_id, row in rows.items():
            failure = row["first_candidate_failure"]
            if failure:
                first_failures[f"{failure['lane']}:{failure['status']}"].append(case_id)
        hold_sources = _source_metrics((rows[case_id]["answer"], "hold") for case_id in hold_ids)
        admission_scope = {
            "none": [],
            "additions": policy["order"][1:],
            "all": policy["order"],
        }[policy["admission"]]
        results[name] = {
            "configuration": policy,
            "published_binary": _confusion(
                rows[case_id]["published_result"] for case_id in binary_ids
            ),
            "published_hold": hold_sources["hold"],
            "source_matched": _source_metrics(
                (row["answer"], row["source_reference"]) for row in rows.values()
            ),
            "source_matched_by_split": {
                split: _source_metrics(
                    (rows[case_id]["answer"], rows[case_id]["source_reference"])
                    for case_id in split_ids
                )
                for split, split_ids in by_split.items()
            },
            "original_preservation": _confusion(
                rows[case_id]["original_preservation_result"] for case_id in preservation_ids
            ),
            "candidate_union_published_binary": _candidate_union(
                binary_ids, published, answers, policy["order"]
            ),
            "selected_lane_counts": dict(
                Counter(
                    row["selected_lane"]
                    for row in rows.values()
                    if row["selected_lane"] is not None
                )
            ),
            "disagreement_case_ids": [case_id for case_id, row in rows.items() if row["conflict"]],
            "first_failure_buckets": dict(first_failures),
            "logical_candidate_cost": _meter(
                candidates[lane][case_id] for lane in policy["order"] for case_id in ids
            ),
            "logical_admission_cost": _meter(
                admissions[lane][case_id]
                for lane in admission_scope
                for case_id in ids
                if case_id in admissions.get(lane, {})
            ),
            "by_case": rows,
        }
    base = results["N"]["by_case"]
    for result in results.values():
        result["published_binary_vs_N"] = _transitions(base, result["by_case"], binary_ids)
        result["source_matched_vs_N"] = _transitions(
            base, result["by_case"], ids, source_matched=True
        )
    return {
        "format": "policyproof-live-portfolio-score-v1",
        "case_count": len(ids),
        "split_counts": {split: len(split_ids) for split, split_ids in by_split.items()},
        "published_binary_case_count": len(binary_ids),
        "published_hold_case_count": len(hold_ids),
        "original_preservation_case_count": len(preservation_ids),
        "candidate_union_published_binary": _candidate_union(
            binary_ids, published, answers, CANDIDATE_LANES
        ),
        "failure_buckets_by_lane": {
            lane: dict(
                Counter(
                    statuses[case_id][lane]
                    for case_id in ids
                    if answers[case_id][lane] == "failure"
                    and statuses[case_id][lane] not in SKIPPED
                )
            )
            for lane in CANDIDATE_LANES
        },
        "candidate_skip_counts": {
            lane: sum(statuses[case_id][lane] in SKIPPED for case_id in ids)
            for lane in CANDIDATE_LANES
        },
        "admission_dispositions_by_lane": {
            lane: dict(
                Counter(
                    reviewed[case_id].get(lane, ("missing", None))[1]
                    or reviewed[case_id].get(lane, ("missing", None))[0]
                    for case_id in ids
                    if answers[case_id][lane] in BINARY
                )
            )
            for lane in ADMISSION_LANES
        },
        "policies": results,
        "by_case": {
            case_id: {
                "index_id": labels[case_id].get("index_id"),
                "split": labels[case_id]["split"],
                "published": published[case_id],
                "historical_source": historical_sources.get(case_id),
                "answers": answers[case_id],
                "candidate_statuses": statuses[case_id],
                "references": reference_by_case[case_id],
                "admissions": {
                    lane: {"status": status, "decision": disposition}
                    for lane, (status, disposition) in reviewed[case_id].items()
                },
            }
            for case_id in ids
        },
    }
