"""Explain frozen condition omissions using source coverage, rank, and threshold."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
from math import isfinite
from pathlib import Path

from bench.portfolio_condition_context import ARMS, PROTOCOL, _rank
from bench.portfolio_condition_learning import _measure, _read_split
from bench.roadmap_full_inputs import canonical, digest, read, seal


def audit_case(case, ranking, threshold):
    """Account for every exact published condition in its annotated branch."""
    scores = {branch: {} for branch in case["fixed_answers"]}
    for branch, text, score in ranking:
        if branch not in scores or text in scores[branch] or not isfinite(score):
            raise ValueError("invalid or duplicate ranked branch unit")
        scores[branch][text] = score
    if set(scores) != set(case["conditions"]) or not isfinite(threshold):
        raise ValueError("audit needs matching fixed and annotated branches and a finite threshold")

    locations = {}
    for source_id, text in case["policy"].items():
        locations.setdefault(text, []).append(source_id)
    rows, required_scores, extra_scores = [], [], []
    branch_thresholds_possible = True
    for branch, published in case["conditions"].items():
        required = set(published)
        scored = scores[branch]
        ordered = sorted(scored.values())
        extra = sorted(value for text, value in scored.items() if text not in required)
        present = sorted(scored[text] for text in required & scored.keys())
        required_scores.extend(present)
        extra_scores.extend(extra)
        branch_thresholds_possible &= len(present) == len(required) and (
            not present or not extra or present[0] > extra[-1]
        )
        for text in sorted(required):
            source_ids = locations.get(text, [])
            row = {"branch": branch, "condition": text, "source_unit_ids": source_ids,
                   "candidate_count": len(ordered), "branch_published_count": len(required)}
            if text not in scored:
                reason = "excluded_from_candidates" if source_ids else "absent_from_source"
            else:
                if not source_ids:
                    raise ValueError("ranked published condition has no original source unit")
                score = scored[text]
                best = len(ordered) - bisect_right(ordered, score) + 1
                worst = len(ordered) - bisect_left(ordered, score)
                if score >= threshold:
                    reason = "selected"
                elif best > len(required):
                    reason = "below_gold_count"
                elif worst > len(required):
                    reason = "tied_at_gold_count"
                else:
                    reason = "threshold_excluded_within_gold_count"
                row.update(score=score, rank_best=best, rank_worst=worst,
                           higher_scoring_extras=len(extra) - bisect_right(extra, score),
                           tied_extras=bisect_right(extra, score) - bisect_left(extra, score))
            rows.append(row | {"outcome": reason})

    lowest = min(required_scores, default=None)
    highest = max(extra_scores, default=None)
    if len(required_scores) != len(rows):
        separator = "published_candidate_missing"
    elif lowest is None or highest is None or lowest > highest:
        separator = "common_threshold_possible"
    elif branch_thresholds_possible:
        separator = "only_branch_thresholds_possible"
    else:
        separator = "within_branch_score_overlap"
    return {"case_id": case["id"], "threshold": threshold, "lowest_published_score": lowest,
            "highest_extra_score": highest, "separability": separator, "conditions": rows}


def frozen_evaluation(study_dir):
    paths = {name: study_dir / f"{name}.json" for name in ("registration", "fit", "results")}
    study, model, frozen = (read(path) for path in paths.values())
    hashes = {name: digest(path.read_bytes()) for name, path in paths.items()}
    split = study["splits"]["evaluation"]
    if (study["protocol"] != PROTOCOL or model["registration_sha256"] != hashes["registration"]
            or frozen["evaluator_sha256"] != split["sha256"]):
        raise ValueError("fit or results are detached from the registered source-context evaluation")
    cases = _read_split(study_dir, study, "evaluation")
    if len({case["id"] for case in cases}) != len(cases) or len(cases) != split["cases"]:
        raise ValueError("frozen case count or identity changed")
    ranks = [_rank(case, model["weights"]) for case in cases]
    return cases, ranks, model, frozen, hashes


def build(study_dir, out):
    cases, ranks, model, frozen, hashes = frozen_evaluation(study_dir)
    summaries, details = {}, {}
    for arm in ARMS:
        threshold = model["arms"][arm]["threshold"]
        score, records = _measure(cases, ranks, arm, threshold)
        summary = frozen["summary"][arm]
        saved = frozen["cases"][arm]
        if any(summary[key] != value for key, value in score.items()) or records != {
            case_id: {key: value for key, value in record.items() if key != "ranking"}
            for case_id, record in saved.items()
        }:
            raise ValueError(f"{arm} scores do not reproduce the saved evaluation")
        rows = [audit_case(case, rank[arm], threshold) for case, rank in zip(cases, ranks, strict=True)]
        counts = Counter(unit["outcome"] for row in rows for unit in row["conditions"])
        separators = Counter(row["separability"] for row in rows)
        if (counts["selected"] != score["counts"]["shared"]
                or counts.total() - counts["selected"] != score["counts"]["omitted"]
                or separators["common_threshold_possible"] != summary["cases_with_separating_threshold"]):
            raise ValueError(f"{arm} audit counts do not reconcile with the saved evaluation")
        summaries[arm] = {
            "threshold": threshold, "published_conditions": counts.total(),
            "outcomes": {key: counts[key] for key in (
                "selected", "absent_from_source", "excluded_from_candidates", "below_gold_count",
                "tied_at_gold_count", "threshold_excluded_within_gold_count",
            )},
            "case_threshold_feasibility": {key: separators[key] for key in (
                "published_candidate_missing", "common_threshold_possible",
                "only_branch_thresholds_possible", "within_branch_score_overlap",
            )},
        }
        details[arm] = rows

    report = {
        "cases": len(cases), "inputs_sha256": hashes, "evaluation_sha256": frozen["evaluator_sha256"],
        "scope": "Exact published condition text in each fixed branch. The known condition count and "
                 "threshold feasibility are diagnostic only. No fit or threshold selection is performed.",
        "arms": summaries,
    }
    seal(out / "summary.json", report)
    seal(out / "cases.json", details)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(canonical(build(args.study, args.out)).decode())


if __name__ == "__main__":
    main()
