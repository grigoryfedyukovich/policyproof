"""Score the registered E1 comparisons after both ledgers close."""

import argparse
import json
from collections import Counter
from pathlib import Path

from prepare import RUN, pin, read, save

from bench.answer_specific_comparison import _bootstrap

REFERENCES = {"yes", "no", "unresolved_under_allowed_evidence", "unadjudicated"}
BINARY = {"yes", "no"}
OUTPUTS = BINARY | {"semantic_abstain", "operational_failure", "not_run"}
SUPPORTED = {"tp", "tn"}
ERRORS = {"fp", "fn", "unsupported_yes", "unsupported_no"}
COSTS = ("input_tokens", "output_tokens", "latency_ms", "source_operations")


def outcome(reference, answer):
    if answer in {"operational_failure", "not_run"}:
        return answer
    if reference == "unadjudicated":
        return "unadjudicated"
    if reference == "unresolved_under_allowed_evidence":
        return f"unsupported_{answer}" if answer in BINARY else "justified_abstention"
    if answer == "semantic_abstain":
        return f"avoidable_abstention_{reference}"
    return {("yes", "yes"): "tp", ("no", "no"): "tn", ("no", "yes"): "fp", ("yes", "no"): "fn"}[
        reference, answer
    ]


def metrics(rows, refs):
    dispositions = Counter(outcome(refs[case], row["output"]) for case, row in rows.items())
    attempted = len(rows) - dispositions["not_run"]
    reference_counts = Counter(refs[case] for case in rows)
    support = sum(dispositions[x] for x in SUPPORTED)
    errors = sum(dispositions[x] for x in ERRORS)
    emitted = sum(row["output"] in BINARY for row in rows.values())
    unknown_binaries = sum(
        row["output"] in BINARY and refs[case] == "unadjudicated" for case, row in rows.items()
    )
    recorded_costs = {
        cost: [row.get(cost) for row in rows.values() if row["output"] != "not_run"]
        for cost in COSTS
    }
    return {
        "enrolled": len(rows),
        "model_attempts": attempted,
        "dispositions": dict(dispositions),
        "supported_throughput_attempted": support / attempted if attempted else None,
        "supported_throughput_enrolled": support / len(rows) if rows else None,
        "supported_yes_recall": dispositions["tp"] / reference_counts["yes"]
        if reference_counts["yes"]
        else None,
        "supported_no_recall": dispositions["tn"] / reference_counts["no"]
        if reference_counts["no"]
        else None,
        "binary_commitments": emitted,
        "unadjudicated_binary_commitments": unknown_binaries,
        "binary_risk_observed_bounds": [errors / emitted, (errors + unknown_binaries) / emitted]
        if emitted
        else None,
        **{
            cost: {
                "sum": sum(x for x in values if x is not None),
                "unknown_attempts": values.count(None),
            }
            for cost, values in recorded_costs.items()
        },
    }


def score(cohort, references, inference):
    cases = {r["case"]: r for r in cohort["cases"]}
    refs = references["reference_by_case"]
    results = inference["by_case"]
    if set(refs) != set(cases) or set(results) != set(cases):
        raise ValueError("closed ledgers must retain every enrolled case")
    if set(refs.values()) - REFERENCES:
        raise ValueError("unknown reference category")
    arms = {"baseline": {}}
    for case, item in cases.items():
        registered = item["inference_slots"]
        if set(results[case]) != set(registered):
            raise ValueError("missing or extra inference slot")
        for arm, row in results[case].items():
            if row.get("output") not in OUTPUTS or type(row.get("model_attempts")) is not int:
                raise ValueError("invalid inference outcome or missing first-attempt record")
            if row["model_attempts"] != int(row["output"] != "not_run"):
                raise ValueError("first-call budget and result state disagree")
            for field in COSTS:
                cost = row.get(field)
                if cost is not None and (type(cost) is not int or cost < 0):
                    raise ValueError("invalid cost")
            if row.get("source_operations", 0) != 0:
                raise ValueError("this registration is fixed-information only")
            arms.setdefault(arm, {})[case] = row
    if not any(row["model_attempts"] for values in arms.values() for row in values.values()):
        raise ValueError("no collected inference attempts")
    paired = {}
    for arm, treated in arms.items():
        if arm == "baseline":
            continue
        baseline = {case: arms["baseline"][case] for case in treated}
        changes = Counter(
            (outcome(refs[c], baseline[c]["output"]), outcome(refs[c], r["output"]))
            for c, r in treated.items()
        )
        group_refs = {
            c: {"reference": refs[c], "policy_group": cases[c]["family"]} for c in treated
        }
        cluster = (
            None
            if "+" in arm
            else _bootstrap(
                {
                    c: {"answer": r["output"] if r["output"] in BINARY else "abstain"}
                    for c, r in treated.items()
                },
                {
                    c: {"answer": r["output"] if r["output"] in BINARY else "abstain"}
                    for c, r in baseline.items()
                },
                group_refs,
            )
        )
        reference_mix = Counter(refs[case] for case in treated)
        qualified = reference_mix["yes"] + reference_mix["no"]
        supported_baseline = sum(
            outcome(refs[case], r["output"]) in SUPPORTED for case, r in baseline.items()
        )
        usable = {case: row for case, row in treated.items() if row["output"] != "not_run"}
        paired[arm] = {
            "reference_mix": dict(reference_mix),
            "maximum_additional_supported_on_assigned_cases": qualified - supported_baseline,
            "unavailable_slots": len(treated) - len(usable),
            "unavailable_slot_reasons": dict(
                Counter(
                    row.get("reason", "unspecified")
                    for row in treated.values()
                    if row["output"] == "not_run"
                )
            ),
            "same_cases_baseline": metrics(baseline, refs),
            "available_card_only_descriptive": {
                "baseline": metrics({case: baseline[case] for case in usable}, refs),
                "treated": metrics(usable, refs),
            },
            "treated": metrics(treated, refs),
            "transitions": {
                f"{before}->{after}": v for (before, after), v in sorted(changes.items())
            },
            "gained_supported": sum(
                count for (a, b), count in changes.items() if a not in SUPPORTED and b in SUPPORTED
            ),
            "lost_supported": sum(
                count for (a, b), count in changes.items() if a in SUPPORTED and b not in SUPPORTED
            ),
            "bootstrap_on_determinate_references": cluster,
        }
    return {
        "baseline": metrics(arms["baseline"], refs),
        "reference_distribution": dict(Counter(refs.values())),
        "paired": paired,
    }


def main():
    # Both file formats are evaluator-side. Neither is a request template.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", type=Path)
    parser.add_argument("inference", type=Path)
    args = parser.parse_args()
    roster = RUN / "cohort.json"
    registered = pin(roster.read_bytes())
    references, inference = read(args.references), read(args.inference)
    if references.get("closed") is not True or inference.get("closed") is not True:
        raise ValueError("source and inference ledgers must close first")
    if (
        references.get("cohort_sha256") != registered
        or inference.get("cohort_sha256") != registered
    ):
        raise ValueError("cohort hash mismatch")
    ref_hash = pin(args.references.read_bytes())
    if inference.get("pre_dispatch_reference_sha256") != ref_hash:
        raise ValueError("reference ledger does not match its pre-dispatch pin")
    result = score(read(roster), references, inference)
    saved = save(
        "score.json",
        {
            "reference_sha256": ref_hash,
            "inference_sha256": pin(args.inference.read_bytes()),
            **result,
        },
    )
    print(
        json.dumps(
            {"score_sha256": saved, "ref_distribution": result["reference_distribution"]},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
