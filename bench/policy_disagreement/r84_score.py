"""Score sealed fresh Cedar runs with family-level uncertainty and native witnesses."""

from __future__ import annotations

import argparse
from collections import Counter
from math import ceil
from pathlib import Path
from random import Random

from app.dsl.ast import Expr

from . import r83_portfolio as comparison
from . import r83e_design as questions
from . import r83fg_native as batches
from . import r84_core as core
from . import r84_panel as panel
from . import r84_run as run
from .fresh_score import expected_answer
from .r84_replay import native_witness
from .study import file_hash, read, write
from .witness import cedar_domain

AUTOMATIC = ("no_questions", "ordinary", "special")
DIAGNOSTICS = (
    "reviewed",
    "trusted_special",
    "trusted_ordinary",
    "oracle_special",
    "oracle_ordinary",
)


def receipt_rows(root, stage):
    return batches.sealed(root / "batches" / stage, run.decode(stage))


def paired_interval(differences, denominator, name):
    """Resample independent families rather than their correlated profiles."""
    rng = Random(f"{core.CONFIG.seed}/bootstrap/{name}")
    n = len(differences)
    draws = sorted(
        sum(rng.choices(differences, k=n)) / (n * denominator)
        for _ in range(core.CONFIG.bootstrap_repetitions)
    )
    return {
        "mean": sum(differences) / (n * denominator),
        "interval_95": [draws[249], draws[9749]],
        "wins": sum(v > 0 for v in differences),
        "ties": differences.count(0),
        "losses": sum(v < 0 for v in differences),
        "resamples": core.CONFIG.bootstrap_repetitions,
    }


def fixed(vector, expected, indices):
    if vector is None:
        return {
            "correct": 0,
            "wrong": 0,
            "unanswered": len(indices),
            "false_allow": 0,
            "false_deny": 0,
        }
    additions = sum(vector[i] == "1" and expected[i] == "0" for i in indices)
    withdrawals = sum(vector[i] == "0" and expected[i] == "1" for i in indices)
    return {
        "correct": len(indices) - additions - withdrawals,
        "wrong": additions + withdrawals,
        "unanswered": 0,
        "false_allow": additions,
        "false_deny": withdrawals,
    }


def profile_witness(vector, reference, domain):
    if vector is None or vector == reference["vector"]:
        return None
    expected = reference["vector"]
    index = next(i for i in range(64) if vector[i] != expected[i])
    facts = domain.rows[index]
    native = native_witness(
        reference["cedar"], Expr.model_validate(reference["reviewed"]), tuple(facts.values())
    )
    if native != (expected[index] == "1") or native == (vector[index] == "1"):
        raise ValueError("native Cedar did not confirm the reported disagreement")
    return {"index": index, "facts": facts, "cedar": native, "predicted": vector[index] == "1"}


def count_outcomes(rows, method):
    report = Counter(
        comparison.classification(row["answers"][method], row["expected"]) for row in rows
    )
    report["open"] = sum(row["answers"][method] == "open" for row in rows)
    return dict(report)


def direct_value(row):
    return row["verdict"] if row["status"] == "accepted" else "unanswered"


def family_score(key, selected, inventory, source, reference, stages, domain):
    expected = reference["vector"]
    guard = {i: expected[i] == "1" for i in source["permitted"]}
    reserved = reference["reserved"]
    if set(guard) & set(reserved) or len(guard) != 16 or len(reserved) != 48:
        raise ValueError("registered transfer partitions differ")
    vectors = {arm: row["vector"] for arm, row in selected.items()} | {"reviewed": expected}
    for arm, item in inventory["arms"].items():
        vectors[f"trusted_{arm}"] = core.choose(
            item["tree"], item["vectors"], inventory["incumbent"], questions.trusted_reply(guard)
        )["vector"]
        vectors[f"oracle_{arm}"] = max(
            item["vectors"],
            key=lambda v: fixed(v, expected, reserved)["correct"],
            default=None,
        )
    fixed_rows = {
        arm: fixed(vec, expected, reserved)
        | {
            "exact": vec == expected,
            "witness": profile_witness(vec, reference, domain) if arm in AUTOMATIC else None,
        }
        for arm, vec in vectors.items()
    }
    narratives = {}
    for case, item in reference["requests"].items():
        slot = f"{key}/{case}"
        m1, d1 = stages["mapping"][slot], stages["direct"][slot]
        mf = core.retry_result(m1, stages["mapping-retry"].get(slot))
        df = core.retry_result(d1, stages["direct-retry"].get(slot))
        answers = {"direct": direct_value(df), "direct_first": direct_value(d1)}
        for name, vec in vectors.items():
            answers[name] = core.policy_answer(vec, mf, domain)
            answers[f"{name}_first_map"] = core.policy_answer(vec, m1, domain)
        narratives[case] = {
            "expected": expected_answer(expected[i] == "1" for i in item["completions"]),
            "answers": answers,
            "facts": item["facts"],
            "mapping_first_status": m1["status"],
            "mapping_status": mf["status"],
            "mapping_first_exact": m1["status"] == "accepted" and m1["facts"] == item["facts"],
            "mapping_exact": mf["status"] == "accepted" and mf["facts"] == item["facts"],
            "mapping_facts": mf.get("facts"),
            "direct_status": df["status"],
        }
    return {
        "fixed": fixed_rows,
        "narratives": narratives,
        "singleton_trigger": inventory["singleton"],
        "signatures": inventory["arms"]["special"]["development_signatures"],
        "candidate_counts": {arm: len(item["vectors"]) for arm, item in inventory["arms"].items()},
        "selected_status": {arm: selected[arm]["status"] for arm in AUTOMATIC},
    }


def cost(rows):
    totals = Counter()
    for row in rows:
        terminal = row["terminal"]
        usage = terminal.get("usage", {})
        totals["attempts"] += 1
        totals["elapsed_ms"] += terminal.get("elapsed_ms") or 0
        totals["unmetered"] += not usage
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            totals[key] += usage.get(key, 0)
    return dict(totals)


def cost_report(stages, selection, assigned):
    standalone = {}
    maker = [row for stage in run.AUTHOR_STAGES[:-1] for row in stages[stage].values()]
    mappers = [row for stage in ("mapping", "mapping-retry") for row in stages[stage].values()]
    directs = [row for stage in ("direct", "direct-retry") for row in stages[stage].values()]
    for arm in AUTOMATIC:
        which = "special" if arm == "no_questions" else arm
        roles = run.authors.ARMS[which]
        extras = [
            row for slot, row in stages["singleton"].items() if slot.rsplit("/", 1)[1] in roles
        ]
        asked = (
            set()
            if arm == "no_questions"
            else {
                assigned[key][arm][str(event["row"])]
                for key, decisions in selection.items()
                for event in decisions[arm]["observations"]
            }
        )
        readers = [stages["questions"][slot] for slot in sorted(asked)]
        standalone[arm] = {
            "policy_setup": cost(maker + extras + readers),
            "mapping": cost(mappers),
            "total": cost(maker + extras + readers + mappers),
        }

    def token_sum(row):
        return row.get("input_tokens", 0) + row.get("output_tokens", 0)

    map_per_request = token_sum(cost(mappers)) / 192
    direct_per_request = token_sum(cost(directs)) / 192
    saving = direct_per_request - map_per_request
    setup_per_family = token_sum(standalone["special"]["policy_setup"]) / 32
    return {
        "by_phase": {key: cost(rows.values()) for key, rows in stages.items()},
        "actual_research": cost(row for stage in stages.values() for row in stage.values()),
        "standalone": standalone | {"direct": {"total": cost(directs)}},
        "token_amortization": {
            "mapping_per_request": map_per_request,
            "direct_per_request": direct_per_request,
            "special_setup_per_family": setup_per_family,
            "estimated_requests": ceil(setup_per_family / saving) if saving > 0 else None,
            "accounting": "input plus output token counts, cached subset included, unmetered attempts excluded",
        },
    }


def score(root):
    manifest = run.registered(root)
    chosen = run.policy_lock(root)
    narrative_lock = read(root / "narrative-lock.json")
    if narrative_lock.keys() != {
        f"batches/{stage}/sessions/sealed.json" for stage in run.NARRATIVE_STAGES
    } or any(file_hash(root / name) != checksum for name, checksum in narrative_lock.items()):
        raise ValueError("narrative results have not been sealed")
    sources, requests, references, excluded = panel.read_panel(
        Path(manifest["panel"]), narratives=True, labels=True
    )
    inventory = read(root / "inventory.json")
    if read(root / "inventory-lock.json")["inventory_sha256"] != file_hash(root / "inventory.json"):
        raise ValueError("scored alternatives differ from their lock")
    assigned = read(root / "question-assignments.json")
    stages = {
        stage: receipt_rows(root, stage)
        for stage in (*run.AUTHOR_STAGES, "questions", *run.NARRATIVE_STAGES)
    }
    all_sessions = [
        session
        for rows in stages.values()
        for row in rows.values()
        for session in row["terminal"].get("sessions", [])
    ]
    if len(set(all_sessions)) != len(all_sessions):
        raise ValueError("native sessions reused across registered phases")
    if chosen.keys() != references.keys() or chosen.keys() != requests.keys():
        raise ValueError("registered families disappeared")
    domain = cedar_domain()
    families = {
        key: family_score(key, chosen[key], inventory[key], sources[key], reference, stages, domain)
        for key, reference in references.items()
    }
    rows = [row for family in families.values() for row in family["narratives"].values()]
    if len(families) != 32 or len(rows) != 192:
        raise ValueError("transfer denominators differ from preregistration")
    fixed_metrics = {}
    for arm in (*AUTOMATIC, *DIAGNOSTICS):
        fixed_metrics[arm] = {
            name: sum(row["fixed"][arm][name] for row in families.values())
            for name in ("correct", "wrong", "unanswered", "exact", "false_allow", "false_deny")
        } | {
            "narrative_perfect_but_inexact": [
                key
                for key, row in families.items()
                if not row["fixed"][arm]["exact"]
                and count_outcomes(row["narratives"].values(), arm).get("correct", 0) == 6
            ],
        }
    narrative_methods = ("direct", "direct_first", *AUTOMATIC, *DIAGNOSTICS)
    narrative = {name: count_outcomes(rows, name) for name in narrative_methods}
    narrative.update(
        {
            f"{name}_first_map": count_outcomes(rows, f"{name}_first_map")
            for name in (*AUTOMATIC, "reviewed")
        }
    )
    matrix = {
        a: dict.fromkeys(("correct", "wrong", "unanswered"), 0)
        for a in ("correct", "wrong", "unanswered")
    }
    for row in rows:
        a, b = (
            comparison.classification(row["answers"][method], row["expected"])
            for method in ("direct", "special")
        )
        matrix[a][b] += 1
    for family in families.values():
        local = list(family["narratives"].values())
        family["primary_delta"] = (
            family["fixed"]["special"]["correct"] - family["fixed"]["no_questions"]["correct"]
        )
        family["narrative_counts"] = {arm: count_outcomes(local, arm) for arm in narrative_methods}
        local_answers = {i: item["expected"] for i, item in enumerate(local)}
        family["paired_vs_direct"] = comparison.paired(
            {i: item["answers"]["direct"] for i, item in enumerate(local)},
            {i: item["answers"]["special"] for i, item in enumerate(local)},
            local_answers,
        )
    secondary = {
        method: paired_interval(
            [
                row["narrative_counts"]["special"].get("correct", 0)
                - row["narrative_counts"][method].get("correct", 0)
                for row in families.values()
            ],
            6,
            f"narrative-{method}",
        )
        for method in ("direct", "ordinary", "no_questions")
    }
    strata = {}
    for label, condition in (
        ("no_distinguishing_signature", lambda n: n < 2),
        ("two_to_four_signatures", lambda n: 2 <= n <= 4),
        ("more_than_four_signatures", lambda n: n > 4),
    ):
        matching = [row for row in families.values() if condition(row["signatures"])]
        strata[label] = {
            "families": len(matching),
            "primary_fixed_gain": sum(row["primary_delta"] for row in matching),
        }
    retried_mapping = Counter((row["mapping_first_status"], row["mapping_status"]) for row in rows)
    return {
        "fixed": fixed_metrics,
        "narrative": narrative,
        "primary": paired_interval(
            [row["primary_delta"] for row in families.values()], 48, "fixed-special-vs-no-questions"
        ),
        "secondary": secondary,
        "paired_direct": matrix,
        "strata": strata,
        "families": families,
        "mapping": {
            "first_exact": sum(row["mapping_first_exact"] for row in rows),
            "final_exact": sum(row["mapping_exact"] for row in rows),
            "transitions": {f"{a}_to_{b}": count for (a, b), count in retried_mapping.items()},
            "final_status": dict(Counter(row["mapping_status"] for row in rows)),
        },
        "cost": cost_report(stages, chosen, assigned),
        "native_sessions": len(all_sessions),
        "pre_inference_exclusions": len(excluded),
        "freeze_sha256": file_hash(root / "freeze.json"),
        "policy_lock_sha256": file_hash(root / "policy-lock.json"),
        "narrative_lock_sha256": file_hash(root / "narrative-lock.json"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, score(args.root))


if __name__ == "__main__":
    main()
