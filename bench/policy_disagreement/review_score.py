"""Score frozen reviewer decisions on the same reserved inputs in all three arms."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from app.dsl.ast import Expr

from .evaluate import observations, open_cedar_reference
from .review_trial import ARMS, catalog, pairs, registered
from .study import CEDAR, FEEDBACK, file_hash, read, write
from .witness import cedar_domain, sara_domain


def counts(outcomes, truth, indices):
    return {
        "correct": sum(outcomes[i] == truth[i] for i in indices),
        "wrong": sum(outcomes[i] != truth[i] for i in indices),
        "unanswered": 0,
    }


def result(row, original, alternative, truth, reserved, order, domain):
    state = row["status"]
    score = {"status": state, "reserved": len(reserved)}
    if state != "accepted":
        return score | {
            "correct": 0,
            "wrong": 0,
            "unanswered": len(reserved),
            "net": None,
            "reserved_exact": False,
            "whole_policy_exact": False,
        }
    choice = row["choice"]
    if choice == "repair":
        outcomes = domain.table(Expr.model_validate(row["formula"]))
        revision = "new_expression"
    else:
        revision = order[0 if choice == "A" else 1]
        outcomes = original if revision == "original" else alternative
    corrected = [i for i in reserved if original[i] != truth[i] and outcomes[i] == truth[i]]
    regressed = [i for i in reserved if original[i] == truth[i] and outcomes[i] != truth[i]]
    decisions = counts(outcomes, truth, reserved)
    return (
        score
        | decisions
        | {
            "revision": revision,
            "changed_behavior": tuple(outcomes) != tuple(original),
            "corrected": corrected,
            "regressed": regressed,
            "net": len(corrected) - len(regressed),
            "reserved_exact": decisions["wrong"] == 0,
            "whole_policy_exact": tuple(outcomes) == tuple(truth),
            "citation": row["citation"],
            "syntax_repair": row["syntax_repair"],
            "review_reason": row["reason"],
        }
    )


def usage(terminals):
    output = Counter()
    for terminal in terminals:
        output["slots"] += 1
        metered = terminal.get("usage", {})
        if not metered:
            output["unmetered"] += 1
        else:
            output.update(
                {
                    field: metered.get(field, 0)
                    for field in ("input_tokens", "cached_input_tokens", "output_tokens")
                }
            )
    return dict(output)


def archived_setup():
    cedar = read(CEDAR / "study/sealed.json")["slots"]
    sara = read(FEEDBACK / "candidate/sealed.json")["slots"]
    cedar_setup = [value for name, value in cedar.items() if name.startswith("formal-")]
    sara_setup = [
        value["terminal"] for name, value in sara.items() if name.startswith("author-sara-")
    ]
    return {
        "cedar_c3_model_authoring": usage(cedar_setup),
        "sara_development_model_authoring": usage(sara_setup),
        "cedar_reviewed_control": {"human_setup_measured": False},
    }


def summarize(rows):
    summary = {}
    for arm in ARMS:
        records = [row["arms"][arm] for row in rows]
        summary[arm] = {
            "status": dict(Counter(record["status"] for record in records)),
            "submitted_revisions": dict(
                Counter(record["revision"] for record in records if "revision" in record)
            ),
            **{
                key: sum(record[key] for record in records)
                for key in (
                    "correct",
                    "wrong",
                    "unanswered",
                    "reserved_exact",
                    "whole_policy_exact",
                    "reserved",
                )
            },
            "corrections": sum(len(record.get("corrected", [])) for record in records),
            "regressions": sum(len(record.get("regressed", [])) for record in records),
            "net_on_admitted": sum(
                record["net"] for record in records if record["net"] is not None
            ),
            "syntax_recovered": sum(bool(record.get("syntax_repair")) for record in records),
            "changed_behaviors": sum(record.get("changed_behavior", False) for record in records),
        }
    comparisons = {}
    for control in ("A", "B"):
        all_pairs = [(row["arms"]["C"], row["arms"][control]) for row in rows]
        valid = [(c, b) for c, b in all_pairs if c["net"] is not None and b["net"] is not None]
        diffs = [c["net"] - b["net"] for c, b in valid]
        comparisons[f"C_vs_{control}"] = {
            "planned_pairs": len(all_pairs),
            "both_admitted_pairs": len(valid),
            "C_better": sum(i > 0 for i in diffs),
            "control_better": sum(i < 0 for i in diffs),
            "ties": sum(i == 0 for i in diffs),
            "paired_net_difference": sum(diffs),
            "end_to_end_difference": {
                key: sum(c[key] - b[key] for c, b in all_pairs)
                for key in ("correct", "wrong", "unanswered")
            },
        }
    baseline = {
        key: sum(row["baseline"][key] for row in rows)
        for key in ("correct", "wrong", "unanswered", "reserved_exact", "whole_policy_exact")
    }
    return {"tasks": len(rows), "baseline": baseline, "arms": summary, "comparisons": comparisons}


def score(root):
    record = registered(root)
    seal = read(root / "sealed.json")
    if seal["registration_sha256"] != file_hash(root / "registration.json"):
        raise ValueError("the seal belongs to a different reviewer registration")
    jobs, slots = record["jobs"], seal["slots"]
    if {job["job_id"] for job in jobs} != set(slots):
        raise ValueError("reviewer slots are missing or duplicated")
    terminals = defaultdict(list)
    by_task = defaultdict(dict)
    for job in jobs:
        row = slots[job["job_id"]]
        folder = root / "jobs" / job["job_id"]
        raw = folder / "first-message.bin"
        if (
            row["first_message_sha256"] != (file_hash(raw) if raw.is_file() else None)
            or row["terminal_sha256"] != file_hash(folder / "terminal.json")
            or [row["task"], row["arm"]] != [job["task"], job["arm"]]
        ):
            raise ValueError("a sealed response or slot binding changed")
        by_task[job["task"]][job["arm"]] = row
        terminals[job["arm"]].append(row["terminal"])

    parent = Path(record["r4_root"])
    selection, _ = catalog(parent)
    domains = read(parent / "domains.json")
    live_domains = {"cedar": cedar_domain(), "sara": sara_domain()}
    panel = read(root / "custody.json")
    alternatives, reference = pairs(selection), open_cedar_reference()
    group_results = defaultdict(list)
    family_results = defaultdict(list)
    policy_results = defaultdict(list)
    results = {}
    for task, item in sorted(panel.items()):
        key = item["policy"]
        policy, mutation = selection[key], alternatives[item["mutation"]]
        family, truth = observations(key, policy, domains, reference)
        original = tuple(bit == "1" for bit in policy["original_predictions"])
        alternative = tuple(bit == "1" for bit in mutation["alternative_predictions"])
        reserved = mutation["reserved_indices"]
        if set(reserved) != set(range(len(truth))) - {
            mutation["random_index"],
            mutation["witness_index"],
        } or len(reserved) != len(set(reserved)):
            raise ValueError("primary score must exclude every shown scenario")
        domain = live_domains[policy["domain"]]
        if list(domain.rows) != domains[policy["domain"]]:
            raise ValueError("registered reference grid differs from the interpreter grid")
        natural = policy["origin"]
        baseline = counts(original, truth, reserved)
        row = {
            "policy": key,
            "family": family,
            "origin": natural,
            "mutation": mutation["id"],
            "random_distinguishes": original[mutation["random_index"]]
            != alternative[mutation["random_index"]],
            "witness_exposes_original_error": original[mutation["witness_index"]]
            != truth[mutation["witness_index"]],
            "random_exposes_original_error": original[mutation["random_index"]]
            != truth[mutation["random_index"]],
            "baseline": baseline
            | {
                "reserved_exact": baseline["wrong"] == 0,
                "whole_policy_exact": tuple(original) == tuple(truth),
            },
            "arms": {
                arm: result(
                    by_task[task][arm],
                    original,
                    alternative,
                    truth,
                    reserved,
                    mutation["order"],
                    domain,
                )
                for arm in ARMS
            },
        }
        results[task] = row
        group_results[natural].append(row)
        family_results[(natural, family)].append(row)
        policy_results[key].append(row)

    return {
        "registration_sha256": file_hash(root / "registration.json"),
        "sealed_sha256": file_hash(root / "sealed.json"),
        "planned_slots": len(jobs),
        "scores": results,
        "by_origin": {key: summarize(rows) for key, rows in group_results.items()},
        "by_policy": {key: summarize(rows) for key, rows in policy_results.items()},
        "by_family": {
            f"{origin}/{family}": summarize(rows)
            for (origin, family), rows in family_results.items()
        },
        "reviewer_usage": {arm: usage(terminals[arm]) for arm in ARMS},
        "separate_archived_setup_usage": archived_setup(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    outcome = score(args.root)
    write(args.output, outcome)
    print({key: group["comparisons"] for key, group in outcome["by_origin"].items()})


if __name__ == "__main__":
    main()
