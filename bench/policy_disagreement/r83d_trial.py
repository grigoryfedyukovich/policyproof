"""Plan, answer and score a frozen offline question study on R8.3 policies."""

from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations
from pathlib import Path

from . import r83d_questions as questions
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r83d-development-question-control-v1"
BUDGET = 3
EXPORTS = ("inventory.json", "development-indices.json", "incumbents.json")
ARMS = ("adaptive", "signatures", "uniform")


def codes():
    return {
        Path(__file__).name: file_hash(Path(__file__)),
        Path(questions.__file__).name: file_hash(Path(questions.__file__)),
    }


def export(r83, root):
    from . import r83_alternatives
    from . import r83_portfolio as portfolio
    from . import r83_recovery as recovery
    from .witness import cedar_domain

    upstream = r83 / "expansion"
    parent, recovered = recovery.recovered(r83 / "recovery")
    expansion_lock = read(upstream / "lock.json")
    if (
        expansion_lock["code_sha256"] != file_hash(Path(r83_alternatives.__file__))
        or expansion_lock["recovery_sha256"] != file_hash(r83 / "recovery/candidate-lock.json")
        or any(
            file_hash(upstream / f"{name}.json") != expansion_lock[f"{name}_sha256"]
            for name in ("completed", "candidates", "audit")
        )
    ):
        raise ValueError("R8.3c expansion differs from its freeze")
    expanded = read(upstream / "candidates.json")
    archives, catalog, _ = portfolio.archive(parent)
    policies = portfolio.policies(parent, {"expanded": expanded, "recovered": recovered})
    indices = questions.export_indices({key: path / "guard.json" for key, path in archives.items()})
    inventory, incumbents, sources = {}, {}, {}
    for key, info in catalog.items():
        cohort, family = info["cohort"], info["family"]
        source = read(archives[cohort] / "sources.json")[family]
        if (
            source["source"] != info["source"]
            or sorted(source["guard"]) != indices[key]
            or set(source["guard"]) & set(source["reserved"])
            or set(source["guard"]) | set(source["reserved"]) != set(range(64))
        ):
            raise ValueError(f"source or split differs from original registration: {key}")
        sources[key] = digest(source["source"].encode())
        vectors = policies[key]["alternatives"]["expanded"]
        inventory[key] = {"candidates": [{"vector": values} for values in vectors]}
        incumbents[key] = policies[key]["choices"]["recovered_first"]
    distinct = sum(len(row["candidates"]) for row in inventory.values())
    if len(inventory) != 16 or distinct != 64:
        raise ValueError("registered R8.3d panel requires 16 families and 64 frozen behaviors")
    if any(
        item["vector"] not in {candidate["vector"] for candidate in inventory[key]["candidates"]}
        for key, item in incumbents.items()
    ):
        raise ValueError("an absent incumbent would require a separately registered union")
    root.mkdir(mode=0o700)
    for name, data in zip(EXPORTS, (inventory, indices, incumbents), strict=True):
        write(root / name, data)
    domain = cedar_domain()
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "budget": BUDGET,
            "code": codes(),
            "files": {name: file_hash(root / name) for name in EXPORTS},
            "archive": str(parent.resolve()),
            "archive_lock_sha256": file_hash(parent / "candidate-lock.json"),
            "expansion_lock_sha256": file_hash(upstream / "lock.json"),
            "native_sessions": 0,
            "guard_paths": {
                key: str((path / "guard.json").resolve()) for key, path in archives.items()
            },
            "guard_hashes": {key: file_hash(path / "guard.json") for key, path in archives.items()},
            "source_hashes": sources,
            "domain_field_order": list(domain.names),
            "domain_rows_sha256": digest(stable(domain.rows)),
            "selection": "first surviving vector in immutable inventory order, with incumbent preferred; "
            "inconsistent observations keep the incumbent",
            "uniform": "one salted index ordering without replacement, plus exact expectation over all "
            "equally likely subsets of the same budget; singleton families ask zero questions",
        },
    )


def receipt(root, *, design_only=False):
    freeze = read(root / "freeze.json")
    files = EXPORTS[:2] if design_only else EXPORTS
    if (
        freeze["protocol"] != PROTOCOL
        or freeze["code"] != codes()
        or freeze["budget"] != BUDGET
        or freeze["files"].keys() != set(EXPORTS)
        or any(file_hash(root / name) != freeze["files"][name] for name in files)
    ):
        raise ValueError("question study inputs or code differ from the freeze")
    return freeze


def plan(root):
    """The planner opens candidate vectors and index manifests only."""
    freeze = receipt(root, design_only=True)
    inventory, indices = (read(root / name) for name in EXPORTS[:2])
    plans = questions.plan(inventory, indices, freeze["budget"])
    write(
        root / "questions.json",
        {
            "freeze_sha256": file_hash(root / "freeze.json"),
            "inventory_sha256": freeze["files"]["inventory.json"],
            "indices_sha256": freeze["files"]["development-indices.json"],
            "families": plans,
        },
    )
    write(root / "question-lock.json", {"questions_sha256": file_hash(root / "questions.json")})


def trusted_guards(freeze, permitted):
    guards = {}
    for cohort, filename in freeze["guard_paths"].items():
        path = Path(filename)
        if file_hash(path) != freeze["guard_hashes"][cohort]:
            raise ValueError("trusted development decisions changed")
        for family, row in read(path).items():
            key = f"{cohort}-{family}"
            if sorted(map(int, row)) != permitted[key] or any(
                type(value) is not bool for value in row.values()
            ):
                raise ValueError(
                    f"trusted decisions differ from the allowed development rows: {key}"
                )
            guards[key] = {int(index): value for index, value in row.items()}
    if guards.keys() != permitted.keys():
        raise ValueError("trusted decisions do not cover the registered families")
    return guards


def observations(tree, trusted):
    seen = []
    node = tree
    while "profile_index" in node:
        row = node["profile_index"]
        if row not in trusted or row in seen:
            raise ValueError("adaptive tree attempted a forbidden or duplicate question")
        seen.append(row)
        node = node["allow" if trusted[row] else "deny"]
    return seen


def choose(vectors, incumbent, trusted, rows):
    answers = {index: trusted[index] for index in rows}
    survivors = [
        vector
        for vector in vectors
        if all((vector[index] == "1") == answer for index, answer in answers.items())
    ]
    selected = incumbent if not survivors or incumbent in survivors else survivors[0]
    return {
        "vector": selected,
        "surviving_behaviors": len(survivors),
        "contradiction": not survivors,
        "questions": [
            {"index": index, "trusted_answer": value} for index, value in answers.items()
        ],
    }


def exact_uniform(vectors, incumbent, trusted, budget):
    count = Counter()
    contradictions = 0
    for sample in combinations(sorted(trusted), budget if len(vectors) > 1 else 0):
        selected = choose(vectors, incumbent, trusted, sample)
        count[selected["vector"]] += 1
        contradictions += selected["contradiction"]
    return {"count": sum(count.values()), "vectors": dict(count), "contradictions": contradictions}


def simulate(root):
    """Apply only admissible archived development answers and seal every selection."""
    freeze = receipt(root)
    design = read(root / "questions.json")
    if read(root / "question-lock.json")["questions_sha256"] != file_hash(
        root / "questions.json"
    ) or design["freeze_sha256"] != file_hash(root / "freeze.json"):
        raise ValueError("question design differs from its freeze")
    inventory, indices, incumbents = (read(root / name) for name in EXPORTS)
    known = trusted_guards(freeze, indices)
    choices = {}
    for key, info in design["families"].items():
        vectors = [item["vector"] for item in inventory[key]["candidates"]]
        trusted, incumbent = known[key], incumbents[key]["vector"]
        ordering = sorted(trusted, key=lambda row: digest(f"{PROTOCOL}/{key}/{row}".encode()))
        methods = {}
        uniforms = {}
        for budget in range(freeze["budget"] + 1):
            methods[f"adaptive_{budget}"] = choose(
                vectors,
                incumbent,
                trusted,
                observations(info["behavior_trees_by_budget"][budget], trusted),
            )
            methods[f"signatures_{budget}"] = choose(
                vectors,
                incumbent,
                trusted,
                observations(info["signature_trees_by_budget"][budget], trusted),
            )
            methods[f"uniform_{budget}"] = choose(
                vectors, incumbent, trusted, ordering[:budget] if len(vectors) > 1 else []
            )
            uniforms[str(budget)] = exact_uniform(vectors, incumbent, trusted, budget)
        all_development = choose(vectors, incumbent, trusted, indices[key])
        choices[key] = {
            "methods": methods,
            "uniform_distribution": uniforms,
            "full_development_matches": all_development["surviving_behaviors"],
        }
    write(root / "selections.json", choices)
    write(
        root / "selection-lock.json",
        {
            name: file_hash(root / name)
            for name in ("freeze.json", "questions.json", "question-lock.json", "selections.json")
        },
    )


def paired_incumbent(families, methods):
    from .r83_portfolio import paired

    report = {}
    for section in ("reserved", "narrative"):
        rows = [row for family in families.values() for row in family[section].values()]
        truth = {index: row["expected"] for index, row in enumerate(rows)}
        before = {index: row["answers"]["incumbent"] for index, row in enumerate(rows)}
        report[section] = {
            method: paired(
                before, {index: row["answers"][method] for index, row in enumerate(rows)}, truth
            )
            for method in methods
        }
    return report


def expectation(scored, selections, inventory):
    """Score the frozen exact uniform distribution rather than a lucky draw."""
    from .r83_portfolio import classification

    expected = {}
    for budget in range(BUDGET + 1):
        counters = {"fixed": Counter(), "narrative": Counter()}
        contradicted = Fraction()
        for key, family in scored["families"].items():
            distribution = selections[key]["uniform_distribution"][str(budget)]
            order = {
                row["vector"]: f"candidate_{i}"
                for i, row in enumerate(inventory[key]["candidates"])
            }
            contradicted += Fraction(distribution["contradictions"], distribution["count"])
            for vector, count in distribution["vectors"].items():
                method = order[vector]
                probability = Fraction(count, distribution["count"])
                for outcome in ("correct", "wrong", "unanswered"):
                    counters["fixed"][outcome] += probability * family["fixed"][method][outcome]
                for row in family["narrative"].values():
                    outcome = classification(row["answers"][method], row["expected"])
                    counters["narrative"][outcome] += probability
        expected[str(budget)] = {
            section: {outcome: str(value) for outcome, value in scores.items()}
            for section, scores in counters.items()
        } | {"contradicted_families": str(contradicted)}
    return expected


def score(root):
    from . import r83_portfolio as portfolio
    from .witness import cedar_domain

    freeze = receipt(root)
    lock = read(root / "selection-lock.json")
    if lock.keys() != {
        "freeze.json",
        "questions.json",
        "question-lock.json",
        "selections.json",
    } or any(file_hash(root / name) != value for name, value in lock.items()):
        raise ValueError("question selections differ from their lock")
    parent = Path(freeze["archive"])
    if file_hash(parent / "candidate-lock.json") != freeze["archive_lock_sha256"]:
        raise ValueError("archived scoring inputs differ from the study")
    domain = cedar_domain()
    if (
        list(domain.names) != freeze["domain_field_order"]
        or digest(stable(domain.rows)) != freeze["domain_rows_sha256"]
    ):
        raise ValueError("Cedar domain row ordering changed")
    inventory, _, incumbents = (read(root / name) for name in EXPORTS)
    selections = read(root / "selections.json")
    selected = portfolio.policies(parent)
    methods = next(iter(selections.values()))["methods"]
    for key, row in selected.items():
        chosen = selections[key]
        row["choices"]["incumbent"] = incumbents[key]
        row["alternatives"]["expanded"] = [item["vector"] for item in inventory[key]["candidates"]]
        for method, decision in chosen["methods"].items():
            row["choices"][method] = {"source": method, "vector": decision["vector"]}
        for index, candidate in enumerate(inventory[key]["candidates"]):
            row["choices"][f"candidate_{index}"] = {"source": "frozen_pool", **candidate}
    # Pad the score-only columns used for exact uniform averaging across different pool sizes.
    counts = {
        name
        for row in selected.values()
        for name in row["choices"]
        if name.startswith("candidate_")
    }
    for row in selected.values():
        for name in sorted(counts - row["choices"].keys()):
            row["choices"][name] = {"source": "none", "vector": None}
    full = portfolio.score(parent, selected)
    exact = expectation(full, selections, inventory)
    keep = {"incumbent", "reviewed", "direct", "oracle_expanded", *methods}
    for family in full["families"].values():
        family["fixed"] = {name: value for name, value in family["fixed"].items() if name in keep}
        family["sources"] = {
            name: value for name, value in family["sources"].items() if name in keep
        }
        for section in ("reserved", "narrative"):
            for row in family[section].values():
                row["answers"] = {
                    name: value for name, value in row["answers"].items() if name in keep
                }
    totals = {
        section: {name: value for name, value in full["totals"][section].items() if name in keep}
        for section in ("fixed", "narrative")
    }
    return {
        "families": full["families"],
        "totals": totals,
        "exact_uniform_expectation": exact,
        "paired_vs_incumbent": paired_incumbent(full["families"], [*methods, "oracle_expanded"]),
        "information_use": {
            method: {
                "questions": sum(
                    len(item["methods"][method]["questions"]) for item in selections.values()
                ),
                "contradictions": sum(
                    item["methods"][method]["contradiction"] for item in selections.values()
                ),
            }
            for method in methods
        },
        "selection_lock_sha256": file_hash(root / "selection-lock.json"),
        "native_sessions": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "plan", "select", "score"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--r83", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "export":
        if args.r83 is None:
            parser.error("export requires --r83")
        export(args.r83, args.root)
    elif args.action == "plan":
        plan(args.root)
    elif args.action == "select":
        simulate(args.root)
    else:
        if args.output is None:
            parser.error("score requires --output")
        write(args.output, score(args.root))


if __name__ == "__main__":
    main()
