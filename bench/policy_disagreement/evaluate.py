"""Open reference decisions only after the alternative/witness selection has frozen."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from bench.policy_authoring_feedback.logic import formula
from bench.policy_authoring_feedback.score import sara_reference

from .study import CEDAR, REPO, file_hash, read, write
from .witness import CEDAR_FIELDS, Theory, cedar_domain

C2 = REPO / "evidence/cedar-c2"
NATIVE_RECEIPT = C2 / "intake/receipt.json"


def profile(row):
    return "".join("1" if row[key] else "0" for key in CEDAR_FIELDS)


def open_cedar_reference():
    parent = CEDAR / "study"
    reg = read(parent / "registration.json")
    custody_file = parent / "custody.json"
    if (
        file_hash(custody_file) != reg["custody_sha256"]
        or file_hash(NATIVE_RECEIPT) != reg["c2_receipt_sha256"]
    ):
        raise ValueError("Cedar reference bytes differ from the qualified study")
    for runtime, h in reg["c2_cli_sha256"].items():
        receipt = C2 / runtime / "cli.json"
        data = read(receipt)
        if (
            file_hash(receipt) != h
            or data["decisions"] != 1024
            or data["witnesses"] != 25
            or data["receipt_sha256"] != reg["c2_receipt_sha256"]
        ):
            raise ValueError(f"missing qualified native Cedar replay for {runtime}")
    native = read(NATIVE_RECEIPT)
    mapping = read(CEDAR / "document-custody.json")
    reference = {
        key: {
            "family": family,
            "allowed": set(native["families"][family]["versions"][revision]["allowed"]),
        }
        for family, revisions in mapping.items()
        for revision, key in revisions.items()
    }
    saved = read(custody_file)["allowed"]
    if set(saved) != set(reference) or any(
        set(rows) != reference[key]["allowed"] for key, rows in saved.items()
    ):
        raise ValueError("C3 decisions disagree with independent Cedar tables")
    reference["cedar-desk"] = {
        "family": "desk",
        "allowed": set(native["families"]["desk"]["versions"]["tighten"]["allowed"]),
    }
    return reference


def observations(key, item, domains, cedar):
    rows = domains[item["domain"]]
    if item["domain"] == "cedar":
        policy = cedar[key]
        truth = [profile(row) in policy["allowed"] for row in rows]
        return policy["family"], truth
    return "section68", [sara_reference(row) for row in rows]


def score_edit(record, original, reference):
    alternative = [bit == "1" for bit in record["alternative_predictions"]]
    witnessed, sampled = record["witness_index"], record["random_index"]
    if len(original) != len(alternative) or len(original) != len(reference):
        raise ValueError("candidate and reference grids differ")
    reserved = set(range(len(original))) - {witnessed, sampled}
    if sorted(reserved) != record["reserved_indices"]:
        raise ValueError("reserved score includes an assignment shown to an arm")
    if original[witnessed] == alternative[witnessed]:
        raise ValueError("frozen witness does not distinguish the candidates")
    removed = sorted(
        index
        for index in reserved
        if original[index] != reference[index] and alternative[index] == reference[index]
    )
    introduced = sorted(
        index
        for index in reserved
        if original[index] == reference[index] and alternative[index] != reference[index]
    )
    return {
        "witness_exposes_original_error": original[witnessed] != reference[witnessed],
        "random_exposes_original_error": original[sampled] != reference[sampled],
        "random_distinguishes": original[sampled] != alternative[sampled],
        "random_exposes_error_and_distinguishes": (
            original[sampled] != alternative[sampled] and original[sampled] != reference[sampled]
        ),
        "witness_reference": reference[witnessed],
        "random_reference": reference[sampled],
        "reserved_count": len(reserved),
        "corrections_if_alternative_used": removed,
        "regressions_if_alternative_used": introduced,
        "net_errors_removed_if_alternative_used": len(removed) - len(introduced),
    }


def missing_fact_controls():
    domain = cedar_domain()
    expr = formula(
        "not suspended and (not restricted or approved) and ((member and not edit) or (owner and edit))",
        domain.fields,
    )
    # Same policy and five mapped coordinates; only action remains undetermined.
    original = {
        "member": False,
        "owner": False,
        "restricted": True,
        "suspended": False,
        "approved": True,
    }
    contrasting = original | {"member": True}
    denial = domain.possible(Theory(expr), original)
    open_case = domain.possible(Theory(expr), contrasting)
    if (denial.status, denial.values, open_case.status, open_case.values) != (
        "decided",
        (False,),
        "open",
        (False, True),
    ):
        raise RuntimeError("missing-action controls fail the reviewed Cedar policy")
    return {"c05": asdict(denial), "contrasting_member": asdict(open_case)}


def evaluate(root):
    receipt = read(root / "freeze.json")
    if (
        file_hash(root / "selection.json") != receipt["selection_sha256"]
        or file_hash(root / "domains.json") != receipt["domains_sha256"]
        or file_hash(CEDAR / "study/sealed.json") != receipt["c3_seal_sha256"]
        or any(file_hash(REPO / file) != h for file, h in receipt["code_sha256"].items())
    ):
        raise ValueError("frozen-label-free inputs or implementation changed")
    selection = read(root / "selection.json")
    domains = read(root / "domains.json")
    cedar = open_cedar_reference()
    policies, groups = {}, {}
    for key, item in selection.items():
        policies[key] = row = {"status": item["status"], "origin": item["origin"]}
        group = groups.setdefault(
            item["origin"],
            {
                "counts": Counter(),
                "families": set(),
                "families_with_original_errors": set(),
                "families_with_witness": set(),
                "families_with_exposed_error": set(),
            },
        )
        count = group["counts"]
        count["originals_planned"] += 1
        if item["status"] != "executable":
            count[f"original_{item['status']}"] += 1
            continue
        family, truth = observations(key, item, domains, cedar)
        group["families"].add(family)
        original = [bit == "1" for bit in item["original_predictions"]]
        if len(original) != len(truth):
            raise ValueError("original does not cover its declared domain")
        bad = [
            idx for idx, pair in enumerate(zip(original, truth, strict=True)) if pair[0] != pair[1]
        ]
        row.update(family=family, fixed_inputs=len(truth), original_errors=bad, mutations={})
        count["executable_originals"] += 1
        count["perfect_originals"] += not bad
        count["original_wrong_decisions"] += len(bad)
        count["original_decisions_checked"] += len(truth)
        if bad:
            group["families_with_original_errors"].add(family)
        uncovered = set()
        sampled_bad = set()
        for candidate in item["mutations"]:
            count["proposed_edits"] += 1
            status = candidate["status"]
            count[f"edit_{status}"] += 1
            if status != "distinguished":
                continue
            outcome = score_edit(candidate, original, truth)
            row["mutations"][candidate["id"]] = outcome
            group["families_with_witness"].add(family)
            if outcome["witness_exposes_original_error"]:
                count["distinguishing_scenarios_exposing_original_error"] += 1
                uncovered.add(candidate["witness_index"])
            if outcome["random_distinguishes"]:
                count["random_distinguishes"] += 1
            if outcome["random_exposes_original_error"]:
                count["random_scenarios_exposing_original_error"] += 1
                sampled_bad.add(candidate["random_index"])
            if outcome["random_exposes_error_and_distinguishes"]:
                count["random_distinguishes_and_exposes_original_error"] += 1
            count["exhaustive_profiles_until_first_difference"] += candidate["exhaustive"][
                "profiles_examined_until_witness"
            ]
            count["positive_net_edits"] += outcome["net_errors_removed_if_alternative_used"] > 0
            count["strict_repairs"] += (
                bool(outcome["corrections_if_alternative_used"])
                and not outcome["regressions_if_alternative_used"]
            )
        count["unique_original_error_profiles_exposed"] += len(uncovered)
        count["unique_original_error_profiles_randomly_seen"] += len(sampled_bad)
        if uncovered:
            group["families_with_exposed_error"].add(family)
        row["witness_error_indices"] = sorted(uncovered)
        row["random_error_indices"] = sorted(sampled_bad)

    summaries = {
        name: {
            key: sorted(value) if isinstance(value, set) else dict(value)
            for key, value in group.items()
        }
        for name, group in groups.items()
    }
    return {
        "frozen_selection_sha256": receipt["selection_sha256"],
        "groups": summaries,
        "policies": policies,
        "missing_fact_controls": missing_fact_controls(),
        "reviewers_executed": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = evaluate(args.root)
    write(args.output, result)
    print({name: summary["counts"] for name, summary in result["groups"].items()})


if __name__ == "__main__":
    main()
