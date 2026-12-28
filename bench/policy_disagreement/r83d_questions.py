"""Label-free question design for the 64-row Cedar development domain.

The CLI has two separate steps. Only the custodian's split export opens guards.
The planner takes row indices and candidate predictions, never a truth table.
"""

from __future__ import annotations

import argparse
import json
from functools import lru_cache
from hashlib import sha256
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate field {key!r}")
        result[key] = value
    return result


def load_file(path):
    data = path.read_bytes()
    return json.loads(data, object_pairs_hook=unique), sha256(data).hexdigest()


def export_indices(guard_paths):
    rows = {}
    for cohort, path in guard_paths.items():
        guards, _ = load_file(path)
        for family, mapping in guards.items():
            require(isinstance(mapping, dict), "expected profile-indexed guard")
            require(
                all(key in {str(i) for i in range(64)} for key in mapping), "invalid guard index"
            )
            require(len(mapping) == 16, "expected exactly 16 guard keys")
            rows[f"{cohort}-{family}"] = sorted(map(int, mapping.keys()))
    return rows


def plan_family(vectors, development, budget=3):
    """Optimize both development signatures and full policy behaviors exactly."""
    require(type(budget) is int and 0 <= budget <= 16, "budget outside 0..16")
    require(
        isinstance(development, list)
        and len(development) == 16
        and all(type(i) is int and 0 <= i < 64 for i in development)
        and len(set(development)) == 16,
        "expected 16 unique development indices",
    )
    require(
        isinstance(vectors, list)
        and vectors
        and all(isinstance(v, str) and len(v) == 64 and set(v) <= set("01") for v in vectors),
        "expected nonempty list of 64-bit candidate vectors",
    )
    dev = sorted(development)
    hold = sorted(set(range(64)) - set(dev))
    distinct = list(dict.fromkeys(vectors))
    groups = {}
    for v in distinct:
        groups.setdefault("".join(v[i] for i in dev), []).append(v)
    sigs = sorted(groups)
    ids = {v: sha256(v.encode("ascii")).hexdigest() for v in distinct}
    full = (1 << len(sigs)) - 1
    weights = tuple(len(groups[signature]) for signature in sigs)
    allowed = {
        row: sum(1 << i for i, s in enumerate(sigs) if s[j] == "1") for j, row in enumerate(dev)
    }

    @lru_cache(None)
    def measures(state, weighted):
        if not weighted:
            return state.bit_count(), 1
        members = [weight for i, weight in enumerate(weights) if state & (1 << i)]
        return sum(members), max(members)

    @lru_cache(None)
    def splits(state):
        # Splits with the same two children in either order have identical value.
        choices = {}
        for row, yes in allowed.items():
            y = state & yes
            n = state ^ y
            if y and n:
                choices.setdefault(min(y, n), (row, n, y))
        return tuple(choices.values())

    @lru_cache(None)
    def best(state, remaining, weighted):
        count, inseparable = measures(state, weighted)
        if remaining == 0 or state.bit_count() == 1:
            return count, None
        lower = max(inseparable, (count + (1 << remaining) - 1) >> remaining)
        optimum, chosen = count, None
        ranked = sorted(
            splits(state),
            key=lambda t: (max(measures(t[1], weighted)[0], measures(t[2], weighted)[0]), t[0]),
        )
        for row, no, yes in ranked:
            worst = max(best(no, remaining - 1, weighted)[0], best(yes, remaining - 1, weighted)[0])
            if worst < optimum:
                optimum, chosen = worst, (row, no, yes)
            if optimum == lower:
                break
        return optimum, chosen

    depth = (len(sigs) - 1).bit_length()
    while depth < len(dev) and best(full, depth, False)[0] > 1:
        depth += 1

    def tree(state, remaining, weighted):
        _, chosen = best(state, remaining, weighted)
        if chosen is None:
            return {"signature_ids": [i for i in range(len(sigs)) if state & (1 << i)]}
        row, no, yes = chosen
        return {
            "profile_index": row,
            "deny": tree(no, remaining - 1, weighted),
            "allow": tree(yes, remaining - 1, weighted),
        }

    groups_out = []
    for i, s in enumerate(sigs):
        members = groups[s]
        groups_out.append(
            {
                "signature_id": i,
                "candidate_ids": [ids[v] for v in members],
                "ambiguous_reserved_count": sum(len({v[j] for v in members}) > 1 for j in hold),
            }
        )
    return {
        "distinct_behaviors": len(distinct),
        "development_signatures": len(sigs),
        "all_behaviors_separable": len(distinct) == len(sigs),
        "minimum_worst_case_questions_for_signatures": depth,
        "worst_surviving_signatures_by_budget": [
            best(full, k, False)[0] for k in range(budget + 1)
        ],
        "worst_surviving_behaviors_by_budget": [best(full, k, True)[0] for k in range(budget + 1)],
        "groups": groups_out,
        "tree": tree(full, min(depth, budget), False),
        "signature_trees_by_budget": [tree(full, k, False) for k in range(budget + 1)],
        "behavior_trees_by_budget": [tree(full, k, True) for k in range(budget + 1)],
    }


def plan(inventory, indices, budget):
    require(
        isinstance(inventory, dict)
        and isinstance(indices, dict)
        and inventory
        and inventory.keys() == indices.keys(),
        "expected matching nonempty family maps",
    )
    output = {}
    for family, data in sorted(inventory.items()):
        require(
            isinstance(data, dict) and isinstance(data.get("candidates"), list),
            f"{family}: expected a candidates list",
        )
        require(
            all(isinstance(c, dict) and "vector" in c for c in data["candidates"]),
            f"{family}: missing candidate vector",
        )
        output[family] = plan_family(
            [c["vector"] for c in data["candidates"]], indices[family], budget
        )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    export = cmd.add_parser("indices")
    export.add_argument("r6_guard", type=Path)
    export.add_argument("r77_guard", type=Path)
    run = cmd.add_parser("plan")
    run.add_argument("inventory", type=Path)
    run.add_argument("indices", type=Path)
    run.add_argument("--budget", type=int, default=3)
    for p in (export, run):
        p.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "indices":
        report = export_indices({"r6": args.r6_guard, "r77": args.r77_guard})
    else:
        inv, ihash = load_file(args.inventory)
        idx, dhash = load_file(args.indices)
        result = plan(inv, idx, args.budget)
        report = {
            "inventory_sha256": ihash,
            "indices_sha256": dhash,
            "budget": args.budget,
            "families": result,
            "distinct_behaviors_total": sum(f["distinct_behaviors"] for f in result.values()),
            "families_with_inseparable_behaviors": [
                k for k, f in result.items() if not f["all_behaviors_separable"]
            ],
            "families_with_feasible_questions": [
                k for k, f in result.items() if f["development_signatures"] > 1
            ],
        }
    with args.output.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
