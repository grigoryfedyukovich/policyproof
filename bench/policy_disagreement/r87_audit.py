"""Audit the sealed R8.6 routes and replay request-level Cedar counterexamples."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from . import r83_portfolio as portfolio
from . import r84_core as core
from . import r84_panel as panel
from . import r84_score as metrics
from . import r86_run as run
from . import r86_score as scorer
from .fresh_score import expected_answer
from .r84_replay import native_witness
from .study import file_hash, read, stable, write
from .witness import cedar_domain


def compatible_profiles(domain, facts):
    return [
        index
        for index, row in enumerate(domain.rows)
        if all(row[key] == value for key, value in facts.items())
    ]


def transition(rows):
    col = dict.fromkeys(("both_correct", "hybrid_only", "direct_only", "both_wrong"), 0)
    verdicts = Counter()
    for row in rows:
        direct, hybrid = (row["answers"][key] for key in ("direct", "hybrid"))
        good = (direct == row["expected"], hybrid == row["expected"])
        col[
            {
                (True, True): "both_correct",
                (False, True): "hybrid_only",
                (True, False): "direct_only",
                (False, False): "both_wrong",
            }[good]
        ] += 1
        if good == (False, False):
            verdicts["same" if direct == hybrid else "different"] += 1
    return col | {"both_wrong_verdicts": dict(verdicts)}


def checked_error(indices, vector, reference, domain, formal, expected):
    target = reference["vector"]
    reviewed = Expr.model_validate(reference["reviewed"])
    profiles = []
    for index in indices:
        facts = domain.rows[index]
        cedar = native_witness(reference["cedar"], reviewed, tuple(facts.values()))
        if cedar != (target[index] == "1"):
            raise ValueError("Cedar differs from the enrolled reference")
        profiles.append(
            {
                "index": index,
                "facts": facts,
                "cedar": cedar,
                "formal": vector[index] == "1",
            }
        )
    witness = next((row for row in profiles if row["cedar"] != row["formal"]), None)
    if (
        witness is None
        or expected_answer(row["cedar"] for row in profiles) != expected
        or expected_answer(row["formal"] for row in profiles) != formal
    ):
        raise ValueError("the reported verdict error does not reproduce over compatible profiles")
    return {"witness": witness, "compatible_profiles": profiles}


def audit(archive):
    root = archive / "study"
    manifest = run.registered(root)
    baseline = scorer.score(root)
    score_path = archive / "score.json"
    if score_path.read_bytes() != stable(baseline):
        raise ValueError("the archived R8.6 score did not reproduce")
    policies = run.policy_lock(root)
    stages = scorer.registered_rows(root)
    _, _, references, _ = panel.read_panel(Path(manifest["panel"]), narratives=True, labels=True)
    jobs = read(root / "batches/author/sessions/registration.json")["jobs"]
    policy_ids = {item["task"]: item["job_id"] for item in jobs}
    domain = cedar_domain()
    requests = {}
    errors = {}
    hidden = {}
    for family, old in baseline["families"].items():
        reference = references[family]
        vector = portfolio.vector(policies[family]["formula"], domain)
        if not old["exact"] and old["outcomes"]["formal"].get("correct") == 6:
            witness = old["witness"]
            if witness is None:
                raise ValueError("narrative-perfect inexact policy lacks a witness")
            hidden[family] = witness
        for request, row in old["narratives"].items():
            key = f"{family}/{request}"
            mapping = scorer.final_row(stages, "mapping", key)
            direct = scorer.final_row(stages, "direct", key)
            if metrics.direct_value(direct) != row["answers"]["direct"]:
                raise ValueError("direct receipt differs from the scored verdict")
            record = row | {"family": family, "request": request, "policy_id": policy_ids[family]}
            requests[key] = record
            if row["fallback_routed"]:
                if row["answers"]["hybrid"] != row["answers"]["direct"]:
                    raise ValueError("fallback changed the direct reply")
                continue
            facts = mapping["facts"]
            profile_indices = compatible_profiles(domain, facts)
            case = reference["requests"][request]
            if (
                mapping["status"] != "accepted"
                or facts != case["facts"]
                or set(profile_indices) != set(case["completions"])
                or core.policy_answer(vector, mapping, domain) != row["answers"]["formal"]
                or row["answers"]["hybrid"] != row["answers"]["formal"]
            ):
                raise ValueError("a scored formal route does not reproduce")
            record.update(mapping_facts=facts, completion_indices=profile_indices)
            if row["answers"]["formal"] != row["expected"]:
                errors[key] = {
                    "family": family,
                    "request": request,
                    "expected": row["expected"],
                    "formal": row["answers"]["formal"],
                    "direct": row["answers"]["direct"],
                    **checked_error(
                        profile_indices,
                        vector,
                        reference,
                        domain,
                        row["answers"]["formal"],
                        row["expected"],
                    ),
                }
    all_rows = list(requests.values())
    checked = [row for row in all_rows if not row["fallback_routed"]]
    fallback = [row for row in all_rows if row["fallback_routed"]]
    mapping_failures = [row for row in fallback if row["mapping_status"] != "not_routed"]
    groups = {
        "all": transition(all_rows),
        "checked": transition(checked),
        "fallback": transition(fallback),
    }
    if (len(all_rows), len(checked), len(fallback), len(errors), len(hidden)) != (
        192,
        160,
        32,
        16,
        7,
    ):
        raise ValueError("archived route or witness counts differ from R8.6")
    correct = baseline["narratives"]["hybrid"]["correct"]
    fallback_wrong = sum(row["answers"]["direct"] != row["expected"] for row in fallback)
    mapping_wrong = sum(row["answers"]["direct"] != row["expected"] for row in mapping_failures)
    return {
        "protocol": "policyproof-r87-offline-audit-v1",
        "r86_score_sha256": file_hash(score_path),
        "r86_study_freeze_sha256": baseline["freeze_sha256"],
        "r86_policy_lock_sha256": baseline["policy_lock_sha256"],
        "r86_narrative_lock_sha256": baseline["narrative_lock_sha256"],
        "requests": requests,
        "transitions": groups,
        "errors": errors,
        "errors_by_family": dict(Counter(row["family"] for row in errors.values())),
        "errors_by_verdict": dict(
            Counter(f"{e['expected']}_as_{e['formal']}" for e in errors.values())
        ),
        "narrative_perfect_inexact": hidden,
        "ceilings": {
            "hybrid": correct,
            "mapping_only_on_executable_policies": correct + mapping_wrong,
            "all_missing_formal_coverage": correct + fallback_wrong,
            "oracle_direct_or_hybrid": len(all_rows) - groups["all"]["both_wrong"],
            "reviewed_policies_on_existing_mappings": (
                baseline["narratives"]["reviewed"]["correct"] + groups["fallback"]["both_correct"]
            ),
        },
        "mapping_failure_cases": len(mapping_failures),
        "new_benchmark_calls": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, audit(args.archive))


if __name__ == "__main__":
    main()
