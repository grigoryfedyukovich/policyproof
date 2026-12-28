"""Evaluate frozen fresh-policy methods on unseen profiles and narrative requests."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from .fresh_trial import ARMS, current_lock, prior_authors, sealed, verified
from .study import file_hash, read, write
from .witness import Theory, cedar_domain

METHODS = ("original", "uniform1", "uniform2", "solver1", "solver2", "reviewed")


def decisions(predictions, truth, baseline):
    if predictions is None:
        return {
            "correct": 0,
            "wrong": 0,
            "unanswered": len(truth),
            "exact": False,
            "corrected": 0,
            "regressed": 0,
        }
    errors = sum(predictions[i] != val for i, val in truth.items())
    corrected = regressed = 0
    if baseline is not None:
        corrected = sum(baseline[i] != val and predictions[i] == val for i, val in truth.items())
        regressed = sum(baseline[i] == val and predictions[i] != val for i, val in truth.items())
    return {
        "correct": len(truth) - errors,
        "wrong": errors,
        "unanswered": 0,
        "exact": errors == 0,
        "corrected": corrected,
        "regressed": regressed,
    }


def expected_answer(values):
    possible = set(values)
    if possible == {True}:
        return "yes"
    if possible == {False}:
        return "no"
    if possible == {False, True}:
        return "open"
    raise ValueError("a frozen request must have an admissible completion")


def evaluate_case(case, truth, models, direct, mapped, domain):
    expected = expected_answer(truth[i] for i in case["completion_indices"])
    if domain.possible(Theory(models["reviewed"]), case["facts"]).values != tuple(
        sorted({truth[i] for i in case["completion_indices"]})
    ):
        raise RuntimeError("reviewed formula mismatches the hidden qualified reference")
    outcomes = {
        "direct": direct.get("verdict", "unanswered")
        if direct["status"] == "accepted"
        else "unanswered"
    }
    for method in METHODS:
        expr = models[method]
        if expr is None or mapped["status"] != "accepted":
            outcomes[method] = "unanswered"
            continue
        possibilities = domain.possible(Theory(expr), mapped["facts"])
        outcomes[method] = (
            expected_answer(possibilities.values)
            if possibilities.status in ("decided", "open")
            else "unanswered"
        )
    classifications = {
        key: "unanswered" if value == "unanswered" else "correct" if value == expected else "wrong"
        for key, value in outcomes.items()
    }
    return {
        "truth": expected,
        "outcomes": outcomes,
        "classes": classifications,
        "family": case["family"],
        "mapping_status": mapped["status"],
        "mapped_facts": mapped.get("facts"),
        "reference_facts": case["facts"],
        "mapping_exact": mapped.get("facts") == case["facts"],
        "direct_status": direct["status"],
    }


def usage(rows):
    result = Counter()
    for row in rows:
        if row["status"] == "blocked":
            result["blocked_slots"] += 1
            continue
        result["issued_slots"] += 1
        metered = row["terminal"].get("usage", {})
        if not metered:
            result["unmetered_slots"] += 1
        else:
            result.update(
                {
                    key: metered.get(key, 0)
                    for key in ("input_tokens", "output_tokens", "cached_input_tokens")
                }
            )
    return dict(result)


def reuse_cost(case_ids, rows):
    answer = {}
    for family, ids in case_ids.items():
        author = rows["author"][f"author.{family}"]
        prefixes = {}
        for size in (1, 3, 6):
            mapped = [rows["case"][f"map.{key}"] for key in ids[:size]]
            direct = [rows["case"][f"direct.{key}"] for key in ids[:size]]
            prefixes[size] = {
                "direct": usage(direct),
                "original": usage([author, *mapped]),
                "reviewed": usage(mapped),
                **{
                    arm: usage(
                        [
                            author,
                            *(rows[stage][f"{arm}.{family}"] for stage in ("review1", "review2")),
                            *mapped,
                        ]
                    )
                    for arm in ARMS
                },
            }
        answer[family] = prefixes
    return answer


def score(root):
    verified(root, deep=True)
    domain = cedar_domain()
    guard, hidden = read(root / "guard.json"), read(root / "hidden-reference.json")
    sources, cases = read(root / "sources.json"), read(root / "case-custody.json")
    rows = {phase: sealed(root, phase) for phase in ("author", "review1", "review2", "case")}
    sessions = [
        id
        for stage in rows.values()
        for row in stage.values()
        for id in row.get("terminal", {}).get("sessions", [])
    ]
    if len(sessions) != len(set(sessions)):
        raise ValueError("a native session was reused across the study")
    locks = {number: current_lock(root, f"review{number}") for number in (1, 2)}
    authors = prior_authors(root)
    offers = {number: read(root / f"review{number}-offers.json") for number in (1, 2)}
    models, fixed, decisions_by_case = {}, {}, {}
    for family, source in sources.items():
        with_index = {int(i): value for i, value in hidden[family]["rows"].items()}
        guard_truth = {int(i): value for i, value in guard[family].items()}
        if (
            set(with_index) != set(source["reserved"])
            or set(guard_truth) != set(source["guard"])
            or set(with_index).intersection(guard_truth)
            or len(with_index) != 48
        ):
            raise ValueError("guard and held-out profiles overlap or differ from the registration")
        for stage in offers.values():
            for arm in ARMS:
                offered = stage[f"{arm}.{family}"]
                if offered["status"] == "eligible" and (
                    offered["witness_index"] not in guard_truth
                    or offered["random_index"] not in guard_truth
                ):
                    raise ValueError("reviewer saw a held-out scenario")

        formulas = {
            "original": authors[family]["formula"],
            "reviewed": hidden[family]["reviewed"],
            **{
                f"{arm}{number}": locks[number][f"{arm}.{family}"]["formula"]
                for arm in ARMS
                for number in (1, 2)
            },
        }
        expressions = {
            key: Expr.model_validate(value) if value is not None else None
            for key, value in formulas.items()
        }
        models[family] = expressions
        table = {
            method: domain.table(expr) if expr is not None else None
            for method, expr in expressions.items()
        }
        if any(table["reviewed"][i] != value for i, value in with_index.items()):
            raise RuntimeError("reviewed control no longer agrees with the independent reference")
        fixed[family] = {
            method: decisions(predictions, with_index, table["original"])
            for method, predictions in table.items()
        }

    for key, case in cases.items():
        family = case["family"]
        truth = {int(i): decision for i, decision in hidden[family]["rows"].items()}
        if not set(case["completion_indices"]).issubset(truth):
            raise ValueError("case uses a profile outside its held-out group")
        decisions_by_case[key] = evaluate_case(
            case,
            truth,
            models[family],
            rows["case"][f"direct.{key}"],
            rows["case"][f"map.{key}"],
            domain,
        )
    methods = ("direct", *METHODS)
    case_ids = {
        family: sorted(key for key, case in cases.items() if case["family"] == family)
        for family in sources
    }
    return {
        "planned": sum(len(stage) for stage in rows.values()),
        "unique_native_sessions": len(sessions),
        "sealed_sha256": {phase: file_hash(root / phase / "sealed.json") for phase in rows},
        "phase_status": {
            phase: dict(Counter(row["status"] for row in stage.values()))
            for phase, stage in rows.items()
        },
        "guard_actions": {
            number: dict(Counter(row["action"] for row in lock.values()))
            for number, lock in locks.items()
        },
        "fixed_by_family": fixed,
        "fixed_totals": {
            method: {
                key: sum(family[method][key] for family in fixed.values())
                for key in ("correct", "wrong", "unanswered", "exact", "corrected", "regressed")
            }
            for method in METHODS
        },
        "cases": decisions_by_case,
        "case_totals": {
            method: dict(Counter(case["classes"][method] for case in decisions_by_case.values()))
            for method in methods
        },
        "mapping_exact": sum(row["mapping_exact"] for row in decisions_by_case.values()),
        "reuse_cost": reuse_cost(case_ids, rows),
        "total_usage": usage(row for stage in rows.values() for row in stage.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = score(args.root)
    write(args.output, result)
    print("Fixed", result["fixed_totals"])
    print("Narrative", result["case_totals"])


if __name__ == "__main__":
    main()
