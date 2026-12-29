"""Score the sealed prospective Cedar hybrid comparison and its deployment costs."""

from __future__ import annotations

import argparse
from collections import Counter
from math import ceil
from pathlib import Path

from . import r7_transfer as native
from . import r83_portfolio as portfolio
from . import r83fg_native as batches
from . import r84_core as core
from . import r84_panel as panel
from . import r84_score as metrics
from . import r86_panel as enrollment
from . import r86_run as run
from .fresh_score import expected_answer
from .r85_replay import route
from .study import file_hash, read, write
from .witness import cedar_domain

ARMS = ("direct", "formal", "hybrid", "reviewed")
MISSING = {"status": "not_routed"}


def final_row(stages, kind, key):
    first = stages[kind].get(key, MISSING)
    return core.retry_result(first, stages[f"{kind}-retry"].get(key))


def paired(rows):
    categories = ("correct", "wrong", "unanswered")
    matrix = {old: dict.fromkeys(categories, 0) for old in categories}
    for row in rows:
        direct = portfolio.classification(row["answers"]["direct"], row["expected"])
        hybrid = portfolio.classification(row["answers"]["hybrid"], row["expected"])
        matrix[direct][hybrid] += 1
    return matrix


def score_family(family, policy, reference, stages, domain):
    vector = portfolio.vector(policy["formula"], domain)
    unchecked = portfolio.vector(policy["unchecked_formula"], domain)
    target = reference["vector"]
    reserved = reference["reserved"]
    narratives = {}
    for request, expected in reference["requests"].items():
        key = f"{family}/{request}"
        mapper = final_row(stages, "mapping", key)
        direct = final_row(stages, "direct", key)
        formal = core.policy_answer(vector, mapper, domain)
        direct_answer = metrics.direct_value(direct)
        routed = route(formal, direct_answer, True)
        narratives[request] = {
            "expected": expected_answer(target[i] == "1" for i in expected["completions"]),
            "answers": {
                "direct": direct_answer,
                "formal": formal,
                "hybrid": routed["verdict"],
                "reviewed": core.policy_answer(target, mapper, domain),
            },
            "fallback_routed": formal == "unanswered",
            "provenance": routed["provenance"],
            "mapping_status": mapper["status"],
            "mapping_exact": mapper["status"] == "accepted"
            and mapper["facts"] == expected["facts"],
            "direct_status": direct["status"],
        }
    return {
        "status": policy["status"],
        "findings": policy["findings"],
        "reserved": metrics.fixed(vector, target, reserved),
        "all_profiles": metrics.fixed(vector, target, range(64)),
        "exact": vector == target,
        "witness": metrics.profile_witness(vector, reference, domain),
        "unchecked_reserved": metrics.fixed(unchecked, target, reserved),
        "unchecked_exact": unchecked == target,
        "narratives": narratives,
        "outcomes": {arm: metrics.count_outcomes(narratives.values(), arm) for arm in ARMS},
        "paired_direct_hybrid": paired(narratives.values()),
    }


def cost_report(stages, fallback, family_count, request_count):
    def records(kind, slots=None):
        return [
            row
            for stage in (kind, f"{kind}-retry")
            for key, row in stages[stage].items()
            if slots is None or key in slots
        ]

    author = list(stages["author"].values())
    mapped, direct, routed = records("mapping"), records("direct"), records("direct", fallback)

    def tokens(rows):
        row = metrics.cost(rows)
        return row.get("input_tokens", 0) + row.get("output_tokens", 0)

    direct_per = tokens(direct) / request_count
    hybrid_variable_per = tokens(mapped + routed) / request_count
    setup_per_policy = tokens(author) / family_count
    savings = direct_per - hybrid_variable_per
    return {
        "per_stage": {stage: metrics.cost(rows.values()) for stage, rows in stages.items()},
        "actual_research": metrics.cost(author + mapped + direct),
        "standalone_direct": metrics.cost(direct),
        "standalone_hybrid": {
            "total": metrics.cost(author + mapped + routed),
            "policy_setup": metrics.cost(author),
            "mapping": metrics.cost(mapped),
            "direct_fallback": metrics.cost(routed),
        },
        "amortization": {
            "policy_setup_per_family_tokens": setup_per_policy,
            "direct_per_request_tokens": direct_per,
            "hybrid_variable_per_request_tokens": hybrid_variable_per,
            "estimated_requests_per_policy": ceil(setup_per_policy / savings)
            if savings > 0
            else None,
        },
    }


def registered_rows(root):
    locks = read(root / "narrative-lock.json")
    if locks != {kind: file_hash(run.phase_receipt(root, kind)) for kind in run.NARRATIVE_STAGES}:
        raise ValueError("the sealed R8.6 narrative stages changed")
    stages = {}
    indices = read(root / "prompt-lock.json")
    for kind in run.STAGES:
        batch = root / "batches" / kind
        _, jobs = batches.verified(batch)
        if any(
            indices[kind].get(job["task"])
            != {field: job[field] for field in ("packet_sha256", "prompt_sha256")}
            for job in jobs
        ):
            raise ValueError(f"{kind} receipts do not correspond to the registered prompts")
        stages[kind] = batches.sealed(batch, run.DECODE[kind])
    native.ensure_independent(stages.values())
    return stages


def score(root):
    manifest = run.registered(root)
    panel_path = Path(manifest["panel"])
    enrollment.verify_custody(panel_path)
    sources, requests, references, excluded = panel.read_panel(
        panel_path, narratives=True, labels=True
    )
    policies = run.policy_lock(root)
    stages = registered_rows(root)
    if (
        len(sources) != run.FAMILIES
        or (
            sources.keys() != policies.keys()
            or sources.keys() != references.keys()
            or sources.keys() != requests.keys()
        )
        or policies != run.policy_record(stages["author"])
    ):
        raise ValueError("sealed policies differ from the enrolled family roster")
    keys = {f"{family}/{request}" for family, keyset in requests.items() for request in keyset}
    if len(keys) != run.FAMILIES * run.REQUESTS_PER_FAMILY or (
        stages["direct"].keys() != keys
        or stages["mapping"].keys() != run.routed_mapping_keys(policies, keys)
        or any(
            stages[f"{kind}-retry"].keys() != run.retry_keys(stages[kind])
            for kind in ("direct", "mapping")
        )
        or any(row["requests"].keys() != requests[key].keys() for key, row in references.items())
    ):
        raise ValueError("narrative generation or retry inventory differs from the frozen routes")
    domain = cedar_domain()
    families = {
        key: score_family(key, policies[key], reference, stages, domain)
        for key, reference in references.items()
    }
    rows = [row for family in families.values() for row in family["narratives"].values()]
    fallback = {
        f"{key}/{request}"
        for key, family in families.items()
        for request, row in family["narratives"].items()
        if row["fallback_routed"]
    }
    fixed = {}
    for method in ("reserved", "all_profiles", "unchecked_reserved"):
        totals = Counter()
        for family in families.values():
            totals.update(family[method])
        fixed[method] = dict(totals)
    return {
        "protocol": run.VERSION,
        "primary": metrics.paired_interval(
            [
                family["outcomes"]["hybrid"].get("correct", 0)
                - family["outcomes"]["direct"].get("correct", 0)
                for family in families.values()
            ],
            run.REQUESTS_PER_FAMILY,
            "r86-primary-hybrid-direct",
        ),
        "family_count": len(families),
        "request_count": len(rows),
        "narratives": {arm: metrics.count_outcomes(rows, arm) for arm in ARMS},
        "paired_direct_hybrid": paired(rows),
        "routing": dict(Counter(row["provenance"] for row in rows)),
        "fallback_routed": len(fallback),
        "mapping_exact": sum(row["mapping_exact"] for row in rows),
        "fixed": fixed,
        "exact": sum(family["exact"] for family in families.values()),
        "unchecked_exact": sum(family["unchecked_exact"] for family in families.values()),
        "cost": cost_report(stages, fallback, len(families), len(rows)),
        "pre_enrollment_exclusions": len(excluded),
        "families": families,
        "freeze_sha256": file_hash(root / "freeze.json"),
        "policy_lock_sha256": file_hash(root / "policy-lock.json"),
        "narrative_lock_sha256": file_hash(root / "narrative-lock.json"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, score(args.study))


if __name__ == "__main__":
    main()
