"""Score locked decisions and sealed answers after all authoring phases."""

from __future__ import annotations

import argparse
from collections import Counter
from itertools import product
from pathlib import Path

from app.compiler.evaluator import evaluate

from .design import WITNESS_SCOPE
from .logic import Domain, formula, profile_id
from .run import CEDAR_RECEIPT, digest, direct, read, require_fields, rows, verify, write

REVIEWED = {
    "cedar": {
        "before": "not suspended and ((member and not edit) or (owner and edit))",
        "after": "not suspended and ((member and not edit) or (owner and edit)) "
        "and (not restricted or approved)",
    },
    "sara": {
        "trigger": "(joint_return or surviving_spouse) and agi_usd > 300000 "
        "and (tax_year < 2018 or tax_year >= 2026)"
    },
}
TYPED_ARMS = ("candidate_a", "candidate_b", "source", "witness", "reviewed")


def cedar_reference():
    versions = read(CEDAR_RECEIPT)["families"]["desk"]["versions"]
    return {
        key: set(versions[name]["allowed"])
        for key, name in (("before", "base"), ("after", "tighten"))
    }


def sara_reference(facts):
    year = facts["tax_year"]
    return (
        (facts["joint_return"] or facts["surviving_spouse"])
        and facts["agi_usd"] > 300000
        and not 2018 <= year <= 2025
    )


def development_check(family, policies, native):
    domain = Domain(family)
    if family == "cedar":
        checks = [
            (target, facts, answer(profile_id(facts) in native[target]))
            for facts in domain.cedar_profiles(heldout=False)
            for target in ("before", "after")
        ]
    else:
        checks = [
            (
                "trigger",
                {
                    "joint_return": False,
                    "surviving_spouse": True,
                    "tax_year": year,
                    **({} if income is None else {"agi_usd": income}),
                },
                expected,
            )
            for year, income, expected in (
                (2017, 300000, "no"),
                (2017, 300001, "yes"),
                (2018, 300001, "no"),
                (2025, 300001, "no"),
                (2026, 300001, "yes"),
                (2017, None, "open"),
            )
        ]
    outcomes = [
        domain.verdict(policies[target], facts) == expected for target, facts, expected in checks
    ]
    return {"correct": sum(outcomes), "checks": len(outcomes)}


def answer(value):
    return "yes" if value else "no"


def fixed_inputs(family, native):
    if family == "cedar":
        domain = Domain(family)
        return [
            {
                "id": f"{profile_id(facts)}-{target}",
                "facts": facts,
                "target": target,
                "truth": answer(profile_id(facts) in native[target]),
            }
            for facts in domain.cedar_profiles(heldout=True)
            for target in ("before", "after")
        ]
    rows = product(
        WITNESS_SCOPE["sara"]["evaluation_years"],
        ((False, False), (True, False), (False, True)),
        (0, 299900, 299999, 300000, 300001, 300135, 600000),
    )
    return [
        {
            "id": f"{year}-{int(joint)}{int(spouse)}-{income}",
            "target": "trigger",
            "facts": facts,
            "truth": answer(sara_reference(facts)),
        }
        for year, (joint, spouse), income in rows
        for facts in [
            dict(tax_year=year, joint_return=joint, surviving_spouse=spouse, agi_usd=income)
        ]
    ]


def label(value, truth):
    if value == "blocked":
        return "blocked"
    if value not in ("yes", "no", "open"):
        return "unanswered"
    return "correct" if value == truth else "wrong"


def case_mapping(row, domain):
    if row["transport"] != "captured":
        return {"status": row["transport"]}
    value = row["response"]
    try:
        if value.get("status") == "abstain":
            require_fields(value, "status", "reason")
            return value
        require_fields(value, "status", "facts")
        if value["status"] != "mapped":
            raise ValueError("unexpected mapping status")
        facts = value["facts"]
        premise = domain.check_facts(facts)
        if not domain.check(domain.solver(*premise)):
            return {"status": "inconsistent", "facts": facts}
        return value
    except (ValueError, RuntimeError) as error:
        return {"status": "invalid", "reason": str(error)}


def compared_policies(family, candidates, reviews):
    return {
        "candidate_a": candidates["A"].get("formulas"),
        "candidate_b": candidates["B"].get("formulas"),
        "source": reviews["source"].get("formulas"),
        "witness": reviews["witness"].get("formulas"),
        "reviewed": REVIEWED[family],
    }


def fixed_score(family, policies, native):
    domain = Domain(family)
    compiled = {
        arm: {key: formula(text, domain.fields) for key, text in values.items()}
        for arm, values in policies.items()
        if values
    }
    fixed = fixed_inputs(family, native)
    for row in fixed:
        target, facts, truth = row["target"], row["facts"], row["truth"]
        outcomes = {
            arm: answer(evaluate(words[target], facts))
            if (words := compiled.get(arm))
            else "blocked"
            for arm in TYPED_ARMS
        }
        if outcomes["reviewed"] != truth:
            raise ValueError(f"reviewed control disagrees with independent oracle at {row['id']}")
        row["outcomes"] = outcomes
        row["classes"] = {arm: label(value, truth) for arm, value in outcomes.items()}
    result = {
        "rows": fixed,
        "counts": {arm: dict(Counter(row["classes"][arm] for row in fixed)) for arm in TYPED_ARMS},
        "paired": {
            "corrections": [
                row["id"]
                for row in fixed
                if row["classes"]["source"] != "correct" and row["classes"]["witness"] == "correct"
            ],
            "regressions": [
                row["id"]
                for row in fixed
                if row["classes"]["source"] == "correct" and row["classes"]["witness"] != "correct"
            ],
        },
    }
    if family == "cedar":
        profiles = {profile_id(facts) for facts in domain.cedar_profiles(heldout=True)}
        expected = (
            (native["before"] - native["after"]) & profiles,
            (native["after"] - native["before"]) & profiles,
        )
        paired = {}
        for arm in TYPED_ARMS:
            if arm not in compiled:
                paired[arm] = {"status": "blocked"}
                continue
            allowed = {
                target: {
                    row["id"].split("-")[0]
                    for row in fixed
                    if row["target"] == target and row["outcomes"][arm] == "yes"
                }
                for target in ("before", "after")
            }
            withdrawn, added = (
                allowed["before"] - allowed["after"],
                allowed["after"] - allowed["before"],
            )
            paired[arm] = {
                "withdrawn": sorted(withdrawn),
                "added": sorted(added),
                "exact": (withdrawn, added) == expected,
                "spurious": len(withdrawn - expected[0]) + len(added - expected[1]),
                "missing": len(expected[0] - withdrawn) + len(expected[1] - added),
            }
        result["exact_revision_sets"] = paired
        result["expected_revision_sets"] = {
            "withdrawn": sorted(expected[0]),
            "added": sorted(expected[1]),
        }
    return result


def known_case_truth(case, domain, native):
    family, facts, target = case["family"], case["facts"], case["target"]
    if family == "sara":
        if "agi_usd" in facts:
            return answer(sara_reference(facts))
        choices = {sara_reference(facts | {"agi_usd": income}) for income in (0, 700000)}
    else:
        profiles = [
            row
            for row in domain.cedar_profiles(heldout=True)
            if all(row[key] == value for key, value in facts.items())
        ]
        if not profiles:
            raise ValueError("Cedar case escaped the frozen held-out groups")
        choices = {profile_id(row) in native[target] for row in profiles}
    return "open" if len(choices) == 2 else answer(choices.pop())


def verify_case(case, policies, mapping, initial, second, native):
    family, target = case["family"], case["target"]
    domain = Domain(family)
    facts = case["facts"]
    truth = known_case_truth(case, domain, native)
    if truth != domain.verdict(REVIEWED[family][target], facts):
        raise ValueError("independent reference disagrees with reviewed case control")
    mapping = case_mapping(mapping, domain)
    outcomes = {"direct_initial": direct(initial)["verdict"], "direct": direct(second)["verdict"]}
    for arm in ("source", "witness", "reviewed"):
        policy = policies[arm]
        if policy is None:
            outcomes[arm] = "blocked"
        elif mapping["status"] != "mapped":
            outcomes[arm] = "unanswered"
        else:
            try:
                outcomes[arm] = domain.verdict(policy[target], mapping["facts"])
            except RuntimeError:
                outcomes[arm] = "unanswered"
    return {
        "family": family,
        "target": target,
        "truth": truth,
        "facts": facts,
        "mapping": mapping,
        "mapping_exact": mapping.get("facts") == facts,
        "outcomes": outcomes,
        "classes": {arm: label(outcome, truth) for arm, outcome in outcomes.items()},
    }


def usage(all_slots, names):
    totals = Counter()
    for key in names:
        row = all_slots.get(key)
        if row is None:
            totals["blocked_jobs"] += 1
            continue
        totals["issued_jobs"] += 1
        metering = row["terminal"].get("usage", {})
        if not metering:
            totals["unmetered_jobs"] += 1
        else:
            totals.update(
                {
                    field: metering.get(field, 0)
                    for field in ("input_tokens", "cached_input_tokens", "output_tokens")
                }
            )
    return dict(totals)


def reuse_costs(cases, slots):
    cost = {}
    for family in ("cedar", "sara"):
        ids = [key for key, case in cases.items() if case["family"] == family]
        setup = [f"author-{family}-a", f"author-{family}-b"]
        cost[family] = {}
        for count in (1, 3, 6):
            prefix = ids[:count]
            maps = [f"mapping-{key}" for key in prefix]
            cost[family][count] = {
                "direct": usage(
                    slots, [f"{arm}-{key}" for arm in ("initial", "second") for key in prefix]
                ),
                "source": usage(slots, setup + [f"source-{family}"] + maps),
                "witness": usage(slots, setup + [f"witness-{family}"] + maps),
                "reviewed": usage(slots, maps),
            }
    return cost


def score(root):
    verify(root)
    raw_seals = {stage: rows(root, stage) for stage in ("candidate", "review", "case", "second")}
    slots = {key: row for seal in raw_seals.values() for key, row in seal.items()}
    sessions = [
        session for slot in slots.values() for session in slot["terminal"].get("sessions", [])
    ]
    if len(sessions) != len(set(sessions)):
        raise ValueError("a model session was reused")
    candidates, reviews = read(root / "candidate-lock.json"), read(root / "review-lock.json")
    native = cedar_reference()
    policies = {
        family: compared_policies(family, locked["candidates"], reviews[family])
        for family, locked in candidates.items()
    }
    fixed = {family: fixed_score(family, values, native) for family, values in policies.items()}
    cases = {
        key: verify_case(
            case,
            policies[case["family"]],
            slots[f"mapping-{key}"],
            slots[f"initial-{key}"],
            slots[f"second-{key}"],
            native,
        )
        for key, case in read(root / "cases-in-custody.json").items()
    }
    case_arms = ("direct_initial", "direct", "source", "witness", "reviewed")
    return {
        "seals": {stage: digest(root / stage / "sealed.json") for stage in raw_seals},
        "fixed_inputs": fixed,
        "cases": cases,
        "case_counts": {
            arm: dict(Counter(row["classes"][arm] for row in cases.values())) for arm in case_arms
        },
        "comparisons": {family: value["comparison"] for family, value in candidates.items()},
        "reviews": reviews,
        "planned_slots": 44,
        "n_terminal_slots": len(slots),
        "unique_sessions": len(sessions),
        "transport_counts": dict(Counter(slot["transport"] for slot in slots.values())),
        "usage": usage(slots, sorted(slots)),
        "reuse_cost": reuse_costs(cases, slots),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, score(args.root))


if __name__ == "__main__":
    main()
