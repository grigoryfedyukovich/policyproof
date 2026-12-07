"""Trace extras that outrank published conditions in the frozen source-context study."""

import argparse
from bisect import bisect_left
from collections import Counter
from pathlib import Path

from bench.portfolio_condition_context import ARMS
from bench.portfolio_condition_coverage import audit_case, frozen_evaluation
from bench.portfolio_condition_groups import _tag, _visible, groups
from bench.portfolio_condition_learning import CUES
from bench.roadmap_full_inputs import canonical, digest, read, seal


def competing_units(case, ranking, audited):
    policy = case["policy"]
    source_ids = {}
    positions = {key: idx for idx, key in enumerate(sorted(policy, key=lambda unit: int(unit[1:])))}
    for key in positions:
        source_ids.setdefault(policy[key], []).append(key)
    list_for = {}
    for index, group in enumerate(groups(policy)):
        if "list_cue" in group:
            members = group["member_ids"] + ([group["lead_in_id"]] if "lead_in_id" in group else [])
            list_for.update(dict.fromkeys(members, index))

    branches = {branch: {} for branch in case["fixed_answers"]}
    for branch, text, score in ranking:
        branches[branch][text] = score
    findings, pool, top = [], Counter(), Counter()
    for branch, ranked in branches.items():
        published = set(case["conditions"][branch])
        if not published:
            continue
        others = {text for key, items in case["conditions"].items() if key != branch for text in items}
        targets = [row for row in audited["conditions"] if row["branch"] == branch]
        gold_scores = sorted(row["score"] for row in targets)
        cutoff = sorted(ranked.values(), reverse=True)[len(published) - 1]
        reference_ids = {key for row in targets for key in row["source_unit_ids"]}
        reference_lists = {list_for[key] for key in reference_ids if key in list_for}
        for text, score in ranked.items():
            if text in published:
                continue
            ids = source_ids[text]
            tag = _tag(text) or "other"
            features = {f"tag/{tag[0] if tag.startswith('h') else tag}"}
            features.update(f"cue/{key}" for key, pattern in CUES.items() if pattern.search(_visible(text)))
            if text in others:
                features.add("published_in_other_branch")
            if any(list_for.get(key) in reference_lists for key in ids):
                features.add("same_explicit_list")
            distance = min(abs(positions[key] - positions[ref]) for key in ids for ref in reference_ids)
            if distance <= 2:
                features.add("within_two_source_units")
            pool.update(features | {"total"})
            if score < gold_scores[0]:
                continue
            in_top = score >= cutoff
            if in_top:
                top.update(features | {"total"})
            findings.append({
                "branch": branch, "source_unit_ids": ids, "text": text, "score": score,
                "features": sorted(features), "distance_to_published": distance,
                "can_enter_gold_count_cutoff": in_top,
                "strictly_outranked_published": bisect_left(gold_scores, score),
                "tied_published": gold_scores.count(score),
                "outranked_omissions": sum(row["score"] < score and row["outcome"] != "selected"
                                           for row in targets),
            })
    findings.sort(key=lambda row: (row["branch"], -row["score"], row["text"]))
    return findings, pool, top


def build(study_dir, coverage_dir, out):
    cases, rankings, model, frozen, hashes = frozen_evaluation(study_dir)
    summary_path, detail_path = (coverage_dir / name for name in ("summary.json", "cases.json"))
    coverage, details = read(summary_path), read(detail_path)
    if coverage["inputs_sha256"] != hashes or coverage["evaluation_sha256"] != frozen["evaluator_sha256"]:
        raise ValueError("coverage audit belongs to a different frozen study")
    summaries, traces, top_keys = {}, {}, {}
    for arm in ARMS:
        pool, top, burden = Counter(), Counter(), Counter()
        selected, all_cases = set(), {}
        threshold = model["arms"][arm]["threshold"]
        for case, ranking, audited in zip(cases, rankings, details[arm], strict=True):
            if audit_case(case, ranking[arm], threshold) != audited:
                raise ValueError(f"{arm} coverage record no longer matches the frozen ranking")
            rows, case_pool, case_top = competing_units(case, ranking[arm], audited)
            cid = case["id"]
            all_cases[cid] = rows
            pool.update(case_pool)
            top.update(case_top)
            burden[len(rows)] += 1
            selected.update((cid, row["branch"], row["text"]) for row in rows
                            if row["can_enter_gold_count_cutoff"])
            if sum(row["strictly_outranked_published"] for row in rows) != sum(
                row["higher_scoring_extras"] for row in audited["conditions"]
            ):
                raise ValueError(f"{arm} pair counts do not reconcile with the frozen audit")
        summaries[arm] = {
            "all_extras_on_published_branches": dict(pool), "extras_at_gold_count_cutoff": dict(top),
            "unique_extras_tied_with_or_above_a_published_condition": sum(k * n for k, n in burden.items()),
            "strict_inversion_pairs": sum(row["strictly_outranked_published"]
                                          for rows in all_cases.values() for row in rows),
            "cases_by_extras_to_remove_for_strict_separation": burden,
            "cases_requiring_at_most_five_removals": sum(n for k, n in burden.items() if k <= 5),
        }
        traces[arm], top_keys[arm] = all_cases, selected
    before, after = (top_keys[arm] for arm in ARMS)
    report = {
        "cases": len(cases), "evaluation_sha256": frozen["evaluator_sha256"], "inputs_sha256": hashes,
        "coverage_sha256": {path.name: digest(path.read_bytes()) for path in (summary_path, detail_path)},
        "arms": summaries,
        "paired_extras_at_gold_count_cutoff": {
            "shared": len(before & after), "unit_only": len(before - after), "context_only": len(after - before),
        },
        "scope": "Published-branch exact-text diagnostics. Extras can enter the gold-count cutoff on ties. "
                 "Removal counts describe strict within-branch separation with the published set known. "
                 "Source markers are observable features, and publication absence does not establish irrelevance.",
    }
    seal(out / "summary.json", report)
    seal(out / "competitors.json", traces)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--coverage", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(canonical(build(args.study, args.coverage, args.out)).decode())


if __name__ == "__main__":
    main()
