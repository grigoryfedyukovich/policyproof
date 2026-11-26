"""Plan one selective recovery per case and replay the plan without inference."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bench.portfolio_replay import BINARY, TERMINAL
from bench.roadmap_full_inputs import digest, read, seal

PROFILES = {
    "compact": ("R2", None, False),
    "compact_failure_recovery": ("R2", "N", False),
    "compact_coverage": ("R2", "N", True),
    "anchor": ("N", None, False),
    "anchor_failure_recovery": ("N", "R2", False),
    "anchor_coverage": ("N", "R2", True),
}
STAGES = {"N": "01-anchor", "R2": "04-matched-repeat"}
TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def recovery_queue(
    primary: Mapping[str, str],
    *,
    include_abstentions: bool = False,
    limit: int | None = None,
) -> tuple[str, ...]:
    """Freeze the eligible cases using terminal outcomes alone."""
    if any(answer not in TERMINAL for answer in primary.values()):
        raise ValueError("each primary case needs a terminal outcome")
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("recovery limit must be a nonnegative integer")
    failures = sorted(case for case, answer in primary.items() if answer == "failure")
    abstentions = (
        sorted(case for case, answer in primary.items() if answer == "abstain")
        if include_abstentions
        else []
    )
    return tuple((failures + abstentions)[:limit])


def resolve(primary: str, recovery: str | None = None) -> str:
    """Keep a binary primary. Keep the original status when recovery gives no binary."""
    if primary not in TERMINAL or recovery is not None and recovery not in TERMINAL:
        raise ValueError("cannot reduce a pending or unknown outcome")
    if primary not in BINARY and recovery is not None and recovery in BINARY:
        return recovery
    return primary


def _score(answers: Mapping[str, str], references: Mapping[str, str]) -> dict[str, int]:
    categories = {
        ("yes", "yes"): "TP",
        ("no", "no"): "TN",
        ("no", "yes"): "FP",
        ("yes", "no"): "FN",
    }
    counts = Counter(
        categories.get((reference, answers[case]), answers[case])
        for case, reference in references.items()
    )
    return {
        "cases": len(references),
        **{key: counts[key] for key in ("TP", "TN", "FP", "FN", "abstain", "failure")},
        "correct": counts["TP"] + counts["TN"],
        "wrong": counts["FP"] + counts["FN"],
    }


def _meter(stage: Mapping[str, Any]) -> dict[str, Any]:
    usage = stage["observed_usage"]
    return {
        "attempts": stage["attempted"],
        "attempts_with_input_usage": stage["observed_usage_rows"]["input_tokens"],
        **{key: usage[key] for key in TOKEN_FIELDS},
    }


def _recorded_cost(
    primary: str,
    secondary: str | None,
    queue: tuple[str, ...],
    stages: Mapping[str, Any],
    anchor: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    first = _meter(stages[STAGES[primary]])
    extra: dict[str, Any] = {"eligible_cases": len(queue)}
    if secondary == "N":
        costs = [anchor[case]["cost"] for case in queue]
        extra |= {key: sum(cost.get(key, 0) for cost in costs) for key in TOKEN_FIELDS}
        extra["attempts_with_input_usage"] = sum("input_tokens" in cost for cost in costs)
    elif secondary == "R2":
        extra["observed_original_full_batch_wave"] = _meter(stages[STAGES["R2"]])
    observed_sum = None
    if secondary != "R2":
        observed_sum = sum(
            first[key] + extra.get(key, 0) for key in ("input_tokens", "output_tokens")
        )
    return {"primary": first, "recovery": extra, "sum_recorded_input_and_output": observed_sum}


def replay(
    stopped: Mapping[str, Any],
    anchor: Mapping[str, Mapping[str, Any]],
    historical: Mapping[str, Mapping[str, Any]],
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    rows = stopped["by_case"]
    if rows.keys() != anchor.keys() or len(rows) != stopped["total_enrolled"]:
        raise ValueError("anchor receipts and stopped-run enrollment differ")
    candidates = {lane: {case: row[lane] for case, row in rows.items()} for lane in STAGES}
    if any(
        (row["result"] or {}).get("answer", "failure") != candidates["N"][case]
        for case, row in anchor.items()
    ):
        raise ValueError("anchor receipts and saved first outcomes differ")
    for lane in candidates.values():
        if any(answer not in TERMINAL for answer in lane.values()):
            raise ValueError("every enrolled case needs both saved terminal outcomes")

    published, settled, unresolved = {}, {}, set()
    for case, row in rows.items():
        if row["split"] != "dev":
            continue
        if row["published"] in BINARY:
            published[case] = row["published"]
        early = historical.get(row["index_id"], {}).get("original_source_reference")
        if early in BINARY:
            settled[case] = early
        elif early == "abstain":
            unresolved.add(case)

    summaries = {}
    for name, (primary, secondary, include_abstentions) in PROFILES.items():
        first = candidates[primary]
        queue = (
            recovery_queue(first, include_abstentions=include_abstentions, limit=limit)
            if secondary
            else ()
        )
        answers = dict(first)
        if secondary:
            answers.update(
                {case: resolve(first[case], candidates[secondary][case]) for case in queue}
            )
        changes = {case: answer for case, answer in answers.items() if answer != first[case]}
        summaries[name] = {
            "policy": {
                "primary": primary,
                "recovery": secondary,
                "include_abstentions": include_abstentions,
            },
            "recovery_case_ids": queue,
            "changes": changes,
            "published": _score(answers, published),
            "historical_source_settled": _score(answers, settled),
            "historical_source_holds": {
                "cases": len(unresolved),
                "binary_commitments": sum(answers[case] in BINARY for case in unresolved),
            },
            "cost": _recorded_cost(primary, secondary, queue, stopped["stages"], anchor),
        }
    return {
        "default_profile": "compact_failure_recovery",
        "recoveries_cap_per_profile": limit,
        "enrolled_cases": len(rows),
        "profiles": summaries,
        "mode": "offline replay of captured request groups and first attempts",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--historical", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-recoveries", type=int)
    args = parser.parse_args()
    stopped = args.run / "intermediate-results.json"
    receipts = args.run / "01-anchor" / "collection-citations-v2.json"
    result = replay(
        read(stopped),
        read(receipts)["outcomes"],
        read(args.historical)["by_development_id"],
        limit=args.max_recoveries,
    )
    result["input_sha256"] = {
        path.name: digest(path.read_bytes()) for path in (stopped, receipts, args.historical)
    }
    seal(args.output, result)


if __name__ == "__main__":
    main()
