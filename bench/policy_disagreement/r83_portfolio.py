"""Replay executable-policy fallback over the frozen R8 development panel."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from . import r8_trial as r8
from .fresh_score import expected_answer
from .r8_synthesis import bits, fixed_counts, narrative_prediction
from .study import file_hash, read, write
from .witness import cedar_domain


def archive(root, *, deep=False):
    _, archives = r8.verified(root, deep=deep)
    lock = read(root / "candidate-lock.json")
    expected = {"freeze.json", "candidates.json", *(f"{phase}/sealed.json" for phase in r8.STAGES)}
    if lock.keys() != expected or any(file_hash(root / name) != sha for name, sha in lock.items()):
        raise ValueError("R8 candidate lock differs from the archived freeze")
    first, second = (r8.seal_rows(root, phase, existing=True) for phase in r8.STAGES)
    r8.r7.ensure_independent([first, second])
    catalog, rows = read(root / "catalog.json"), read(root / "candidates.json")
    merged = r8.merged_by_family(root, first, second)
    if catalog.keys() != rows.keys() or any(rows[key]["choices"] != merged[key] for key in catalog):
        raise ValueError("archived candidate choices do not match the admitted clauses")
    return archives, catalog, rows


def whole_models(archives):
    out = {}
    for cohort, root in archives.items():
        if cohort == "r6":
            models = {key: row["formula"] for key, row in r8.r6.prior_authors(root).items()}
        else:
            models = {
                key.split(".", 1)[1]: row.get("formula")
                for key, (_, row) in r8.r7.author_rows(root).items()
            }
        out.update({f"{cohort}-{family}": formula for family, formula in models.items()})
    return out


def select(first, second):
    """Select by executable presence at policy-family granularity."""
    return first if first[1] is not None else second if second[1] is not None else ("none", None)


def compiled_vectors(row, domain):
    vectors = []
    for candidate in row["candidates"]:
        vector = bits(domain.table(Expr.model_validate(candidate["representative"])))
        if vector != candidate["vector"] or vector in vectors:
            raise ValueError("stored candidate decisions differ from executable distinct behaviors")
        vectors.append(vector)
    if (row["selected"] is None) != (not vectors) or row["selected"] not in (None, *vectors):
        raise ValueError("selected clause behavior was not admitted")
    return vectors


def vector(formula, domain):
    return bits(domain.table(Expr.model_validate(formula))) if formula is not None else None


def policies(root, collections=None):
    archives, catalog, original = archive(root)
    domain = cedar_domain()
    whole = whole_models(archives)
    if whole.keys() != catalog.keys():
        raise ValueError("whole-policy family inventory differs")
    inventories = {"clause": original} | (collections or {})
    if any(rows.keys() != catalog.keys() for rows in inventories.values()):
        raise ValueError("clause inventory differs from the source families")
    result = {}
    for key in catalog:
        baseline = vector(whole[key], domain)
        clause = original[key]["selected"]
        choices = {
            "whole": ("whole", baseline),
            "clause_first": select(("clause", clause), ("whole", baseline)),
            "whole_first": select(("whole", baseline), ("clause", clause)),
        }
        alternatives = {}
        for method, rows in inventories.items():
            row = rows[key]
            alternatives[method] = compiled_vectors(row, domain)
            choices[method] = (method, row["selected"]) if row["selected"] else ("none", None)
            if method != "clause":
                choices[f"{method}_first"] = select(choices[method], ("whole", baseline))
        result[key] = {
            "choices": {
                method: {"source": label, "vector": values}
                for method, (label, values) in choices.items()
            },
            "alternatives": alternatives,
        }
    return result


def classification(answer, truth):
    return (
        "unanswered"
        if answer is None or answer == "unanswered"
        else "correct"
        if answer == truth
        else "wrong"
    )


def paired(before, after, truth):
    counters = Counter()
    for key, label in truth.items():
        old = classification(before[key], label)
        new = classification(after[key], label)
        counters[f"{old}_to_{new}"] += 1
    return dict(counters)


def panel_data(archives):
    return {cohort: r8.cohort_data(root, cohort) for cohort, root in archives.items()}


def score(root, selected):
    archives, catalog, _ = archive(root, deep=True)
    if selected.keys() != catalog.keys():
        raise ValueError("replay panel differs from archive")
    data, domain, output = panel_data(archives), cedar_domain(), {}
    for key, info in catalog.items():
        family, cohort = info["family"], info["cohort"]
        held, guard, _, cases, mappings = data[cohort]
        reserved = {int(i): val for i, val in held[family]["rows"].items()}
        full = {int(i): val for i, val in (guard[family] | held[family]["rows"]).items()}
        if set(full) != set(range(64)) or len(reserved) != 48:
            raise ValueError("reference panel differs from the registered Cedar domain")
        reference = vector(held[family]["reviewed"], domain)
        if reference != bits(full[index] for index in range(64)):
            raise ValueError("reviewed policy differs from independent Cedar reference")
        choices = selected[key]["choices"]
        vectors = {method: row["vector"] for method, row in choices.items()}
        oracles = {
            f"oracle_{method}": max(
                candidates, key=lambda v: fixed_counts(v, reserved)["correct"], default=None
            )
            for method, candidates in selected[key]["alternatives"].items()
        }
        union = list(selected[key]["alternatives"]["clause"])
        if vectors["whole"] is not None:
            union.append(vectors["whole"])
        oracles["oracle_union"] = max(
            union, key=lambda v: fixed_counts(v, reserved)["correct"], default=None
        )
        vectors.update(oracles, reviewed=reference)
        fixed = {
            method: {
                **fixed_counts(values, reserved),
                "exact_full": fixed_counts(values, full)["exact"],
                "executable": values is not None,
            }
            for method, values in vectors.items()
        }
        profile_rows = {
            index: {
                "expected": expected,
                "answers": {
                    method: None if values is None else values[index] == "1"
                    for method, values in vectors.items()
                },
            }
            for index, expected in sorted(reserved.items())
        }
        narratives = {}
        for case_id, case in cases.items():
            if case["family"] != family:
                continue
            mapping = mappings[f"map.{case_id}"]
            direct = mappings[f"direct.{case_id}"]
            expected = expected_answer(reserved[index] for index in case["completion_indices"])
            answers = {
                method: narrative_prediction(
                    [values] if values is not None else [], mapping, domain
                )
                for method, values in vectors.items()
            }
            answers["direct"] = (
                direct["verdict"] if direct["status"] == "accepted" else "unanswered"
            )
            narratives[case_id] = {
                "expected": expected,
                "answers": answers,
                "mapping": mapping["status"],
            }
        output[key] = {
            "sources": {method: row["source"] for method, row in choices.items()},
            "fixed": fixed,
            "reserved": profile_rows,
            "narrative": narratives,
        }
    return {"families": output, "totals": totals(output)}


def totals(families):
    methods = tuple(next(iter(families.values()))["fixed"])
    fixed = [row for family in families.values() for row in family["reserved"].values()]
    narrative = [row for family in families.values() for row in family["narrative"].values()]
    fixed_truth = {index: row["expected"] for index, row in enumerate(fixed)}
    narrative_truth = {index: row["expected"] for index, row in enumerate(narrative)}
    result = {
        "fixed": {
            method: {
                field: sum(family["fixed"][method][field] for family in families.values())
                for field in ("correct", "wrong", "unanswered", "executable", "exact_full", "exact")
            }
            for method in methods
        },
        "narrative": {
            method: dict(
                Counter(
                    classification(row["answers"][method], row["expected"]) for row in narrative
                )
            )
            for method in (*methods, "direct")
        },
    }
    for label, collection, truth in (
        ("fixed", fixed, fixed_truth),
        ("narrative", narrative, narrative_truth),
    ):
        base = {index: row["answers"]["clause"] for index, row in enumerate(collection)}
        result[f"{label}_paired_vs_clause"] = {
            method: paired(
                base, {index: row["answers"][method] for index, row in enumerate(collection)}, truth
            )
            for method in methods
        }
    return result


def compare_csv(path, families):
    columns = {
        "whole_correct": ("whole", "correct"),
        "clause_correct": ("clause", "correct"),
        "clause_oracle_correct": ("oracle_clause", "correct"),
        "clause_first_correct": ("clause_first", "correct"),
        "clause_first_wrong": ("clause_first", "wrong"),
        "clause_first_unanswered": ("clause_first", "unanswered"),
    }
    seen = set()
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            cohort = {"R6": "r6", "R7.7": "r77"}[row["cohort"]]
            key = f"{cohort}-{row['family']}"
            item = families[key]
            if (
                key in seen
                or row["clause_first_source"] != item["sources"]["clause_first"]
                or any(
                    int(row[column]) != item["fixed"][method][field]
                    for column, (method, field) in columns.items()
                )
            ):
                raise ValueError(f"family CSV differs from executable replay: {key}")
            seen.add(key)
    if seen != families.keys():
        raise ValueError("family CSV does not cover the complete archive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--comparison", type=Path)
    args = parser.parse_args()
    selected = policies(args.archive)
    args.output.mkdir(mode=0o700)
    manifest = args.output / "selection.json"
    write(manifest, selected)
    result = score(args.archive, read(manifest))
    if args.comparison:
        compare_csv(args.comparison, result["families"])
        result["comparison_sha256"] = file_hash(args.comparison)
    result["selection_sha256"] = file_hash(manifest)
    write(args.output / "score.json", result)


if __name__ == "__main__":
    main()
