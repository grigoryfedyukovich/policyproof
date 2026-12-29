"""Score replacement authors and agreement routing on identical saved R8.6 requests."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r7_transfer as native
from . import r83_portfolio as portfolio
from . import r84_panel as panel
from . import r84_score as metrics
from . import r86_run
from . import r86_score as archived_score
from . import r87_trial as trial
from .fresh_score import expected_answer
from .study import file_hash, read, write
from .witness import cedar_domain

METHODS = ("replacement", "agreement")
REFERENCE_ARMS = ("direct", "hybrid")


def possible(vector, indices):
    return frozenset(vector[index] == "1" for index in indices)


def decision_paths(row, original, challenger):
    saved = row["answers"]
    if row["fallback_routed"]:
        return {
            "replacement": {"verdict": saved["direct"], "route": "original_fallback"},
            "agreement": {"verdict": saved["direct"], "route": "original_fallback"},
        }
    if challenger is None:
        return {
            "replacement": {"verdict": saved["direct"], "route": "challenger_unavailable"},
            "agreement": {"verdict": saved["formal"], "route": "challenger_unavailable"},
        }
    indices = row["completion_indices"]
    old, new = possible(original, indices), possible(challenger, indices)
    if not new or expected_answer(old) != saved["formal"]:
        raise ValueError("the old formal verdict does not match its compatible profiles")
    matched = old == new
    return {
        "replacement": {"verdict": expected_answer(new), "route": "formal"},
        "agreement": {
            "verdict": saved["formal"] if matched else saved["direct"],
            "route": "semantic_agreement" if matched else "semantic_disagreement",
        },
    }


def summary(requests, method, comparison):
    result, pairing = Counter(), Counter()
    for row in requests:
        outcome = portfolio.classification(row[method]["verdict"], row["expected"])
        previous = portfolio.classification(row["answers"][comparison], row["expected"])
        result[outcome] += 1
        result["open"] += row[method]["verdict"] == "open"
        pairing[f"{previous}_to_{outcome}"] += 1
    return {"outcomes": dict(result), "paired": dict(pairing)}


def method_cost(stages, author, requests, method):
    direct_kinds = {
        "replacement": {"original_fallback", "challenger_unavailable"},
        "agreement": {"original_fallback", "semantic_disagreement"},
    }[method]
    fallback = {key for key, row in requests.items() if row[method]["route"] in direct_kinds}
    mapped = {
        key
        for key in stages["mapping"]
        if method == "agreement" or author[key.split("/", 1)[0]]["status"] == "accepted"
    }

    def routed(kind, selected):
        return [
            row
            for phase in (kind, f"{kind}-retry")
            for key, row in stages[phase].items()
            if key in selected
        ]

    old_author = list(stages["author"].values()) if method == "agreement" else []
    new_author = list(author.values())
    maps = routed("mapping", mapped)
    direct = routed("direct", fallback)
    return {
        "original_policy_setup": metrics.cost(old_author),
        "challenger_policy_setup": metrics.cost(new_author),
        "frozen_mapping_attempts": metrics.cost(maps),
        "frozen_direct_attempts": metrics.cost(direct),
        "standalone_total": metrics.cost(old_author + new_author + maps + direct),
        "routed_direct_requests": len(fallback),
    }


def evaluate_arm(author, inputs, policies, references, stages, domain, name):
    vectors = {
        key: portfolio.vector(row.get("formula"), domain) if row["status"] == "accepted" else None
        for key, row in author.items()
    }
    old_vectors = {key: portfolio.vector(row["formula"], domain) for key, row in policies.items()}
    model_fixed = {}
    for key, vector in vectors.items():
        ref = references[key]
        model_fixed[key] = metrics.fixed(vector, ref["vector"], range(64)) | {
            "exact": vector == ref["vector"],
            "status": author[key]["status"],
            "witness": metrics.profile_witness(vector, ref, domain),
        }
    requests = {
        key: row | decision_paths(row, old_vectors[row["family"]], vectors[row["family"]])
        for key, row in inputs.items()
    }
    populations = {
        "all": list(requests.values()),
        "checked": [row for row in requests.values() if not row["fallback_routed"]],
    }
    measures = {}
    for method in METHODS:
        measures[method] = {
            selection: {arm: summary(data, method, arm) for arm in REFERENCE_ARMS}
            for selection, data in populations.items()
        }
        measures[method]["intervals"] = {}
        for arm in REFERENCE_ARMS:
            differences = dict.fromkeys(sorted(author), 0)
            for row in requests.values():
                verdict = row[method]["verdict"]
                differences[row["family"]] += (verdict == row["expected"]) - (
                    row["answers"][arm] == row["expected"]
                )
            measures[method]["intervals"][arm] = metrics.paired_interval(
                list(differences.values()), 6, f"r87/{name}/{method}/{arm}"
            )
        measures[method]["cost"] = method_cost(stages, author, requests, method)
        measures[method]["routes"] = dict(
            Counter(row[method]["route"] for row in requests.values())
        )
    switched = [r for r in requests.values() if r["agreement"]["route"] == "semantic_disagreement"]
    losses_recovered = sum(
        row["answers"]["direct"] == row["expected"] != row["answers"]["formal"] for row in switched
    )
    gains_surrendered = sum(
        row["answers"]["formal"] == row["expected"] != row["answers"]["direct"] for row in switched
    )
    old_correct = sum(row["answers"]["hybrid"] == row["expected"] for row in requests.values())
    if (
        measures["agreement"]["all"]["direct"]["outcomes"].get("correct", 0)
        != old_correct + losses_recovered - gains_surrendered
    ):
        raise ValueError("ensemble score differs from its registered paired identity")
    fixed = Counter()
    for row in model_fixed.values():
        fixed.update(
            {
                key: row[key]
                for key in ("correct", "wrong", "unanswered", "false_allow", "false_deny", "exact")
            }
        )
    shared = [
        row
        for row in populations["checked"]
        if row["answers"]["direct"] != row["expected"] != row["answers"]["formal"]
    ]
    return {
        "policy_status": dict(Counter(row["status"] for row in author.values())),
        "fixed": dict(fixed),
        "families": model_fixed,
        "requests": requests,
        "methods": measures,
        "agreement_identity": {
            "archived_correct": old_correct,
            "losses_recovered": losses_recovered,
            "gains_surrendered": gains_surrendered,
        },
        "shared_checked_errors": len(shared),
        "shared_checked_errors_resolved_by_replacement": [
            f"{row['family']}/{row['request']}"
            for row in shared
            if row["replacement"]["verdict"] == row["expected"]
            and row["replacement"]["route"] == "formal"
        ],
    }


def score(root):
    manifest, captures = trial.sealed(root)
    archive = Path(manifest["archive"])
    old = archive / "study"
    stages = archived_score.registered_rows(old)
    native.ensure_independent([*captures.values(), *stages.values()])
    policies = r86_run.policy_lock(old)
    _, _, references, _ = panel.read_panel(Path(manifest["panel"]), narratives=True, labels=True)
    audit = read(Path(manifest["audit"]))
    inputs = audit["requests"]
    if (
        len(inputs) != 192
        or sum(not row["fallback_routed"] for row in inputs.values()) != 160
        or any(
            rows.keys() != policies.keys() or rows.keys() != references.keys()
            for rows in captures.values()
        )
    ):
        raise ValueError("author or narrative roster differs from R8.6")
    domain = cedar_domain()
    return {
        "protocol": trial.VERSION,
        "development_only": True,
        "freeze_sha256": file_hash(root / "freeze.json"),
        "author_lock_sha256": file_hash(root / "author-lock.json"),
        "new_authoring_research": {
            arm: metrics.cost(rows.values()) for arm, rows in captures.items()
        },
        "original_standalone_cost": read(archive / "score.json")["cost"],
        "arms": {
            arm: evaluate_arm(rows, inputs, policies, references, stages, domain, arm)
            for arm, rows in captures.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, score(args.study))


if __name__ == "__main__":
    main()
