"""Label-blind portfolio selection and evaluator-only replay on the frozen Fixed-106."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import permutations
from pathlib import Path
from typing import Any, Literal, cast
from zipfile import ZipFile

Answer = Literal["yes", "no", "abstain", "failure"]
BINARY = frozenset({"yes", "no"})
TERMINAL = BINARY | {"abstain", "failure"}
NEW_LANES = ("A", "B", "C", "D")
HISTORICAL_LANES = ("nov17", "A", "B", "C")
CONFUSION_FIELDS = ("TP", "TN", "FP", "FN", "abstain", "failure")


@dataclass(frozen=True)
class PortfolioDecision:
    answer: Answer
    selected_lane: str | None
    conflict: bool
    blocked_lanes: tuple[str, ...]
    reason: Literal["selected", "base_failure", "admission_blocked", "quorum_not_met", "no_binary"]


def reduce_portfolio(
    answers: Mapping[str, Answer],
    order: Sequence[str],
    *,
    preserve_failures: bool = False,
    quorum: int = 1,
    admissions: Mapping[str, bool] | None = None,
    verify_base: bool = False,
) -> PortfolioDecision:
    """Return the first eligible binary answer with quorum agreeing eligible votes.

    Order names the participating lanes, with the base first. For each participating
    lane, supply a terminal answer. Given an admission map, a missing or false entry
    blocks a binary answer, except that the base bypasses admission by default.
    Conflicts describe raw binary votes, including blocked candidates. A preserved
    base failure ends selection immediately. Otherwise, a pool with no qualifying
    binary answer yields abstention.
    """
    if isinstance(order, str) or not order or len(set(order)) != len(order):
        raise ValueError("order must specify a nonempty sequence of distinct lanes")
    if type(quorum) is not int or not 1 <= quorum <= len(order):
        raise ValueError("quorum must be a positive integer within the lane count")
    if (verify_base and admissions is None) or (
        admissions is not None and any(type(flag) is not bool for flag in admissions.values())
    ):
        raise ValueError("verification requires explicit boolean admission decisions")
    for lane in order:
        if answers.get(lane) not in TERMINAL:
            raise ValueError(f"missing or invalid terminal answer for lane {lane!r}")

    base = order[0]
    binary_lanes = tuple(lane for lane in order if answers[lane] in BINARY)
    conflict = len({answers[lane] for lane in binary_lanes}) > 1
    blocked = tuple(
        lane
        for lane in binary_lanes
        if admissions is not None
        and (verify_base or lane != base)
        and not admissions.get(lane, False)
    )
    if preserve_failures and answers[base] == "failure":
        return PortfolioDecision("failure", base, conflict, blocked, "base_failure")

    eligible = tuple(lane for lane in binary_lanes if lane not in blocked)
    votes = Counter(answers[lane] for lane in eligible)
    for lane in eligible:
        answer = answers[lane]
        if votes[answer] >= quorum:
            return PortfolioDecision(answer, lane, conflict, blocked, "selected")

    reason: Literal["quorum_not_met", "admission_blocked", "no_binary"] = "no_binary"
    if eligible:
        reason = "quorum_not_met"
    elif blocked:
        reason = "admission_blocked"
    return PortfolioDecision("abstain", None, conflict, blocked, reason)


def _category(answer: Answer, gold: str) -> str:
    if answer == "yes":
        return "TP" if gold == "yes" else "FP"
    if answer == "no":
        return "TN" if gold == "no" else "FN"
    return answer


def _metrics(categories: Sequence[str]) -> dict[str, int]:
    counts = Counter(categories)
    return {
        **{field: counts[field] for field in CONFUSION_FIELDS},
        "correct": counts["TP"] + counts["TN"],
        "wrong": counts["FP"] + counts["FN"],
    }


def _replay(
    rows: Mapping[str, Mapping[str, str]],
    order: tuple[str, ...],
    *,
    preserve_failures: bool = False,
    quorum: int = 1,
) -> dict[str, Any]:
    decisions = {
        case_id: reduce_portfolio(
            {lane: cast(Answer, row[lane]) for lane in order},
            order,
            preserve_failures=preserve_failures,
            quorum=quorum,
        )
        for case_id, row in rows.items()
    }
    cases = {}
    for case_id, decision in decisions.items():
        row = rows[case_id]
        cases[case_id] = {
            **asdict(decision),
            "base_answer": row[order[0]],
            "published_result": _category(decision.answer, row["gold"]),
        }
    return {
        "order": order,
        "preserve_failures": preserve_failures,
        "quorum": quorum,
        "metrics": _metrics([row["published_result"] for row in cases.values()]),
        "conflict_case_ids": [
            case_id for case_id, decision in decisions.items() if decision.conflict
        ],
        "selected_lane_counts": dict(
            Counter(
                decision.selected_lane
                for decision in decisions.values()
                if decision.selected_lane is not None
            )
        ),
        "by_case": cases,
    }


# Aggregate claims supplied in the experiment brief. Nov 17 + C was a deduction there.
BRIEF_EXPECTATIONS = {
    "C": (41, 27, 4, 1, 31, 2),
    "A+B": (40, 30, 5, 2, 29, 0),
    "A+B+C": (44, 31, 5, 2, 24, 0),
    "A+B+C+D": (44, 31, 5, 2, 24, 0),
    "C>B>A_keep_failure": (44, 31, 4, 1, 24, 2),
    "nov17>C": (47, 30, 5, 5, 19, 0),
}


def _bundle_parity(
    historical_rows: Mapping[str, Mapping[str, str]],
    evaluation: Mapping[str, Any],
    evaluator_labels: Mapping[str, Any],
) -> dict[str, Any]:
    """Match development IDs against the independent full-corpus score and labels."""
    by_case = {}
    for row in evaluation["score"]["cases"]:
        label = evaluator_labels[row["case_id"]]
        case_id = label["index_id"]
        if case_id not in historical_rows:
            continue
        if case_id in by_case:
            raise ValueError(f"duplicate development ID in score bundle: {case_id}")
        by_case[case_id] = {
            "published": label["published"],
            "outcomes": {lane: row["arms"][lane]["outcome"] for lane in NEW_LANES},
            "arm_references": {lane: row["arms"][lane]["reference"] for lane in NEW_LANES},
        }
    mismatches = {}
    for case_id, historical in historical_rows.items():
        bundle = by_case.get(case_id)
        if bundle is None:
            mismatches[case_id] = ["missing_case"]
            continue
        differences = [lane for lane in NEW_LANES if bundle["outcomes"][lane] != historical[lane]]
        if bundle["published"] != historical["gold"]:
            differences.append("gold")
        if differences:
            mismatches[case_id] = differences
    return {
        "matched_cases": len(historical_rows) - len(mismatches),
        "matched": not mismatches,
        "mismatches": mismatches,
        "references_by_case": {case_id: row["arm_references"] for case_id, row in by_case.items()},
    }


def _correction_parity(
    correction: Mapping[str, Any],
    rows: Mapping[str, Mapping[str, str]],
    configurations: Mapping[str, Any],
    order_checks: Mapping[str, Any],
    bundle_parity: Mapping[str, Any] | None,
) -> dict[str, Any]:
    expected = {}
    for case in correction["cases"]:
        case_id = case["index_id"]
        if case_id in expected:
            raise ValueError(f"duplicate development ID in correction archive: {case_id}")
        expected[case_id] = {"gold": case["published"], **case["outcomes"]}
    cases = {
        case_id: {field: row[field] for field in ("gold", *NEW_LANES)}
        for case_id, row in rows.items()
    }
    mismatches = [
        case_id
        for case_id in sorted(cases.keys() | expected.keys())
        if cases.get(case_id) != expected.get(case_id)
    ]
    metrics = {
        **{"+".join(lanes): counts for lanes, counts in correction["frozen_replay"].items()},
        **{
            f"A+B+C+D_quorum_{quorum}": counts
            for quorum, counts in correction["quorum_controls"].items()
        },
        "C>A_keep_failure": correction["exploratory_failure_retaining_rules"]["results"]["A"],
        "C>B>A_keep_failure": correction["exploratory_failure_retaining_rules"]["results"]["BA"],
        "nov17": correction["nov17_aggregate_independently_recomputed"],
        "nov17>C": correction["derived_from_supplied_historical_transitions"][
            "Nov17_first_C_fallback"
        ],
    }
    recovered = {
        case_id: row["gold"]
        for case_id, row in rows.items()
        if row["C"] == "abstain"
        and configurations["C>B>A_keep_failure"]["by_case"][case_id]["answer"] == row["gold"]
    }
    expected_recoveries = {
        case["index_id"]: case
        for case in correction["exploratory_failure_retaining_rules"]["C_abstention_recoveries"]
    }
    references_matched = None
    if bundle_parity is not None:
        references = bundle_parity["references_by_case"]
        references_matched = all(
            references.get(case_id, {}).get("C") == case["C_source_reference"]
            for case_id, case in expected_recoveries.items()
        )
    checks = {
        "case_outputs_and_labels": not mismatches,
        "all_24_new_arm_priorities_equal": correction["all_24_priorities_equal"]
        == all(
            not order["case_ids_changed_from_reference_order"]
            for order in order_checks["A+B+C+D"].values()
        ),
        "new_arm_conflicts": correction["new_arms_opposite_binary_conflicts"]
        == len(configurations["A+B+C+D"]["conflict_case_ids"]),
        "C_abstention_recoveries": recovered
        == {case_id: case["published"] for case_id, case in expected_recoveries.items()},
        **{
            name: all(
                configurations[name]["metrics"][field] == expected_count
                for field, expected_count in counts.items()
            )
            for name, counts in metrics.items()
        },
    }
    return {
        "matched": all(checks.values()) and references_matched is not False,
        "matched_cases": len(cases.keys() & expected.keys())
        - sum(case_id in cases and case_id in expected for case_id in mismatches),
        "case_ids_mismatched": mismatches,
        "checks": checks,
        "C_abstention_recovery_source_references_match_full_corpus_bundle": references_matched,
    }


def replay_historical(
    source: Mapping[str, Any],
    *,
    evaluation: Mapping[str, Any] | None = None,
    evaluator_labels: Mapping[str, Any] | None = None,
    correction: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Replay the fixed cohort, scoring published labels only after candidate selection."""
    if (evaluation is None) != (evaluator_labels is None):
        raise ValueError("full-corpus parity needs both evaluation and evaluator labels")
    rows = dict(sorted(source["by_development_id"].items()))
    if len(rows) != 106 or any(row["gold"] not in BINARY for row in rows.values()):
        raise ValueError("historical replay requires 106 published binary cases")

    single_lanes = {
        lane: _replay(rows, (lane,), preserve_failures=True)
        for lane in source["published_confusion"]
    }
    configurations = {
        **single_lanes,
        "A+B": _replay(rows, ("A", "B")),
        "B>A_keep_failure": _replay(rows, ("B", "A"), preserve_failures=True),
        "A+B+C": _replay(rows, ("A", "B", "C")),
        "A+B+C+D": _replay(rows, NEW_LANES),
        "A+C": _replay(rows, ("A", "C")),
        "B+C": _replay(rows, ("B", "C")),
        "C+D": _replay(rows, ("C", "D")),
        "C>A_keep_failure": _replay(rows, ("C", "A"), preserve_failures=True),
        "C>B>A_keep_failure": _replay(rows, ("C", "B", "A"), preserve_failures=True),
        **{
            f"A+B+C+D_quorum_{quorum}": _replay(rows, NEW_LANES, quorum=quorum)
            for quorum in (2, 3, 4)
        },
        "nov17>A": _replay(rows, ("nov17", "A")),
        "nov17>B": _replay(rows, ("nov17", "B")),
        "nov17>C": _replay(rows, ("nov17", "C")),
        "nov17>C_keep_failure": _replay(rows, ("nov17", "C"), preserve_failures=True),
        "nov17>C>A>B": _replay(rows, ("nov17", "C", "A", "B")),
        "A>nov17>B>C": _replay(rows, ("A", "nov17", "B", "C")),
        "nov17>C>A>B>D": _replay(rows, ("nov17", "C", "A", "B", "D")),
    }
    brief_parity = {
        name: all(
            configurations[name]["metrics"][field] == expected
            for field, expected in zip(CONFUSION_FIELDS, values, strict=True)
        )
        for name, values in BRIEF_EXPECTATIONS.items()
    }
    brief_parity["C>A_keep_failure"] = all(
        configurations["C>A_keep_failure"]["metrics"][field] == count
        for field, count in {"correct": 72, "wrong": 5, "failure": 2}.items()
    )
    brief_parity["A+B+C+D_quorum_2"] = all(
        configurations["A+B+C+D_quorum_2"]["metrics"][field] == count
        for field, count in {"correct": 65, "wrong": 7}.items()
    )

    correct_lanes_by_case = {
        case_id: [lane for lane in (*HISTORICAL_LANES, "D") if row[lane] == row["gold"]]
        for case_id, row in rows.items()
    }
    union = {}
    for pool in (("nov17", "C"), NEW_LANES, HISTORICAL_LANES, (*HISTORICAL_LANES, "D")):
        available = {
            case_id: rows[case_id]["gold"]
            for case_id, correct_lanes in correct_lanes_by_case.items()
            if set(correct_lanes).intersection(pool)
        }
        union["+".join(pool)] = {"case_count": len(available), **Counter(available.values())}

    order_checks = {}
    for pool in (NEW_LANES, HISTORICAL_LANES):
        reference = configurations["A+B+C+D" if pool == NEW_LANES else "nov17>C>A>B"]
        order_checks["+".join(pool)] = {
            ">".join(order): {
                "metrics": replay["metrics"],
                "case_ids_changed_from_reference_order": [
                    case_id
                    for case_id, row in replay["by_case"].items()
                    if row["answer"] != reference["by_case"][case_id]["answer"]
                ],
            }
            for order in permutations(pool)
            for replay in (_replay(rows, order),)
        }

    bundle_parity = (
        None
        if evaluation is None or evaluator_labels is None
        else _bundle_parity(rows, evaluation, evaluator_labels)
    )
    settled_rows = {
        case_id: row for case_id, row in rows.items() if row["original_source_reference"] in BINARY
    }
    settled_metrics = {
        name: _metrics(
            [
                _category(config["by_case"][case_id]["answer"], row["original_source_reference"])
                for case_id, row in settled_rows.items()
            ]
        )
        for name, config in configurations.items()
    }
    return {
        "format": "policyproof-portfolio-replay-v1",
        "case_count": len(rows),
        "configurations": configurations,
        "order_checks": order_checks,
        "published_candidate_union": union,
        "correct_lanes_by_case": correct_lanes_by_case,
        "unique_correct_case_ids": {
            lane: [
                case_id for case_id, correct in correct_lanes_by_case.items() if correct == [lane]
            ]
            for lane in (*HISTORICAL_LANES, "D")
        },
        "frozen_outputs_by_case": rows,
        "original_source_settled_cases": {
            "case_count": len(settled_rows),
            "case_ids": list(settled_rows),
            "metrics": settled_metrics,
        },
        "parity": {
            "historical_published_confusions": {
                lane: all(
                    single_lanes[lane]["metrics"][field] == expected.get(field, 0)
                    for field in CONFUSION_FIELDS
                )
                for lane, expected in source["published_confusion"].items()
            },
            "experiment_brief_aggregates": brief_parity,
            "full_corpus_score_bundle": bundle_parity,
            "correction_archive": None
            if correction is None
            else _correction_parity(correction, rows, configurations, order_checks, bundle_parity),
        },
    }


def read_correction_archive(path: Path) -> Mapping[str, Any]:
    with ZipFile(path) as archive:
        members = [
            name
            for name in archive.namelist()
            if Path(name).name == "portfolio_correction_and_replay.json"
            and "__MACOSX" not in Path(name).parts
        ]
        if len(members) != 1:
            raise ValueError("archive must contain one portfolio_correction_and_replay.json")
        return cast(Mapping[str, Any], json.loads(archive.read(members[0])))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("historical", type=Path)
    parser.add_argument("--evaluation", type=Path)
    parser.add_argument("--evaluator-labels", type=Path)
    parser.add_argument("--correction-archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.evaluation is None) != (args.evaluator_labels is None):
        parser.error("--evaluation and --evaluator-labels must be supplied together")
    result = replay_historical(
        json.loads(args.historical.read_bytes()),
        evaluation=json.loads(args.evaluation.read_bytes()) if args.evaluation else None,
        evaluator_labels=(
            json.loads(args.evaluator_labels.read_bytes()) if args.evaluator_labels else None
        ),
        correction=read_correction_archive(args.correction_archive)
        if args.correction_archive
        else None,
    )
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")
    parity = result["parity"]
    bundle = parity["full_corpus_score_bundle"]
    correction = parity["correction_archive"]
    return int(
        not all(parity["historical_published_confusions"].values())
        or not all(parity["experiment_brief_aggregates"].values())
        or (bundle is not None and not bundle["matched"])
        or (correction is not None and not correction["matched"])
    )


if __name__ == "__main__":
    raise SystemExit(main())
