"""Retry only the ten unfinished R8 narrative mappings and score their interaction."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r8_trial as previous
from . import r83_portfolio as portfolio
from . import r83fg_native as batch
from . import r83fg_replay as replay
from .authoring import parse_json
from .fresh_score import expected_answer, usage
from .r8_synthesis import narrative_prediction
from .review_trial import CEDAR_VOCABULARY
from .study import file_hash, read, write
from .witness import cedar_domain

INSTRUCTIONS = (
    "Extract the facts explicitly stated in the scenario. Use the six Boolean fields below. "
    "Omit any field the scenario leaves unspecified. In particular, unspecified action means "
    "omit edit; edit=false means the text explicitly requests reading. Preserve false values "
    "when the text explicitly states a negation. Give one exact, uniquely occurring scenario "
    "excerpt supporting each field. Return exactly one JSON object with status mapped, facts "
    "(an object of field names and Boolean values), and support (the same field names and "
    "literal scenario excerpts). A partial mapping is valid. If no fact can be mapped, return "
    "only status abstain and a reason. Use no outside information or tools."
)


def packet(scenario):
    return {"scenario": scenario, "fields": CEDAR_VOCABULARY, "instructions": INSTRUCTIONS}


def decode(raw, issued):
    reply = parse_json(raw)
    if reply.get("status") == "abstain":
        if (
            set(reply) != {"status", "reason"}
            or not isinstance(reply["reason"], str)
            or not reply["reason"].strip()
        ):
            raise ValueError("abstention requires an explanation")
        return reply
    if set(reply) != {"status", "facts", "support"} or reply["status"] != "mapped":
        raise ValueError("expected mapped facts and support")
    facts, support = reply["facts"], reply["support"]
    if (
        not isinstance(facts, dict)
        or not isinstance(support, dict)
        or not facts
        or set(facts) != set(support)
        or set(facts) - set(CEDAR_VOCABULARY)
        or any(type(value) is not bool for value in facts.values())
    ):
        raise ValueError("each registered typed fact needs its own support")
    spans = {}
    for key, text in support.items():
        if not isinstance(text, str) or not text.strip() or issued["scenario"].count(text) != 1:
            raise ValueError("fact support must be an exact unique excerpt from the scenario")
        start = issued["scenario"].index(text)
        spans[key] = {"excerpt": text, "start": start, "end": start + len(text)}
    return {"status": "accepted", "facts": facts, "support_spans": spans}


def scenario_inventory(baseline):
    _, archives, _, _, _, _ = replay.inputs(baseline)
    table = {}
    for cohort, root in archives.items():
        mappings = (previous.r6 if cohort == "r6" else previous.r7).sealed(root, "case")
        cases = read(root / "case-custody.json")
        for key, case in cases.items():
            record = mappings[f"map.{key}"]
            table[f"{cohort}-{key}"] = record, case
    return table


def register(baseline, root, offline):
    table = scenario_inventory(baseline)
    packets = {
        key: packet(case["scenario"])
        for key, (mapping, case) in table.items()
        if mapping["status"] in replay.FAILURES
    }
    if len(packets) != 10 or Counter(table[key][0]["status"] for key in packets) != {
        "timeout": 7,
        "abstain": 3,
    }:
        raise ValueError("mapping batch differs from the ten registered failure cases")
    if read(offline)["baseline_sha256"] != file_hash(baseline / "selection-lock.json"):
        raise ValueError("offline replay refers to a different baseline")
    batch.register(
        root,
        "mapping",
        packets,
        (baseline / "selection-lock.json", offline),
        (__file__, replay.__file__),
    )


def score(baseline, root, policy=None):
    _, archives, catalog, _, _, frozen = replay.inputs(baseline)
    recovered = batch.sealed(root, decode)
    table = scenario_inventory(baseline)
    if set(recovered) != {
        key for key, (row, _) in table.items() if row["status"] in replay.FAILURES
    }:
        raise ValueError("mapping retries do not match the original failures")
    data = portfolio.panel_data(archives)
    expanded = {}
    if policy is not None:
        from .r83f_expansion import locked_selection

        expanded = locked_selection(policy, baseline)
    cases, mapping_audit = {}, {}
    domain = cedar_domain()
    for full, (original, case) in table.items():
        cohort, family = full.split("-", 1)[0], case["family"]
        key = f"{cohort}-{family}"
        if catalog[key]["family"] != family:
            raise ValueError("wrong case family")
        held, _, _, _, mappings = data[cohort]
        truth = expected_answer(held[family]["rows"][str(i)] for i in case["completion_indices"])
        current = recovered.get(full, original)
        if original["status"] == "accepted" and current is not original:
            raise ValueError("an accepted mapping was replaced")
        incumbent = frozen[key]["random_split"]["vector"]
        reference = portfolio.vector(held[family]["reviewed"], domain)
        base = narrative_prediction([incumbent], original, domain)
        mapped = narrative_prediction([incumbent], current, domain)
        direct = mappings[f"direct.{full.split('-', 1)[1]}"]
        direct_value = direct["verdict"] if direct["status"] == "accepted" else "unanswered"
        answers = {
            "baseline": base,
            "mapping_only": mapped,
            "direct": direct_value,
            "archived_direct_fallback": replay.direct_fallback(
                original["status"], base, direct_value
            )[0],
            "reviewed_original": narrative_prediction([reference], original, domain),
            "reviewed_recovered": narrative_prediction([reference], current, domain),
        }
        for arm, choice in expanded.get(key, {}).items():
            vector = choice["vector"]
            answers[f"{arm}_policy_only"] = narrative_prediction([vector], original, domain)
            answers[f"{arm}_combined"] = narrative_prediction([vector], current, domain)
        cases[full] = {
            "answers": answers,
            "truth": truth,
            "old_mapping": original["status"],
            "new_mapping": current["status"],
        }
        if full in recovered:
            reference_facts = case["facts"]
            values = current.get("facts", {})
            mapping_audit[full] = {
                "old_status": original["status"],
                "new_status": current["status"],
                "facts": values,
                "reference_facts": reference_facts,
                "exact": current["status"] == "accepted" and values == reference_facts,
                "unsupported_or_wrong_fields": sorted(
                    key for key, val in values.items() if reference_facts.get(key) is not val
                ),
                "omitted_fields": sorted(set(reference_facts) - set(values)),
                "support_spans": current.get("support_spans", {}),
                "reviewed_verdict": answers["reviewed_recovered"],
                "random_verdict": mapped,
                "truth": truth,
            }
    return {
        "cases": cases,
        "mapping_audit": mapping_audit,
        "totals": {
            name: replay.outcome_counts(cases.values(), name)
            for name in next(iter(cases.values()))["answers"]
        },
        "statuses": dict(Counter(row["status"] for row in recovered.values())),
        "cost": usage(recovered.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("register", "launch", "seal", "score"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--offline", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 9))
    args = parser.parse_args()
    if args.action == "register":
        if args.baseline is None or args.offline is None:
            parser.error("register requires --baseline and --offline")
        register(args.baseline, args.root, args.offline)
    elif args.action == "launch":
        batch.launch(args.root, args.workers)
    elif args.action == "seal":
        batch.seal(args.root, decode)
    else:
        if args.baseline is None or args.output is None:
            parser.error("score requires --baseline and --output")
        write(args.output, score(args.baseline, args.root, args.policy))


if __name__ == "__main__":
    main()
