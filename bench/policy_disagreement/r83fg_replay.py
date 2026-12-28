"""Reproduce the R8.3e joint outcomes and replay direct fallback without new sessions."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r83_portfolio as portfolio
from . import r83e_design as design
from . import r83e_trial as readers
from .study import file_hash, read, stable, write

FAILURES = {"timeout", "abstain"}
OUTCOMES = ("correct", "wrong", "unanswered")


def inputs(root):
    freeze, _ = readers.verified(root)
    lock = read(root / "selection-lock.json")
    expected = {"freeze.json", "dispatch-lock.json", "reader/sealed.json", "selections.json"}
    if lock.keys() != expected or any(file_hash(root / file) != sha for file, sha in lock.items()):
        raise ValueError("R8.3e selections differ from the registered lock")
    plan, prior, _ = design.inspected_controls(Path(freeze["offline"]))
    parent = Path(prior["archive"])
    archives, catalog, _ = portfolio.archive(parent)
    selected = read(root / "selections.json")
    if selected.keys() != catalog.keys() or any(
        selected[key]["random_split"]["vector"] not in plan["families"][key]["vectors"]
        for key in catalog
    ):
        raise ValueError("R8.3e baseline differs from its candidate inventory")
    return parent, archives, catalog, plan, prior, selected


def outcome_counts(rows, method):
    return dict(
        Counter(portfolio.classification(row["answers"][method], row["truth"]) for row in rows)
    )


def direct_fallback(mapping, solver_answer, archived_direct):
    if mapping not in FAILURES:
        return solver_answer, "formal" if solver_answer != "unanswered" else "unanswered"
    return archived_direct, "direct" if archived_direct != "unanswered" else "unanswered"


def audit(root):
    _, archives, catalog, plan, _, _ = inputs(root)
    live = readers.score(root)
    if stable(live) != (root / "score.json").read_bytes():
        raise ValueError("R8.3e live score failed to reproduce")
    offline = Path(read(root / "freeze.json")["offline"])
    old = read(offline / "score.json")
    oracle = read(Path(read(offline / "design.json")["prior"]) / "score.json")
    archived = portfolio.panel_data(archives)
    cases = {}
    for key, family in live["families"].items():
        info = catalog[key]
        _, _, _, custody, mapped = archived[info["cohort"]]
        for case_id, cell in family["narrative"].items():
            source = custody[case_id]
            if source["family"] != info["family"]:
                raise ValueError("narrative case attached to the wrong policy family")
            mapping, direct = mapped[f"map.{case_id}"], mapped[f"direct.{case_id}"]
            answers = cell["answers"] | {
                "oracle": oracle["families"][key]["narrative"][case_id]["answers"][
                    "oracle_expanded"
                ],
                "trusted_random": old["families"][key]["narrative"][case_id]["answers"][
                    "random_split"
                ],
            }
            if cell["mapping"] != mapping["status"] or answers["direct"] != (
                direct["verdict"] if direct["status"] == "accepted" else "unanswered"
            ):
                raise ValueError("mapping or direct verdict differs from archive")
            answers["direct_fallback"], source_tag = direct_fallback(
                mapping["status"],
                answers["random_split"],
                answers["direct"],
            )
            cases[f"{info['cohort']}-{case_id}"] = {
                "family": key,
                "case": case_id,
                "scenario": source["scenario"],
                "mapping_status": mapping["status"],
                "mapping_reason": mapping.get("reason"),
                "historical_direct_status": direct["status"],
                "answers": answers,
                "fallback_origin": source_tag,
                "truth": cell["expected"],
            }
    if len(cases) != 96 or Counter(row["mapping_status"] for row in cases.values()) != {
        "accepted": 86,
        "timeout": 7,
        "abstain": 3,
    }:
        raise ValueError("historical narrative or failure inventory differs")
    pair_table = {metric: dict.fromkeys(OUTCOMES, 0) for metric in OUTCOMES}
    common = Counter()
    for row in cases.values():
        direct, random = (
            portfolio.classification(row["answers"][name], row["truth"])
            for name in ("direct", "random_split")
        )
        pair_table[direct][random] += 1
        if direct != "unanswered" and random != "unanswered":
            common.update(
                {
                    "total": 1,
                    "direct_correct": direct == "correct",
                    "random_correct": random == "correct",
                }
            )
    singleton = {}
    for key, item in plan["families"].items():
        if len(item["vectors"]) == 1:
            rows = [row for row in cases.values() if row["family"] == key]
            singleton[key] = {
                "fixed_wrong": live["families"][key]["fixed"]["random_split"]["wrong"],
                "narrative_wrong": [
                    row["case"]
                    for row in rows
                    if row["answers"]["oracle"] not in ("unanswered", row["truth"])
                ],
            }
    if (
        sum(row["fixed_wrong"] for row in singleton.values()) != 21
        or sum(len(row["narrative_wrong"]) for row in singleton.values()) != 7
    ):
        raise ValueError("singleton attribution differs from the fixed oracle")
    methods = next(iter(cases.values()))["answers"]
    return {
        "cases": cases,
        "totals": {key: outcome_counts(cases.values(), key) for key in methods},
        "direct_vs_random": pair_table,
        "common_answered": dict(common),
        "singleton_attribution": singleton,
        "reader_counterfactuals": live["counterfactuals"],
        "reader_wrong_packets": live["wrong_reader_packets"],
        "baseline_sha256": file_hash(root / "selection-lock.json"),
        "new_native_sessions": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, audit(args.baseline))


if __name__ == "__main__":
    main()
