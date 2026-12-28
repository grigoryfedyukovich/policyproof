"""Freeze R8.3e questions and qualify the trusted and perturbed offline controls."""

from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from pathlib import Path
from random import Random

from . import r83_portfolio as portfolio
from . import r83d_trial as prior
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r83e-reader-pilot-v1"
BUDGET = 2
ARMS = ("adaptive", "random_split", "uniform")
MUTATIONS = ("flip", "abstain")


def split(vectors, row):
    return tuple([vector for vector in vectors if vector[row] == bit] for bit in ("0", "1"))


def separating(vectors, permitted):
    return [row for row in permitted if len({vector[row] for vector in vectors}) == 2]


def random_tree(vectors, permitted, family, budget=BUDGET, history=()):
    choices = separating(vectors, permitted) if budget else []
    if not choices:
        return {}
    seed = digest(stable([PROTOCOL, family, history]))
    row = Random(int(seed, 16)).choice(choices)
    deny, allow = split(vectors, row)
    return {
        "profile_index": row,
        "deny": random_tree(deny, permitted, family, budget - 1, (*history, (row, False))),
        "allow": random_tree(allow, permitted, family, budget - 1, (*history, (row, True))),
    }


def uniform_tree(rows):
    if not rows:
        return {}
    tail = uniform_tree(rows[1:])
    return {"profile_index": rows[0], "deny": tail, "allow": tail}


def question_rows(node):
    if "profile_index" not in node:
        return set()
    return {node["profile_index"]} | question_rows(node["deny"]) | question_rows(node["allow"])


def replay(tree, vectors, incumbent, reply):
    """Apply only the observations on the actual path of a frozen tree."""
    survivors, observations, node = vectors, [], tree
    while "profile_index" in node:
        row = node["profile_index"]
        value, status = reply(row, len(observations))
        observations.append({"row": row, "status": status, "value": value})
        if value is None:
            return {"vector": incumbent, "status": status, "observations": observations}
        deny, allow = split(survivors, row)
        survivors = allow if value else deny
        if not survivors:
            return {"vector": incumbent, "status": "contradiction", "observations": observations}
        node = node["allow" if value else "deny"]
    return {
        "vector": incumbent if incumbent in survivors else survivors[0],
        "status": "selected" if observations else "no_question",
        "survivors": len(survivors),
        "observations": observations,
    }


def trusted_reply(truth, perturb=None, index=None):
    def answer(row, depth):
        value = truth[row]
        if depth != index:
            return value, "trusted"
        return (not value, "flipped") if perturb == "flip" else (None, "abstain")

    return answer


def exact_splitting(vectors, incumbent, permitted, truth, budget=BUDGET):
    """Integrate the conditional probability of each next splitting row."""
    probability = Counter()

    def visit(survivors, remaining, weight):
        options = separating(survivors, permitted) if remaining else []
        if not options:
            selected = incumbent if incumbent in survivors else survivors[0]
            probability[selected] += weight
            return
        for row in options:
            deny, allow = split(survivors, row)
            visit(allow if truth[row] else deny, remaining - 1, weight / len(options))

    visit(vectors, budget, Fraction(1))
    if sum(probability.values()) != 1:
        raise ValueError("random splitting probabilities do not sum to one")
    return {key: str(value) for key, value in probability.items()}


def verify_d(root):
    freeze = prior.receipt(root)
    lock = read(root / "selection-lock.json")
    required = {"freeze.json", "questions.json", "question-lock.json", "selections.json"}
    if lock.keys() != required or any(
        file_hash(root / name) != checksum for name, checksum in lock.items()
    ):
        raise ValueError("R8.3d selections do not match their lock")
    if read(root / "question-lock.json")["questions_sha256"] != lock["questions.json"]:
        raise ValueError("R8.3d question plan does not match its lock")
    parent = Path(freeze["archive"])
    if file_hash(parent / "candidate-lock.json") != freeze["archive_lock_sha256"]:
        raise ValueError("R8.3d parent candidate lock changed")
    portfolio.archive(parent)
    return freeze


def freeze_design(prior_root, root):
    freeze = verify_d(prior_root)
    inventory, indices, incumbents = (read(prior_root / name) for name in prior.EXPORTS)
    plan = read(prior_root / "questions.json")
    if (
        plan["freeze_sha256"] != file_hash(prior_root / "freeze.json")
        or plan["inventory_sha256"] != freeze["files"]["inventory.json"]
        or plan["indices_sha256"] != freeze["files"]["development-indices.json"]
    ):
        raise ValueError("R8.3d tree inputs changed")
    if plan["families"] != prior.questions.plan(inventory, indices, prior.BUDGET):
        raise ValueError("R8.3d trees do not reproduce from blind inputs")
    designs = {}
    for key, entry in inventory.items():
        vectors = [item["vector"] for item in entry["candidates"]]
        permitted = indices[key]
        incumbent = incumbents[key]["vector"]
        uniform = sorted(
            permitted, key=lambda row: digest(f"{prior.PROTOCOL}/{key}/{row}".encode())
        )
        trees = {
            "adaptive": plan["families"][key]["behavior_trees_by_budget"][BUDGET],
            "random_split": random_tree(vectors, permitted, key),
            "uniform": uniform_tree(uniform[:BUDGET] if len(vectors) > 1 else []),
        }
        if incumbent not in vectors or any(
            question_rows(tree) - set(permitted) for tree in trees.values()
        ):
            raise ValueError("invalid incumbent or nondevelopment question")
        designs[key] = {
            "vectors": vectors,
            "incumbent": incumbent,
            "permitted": permitted,
            "trees": trees,
        }
    if len(designs) != 16 or sum(len(row["vectors"]) for row in designs.values()) != 64:
        raise ValueError("expected the frozen R8.3d panel")
    counts = {
        arm: sum(len(question_rows(row["trees"][arm])) for row in designs.values()) for arm in ARMS
    }
    if any(counts[key] > limit for key, limit in zip(ARMS, (14, 14, 20), strict=True)):
        raise ValueError("reader design exceeds its registered arm budget")
    root.mkdir(mode=0o700)
    write(
        root / "design.json",
        {
            "protocol": PROTOCOL,
            "budget": BUDGET,
            "families": designs,
            "planned_before_deduplication": counts,
            "prior": str(prior_root.resolve()),
            "prior_selection_sha256": file_hash(prior_root / "selection-lock.json"),
            "code_sha256": file_hash(Path(__file__)),
        },
    )


def checked_design(root):
    design = read(root / "design.json")
    prior_root = Path(design["prior"])
    if (
        design["protocol"] != PROTOCOL
        or design["budget"] != BUDGET
        or design["code_sha256"] != file_hash(Path(__file__))
        or design["prior_selection_sha256"] != file_hash(prior_root / "selection-lock.json")
    ):
        raise ValueError("R8.3e design or parent lock changed")
    return design, verify_d(prior_root)


def freeze_controls(root):
    design, freeze = checked_design(root)
    permitted = {key: row["permitted"] for key, row in design["families"].items()}
    trusted = prior.trusted_guards(freeze, permitted)
    historical = read(Path(design["prior"]) / "selections.json")
    output = {}
    for key, row in design["families"].items():
        truth = trusted[key]
        incumbent, vectors = row["incumbent"], row["vectors"]
        arms = {
            arm: replay(row["trees"][arm], vectors, incumbent, trusted_reply(truth)) for arm in ARMS
        }
        for arm in ("adaptive", "uniform"):
            if arms[arm]["vector"] != historical[key]["methods"][f"{arm}_{BUDGET}"]["vector"]:
                raise ValueError("trusted comparison differs from R8.3d")
        stress = {
            f"{mode}_{depth + 1}": replay(
                row["trees"]["adaptive"], vectors, incumbent, trusted_reply(truth, mode, depth)
            )
            for depth in range(len(arms["adaptive"]["observations"]))
            for mode in MUTATIONS
        }
        output[key] = {
            "trusted": arms,
            "stress": stress,
            "exact_splitting": exact_splitting(vectors, incumbent, row["permitted"], truth),
        }
    write(root / "controls.json", output)
    write(
        root / "offline-lock.json",
        {name: file_hash(root / name) for name in ("design.json", "controls.json")},
    )


def inspected_controls(root):
    design, freeze = checked_design(root)
    lock = read(root / "offline-lock.json")
    if lock.keys() != {"design.json", "controls.json"} or any(
        file_hash(root / name) != checksum for name, checksum in lock.items()
    ):
        raise ValueError("offline controls differ from their lock")
    return design, freeze, read(root / "controls.json")


def score_choices(parent, chosen, candidates=None):
    picked = portfolio.policies(parent)
    width = max(map(len, candidates.values())) if candidates is not None else 0
    for key, row in picked.items():
        for method, vector in chosen[key].items():
            row["choices"][method] = {"source": method, "vector": vector}
        if candidates is not None:
            for index in range(width):
                vector = candidates[key][index] if index < len(candidates[key]) else None
                row["choices"][f"pooled_{index}"] = {"source": "pool", "vector": vector}
    return portfolio.score(parent, picked)


def outcome(family, method):
    return {
        "fixed": dict(family["fixed"][method]),
        "narrative": dict(
            Counter(
                portfolio.classification(row["answers"][method], row["expected"])
                for row in family["narrative"].values()
            )
        ),
    }


def changes(before, after):
    return {
        section: {
            metric: after[section].get(metric, 0) - before[section].get(metric, 0)
            for metric in ("correct", "wrong", "unanswered")
        }
        for section in ("fixed", "narrative")
    }


def sensitivity_summary(items):
    if not items:
        return None
    return {
        section: {
            metric: {
                "worst": (min if metric == "correct" else max)(values),
                "mean": str(Fraction(sum(values), len(values))),
            }
            for metric in ("correct", "wrong")
            for values in [[item["delta"][section][metric] for item in items]]
        }
        for section in ("fixed", "narrative")
    }


def contrasts(families, methods):
    return prior.paired_incumbent(families, methods)


def summarized(scored, selected):
    """Keep scored method and outcome tables for the requested arms."""
    keep = {"incumbent", "direct", "reviewed", *selected}
    return {
        "totals": {
            section: {key: row for key, row in scored["totals"][section].items() if key in keep}
            for section in ("fixed", "narrative")
        },
        "families": {
            key: {
                "fixed": {method: item for method, item in row["fixed"].items() if method in keep},
                **{
                    section: {
                        index: cell
                        | {
                            "answers": {
                                method: value
                                for method, value in cell["answers"].items()
                                if method in keep
                            }
                        }
                        for index, cell in row[section].items()
                    }
                    for section in ("reserved", "narrative")
                },
            }
            for key, row in scored["families"].items()
        },
        "paired_vs_incumbent": contrasts(scored["families"], selected),
    }


def score_controls(root):
    design, freeze, controls = inspected_controls(root)
    candidates = {key: row["vectors"] for key, row in design["families"].items()}
    stress_names = [f"{mode}_{step}" for mode in MUTATIONS for step in range(1, BUDGET + 1)]
    chosen = {
        key: {
            "incumbent": row["incumbent"],
            **{arm: controls[key]["trusted"][arm]["vector"] for arm in ARMS},
            **{
                name: controls[key]["stress"].get(name, controls[key]["trusted"]["adaptive"])[
                    "vector"
                ]
                for name in stress_names
            },
        }
        for key, row in design["families"].items()
    }
    scored = score_choices(Path(freeze["archive"]), chosen, candidates)
    result = summarized(scored, ARMS)
    expected, impact, few = {"fixed": Counter(), "narrative": Counter()}, {}, 0
    for key, group in controls.items():
        family = scored["families"][key]
        score = outcome(family, "adaptive")
        if (
            2
            <= len(
                {tuple(v[i] for i in design["families"][key]["permitted"]) for v in candidates[key]}
            )
            <= 3
        ):
            few += score["fixed"]["correct"] - family["fixed"]["incumbent"]["correct"]
        impact[key] = {
            mode: [
                {"at": name, "delta": changes(score, outcome(family, name)), "receipt": receipt}
                for name, receipt in group["stress"].items()
                if name.startswith(mode)
            ]
            for mode in MUTATIONS
        }
        for vector, fraction in group["exact_splitting"].items():
            selection = outcome(family, f"pooled_{candidates[key].index(vector)}")
            for section, rows in expected.items():
                for metric in ("correct", "wrong", "unanswered"):
                    rows[metric] += Fraction(fraction) * selection[section].get(metric, 0)
    result["exact_random_split"] = {
        section: {key: str(count) for key, count in values.items()}
        for section, values in expected.items()
    }
    result["sensitivity"] = impact
    result["sensitivity_by_family"] = {
        key: {mode: sensitivity_summary(events) for mode, events in row.items()}
        for key, row in impact.items()
    }
    result["sensitivity_overall"] = {
        mode: sensitivity_summary([event for row in impact.values() for event in row[mode]])
        for mode in MUTATIONS
    }
    result["question_counts"] = {
        arm: sum(len(row["trusted"][arm]["observations"]) for row in controls.values())
        for arm in ARMS
    }
    result["gains_from_two_or_three_signatures"] = few
    reference = result["totals"]["fixed"], result["totals"]["narrative"]
    if (
        reference[0]["adaptive"]["correct"],
        reference[1]["adaptive"]["correct"],
        result["question_counts"]["adaptive"],
    ) != (739, 78, 13):
        raise ValueError("trusted two-question outcomes did not reproduce")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("design", "controls", "score"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "design":
        if args.prior is None:
            parser.error("design requires --prior")
        freeze_design(args.prior, args.root)
    elif args.action == "controls":
        freeze_controls(args.root)
    else:
        if args.output is None:
            parser.error("score requires --output")
        write(args.output, score_controls(args.root))


if __name__ == "__main__":
    main()
