"""Score paired R8.8c scope admission, narrative routing, and standalone cost."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app.dsl.ast import Expr
from app.verifier.cedar import CedarRevision, _Cedar

from . import r83_portfolio as portfolio
from . import r84_core as core
from . import r84_panel as panel
from . import r84_score as metrics
from . import r86_run
from . import r88c_run as run
from . import r88c_trial as trial
from .fresh_score import expected_answer
from .fresh_trial import CEDAR
from .r85_replay import route
from .r86_score import MISSING
from .study import file_hash, write
from .witness import cedar_domain

MODELS = ("luna", "sol")
GATES = ("original", "revised")
POLICIES = tuple((model, gate) for model in MODELS for gate in GATES)
HYBRIDS = tuple(f"{model}_{gate}" for model, gate in POLICIES)
METHODS = ("direct_luna", "direct_sol", *HYBRIDS, "agreement")


def native_regressions(indices, reference, domain, vector):
    """Replay each newly incorrect profile against the enrolled native Cedar policy."""
    if not indices:
        return []
    witnesses = []
    with TemporaryDirectory(prefix="policyproof-r88c-cedar-") as work:
        revision = CedarRevision(
            reference["cedar"].encode(), Expr.model_validate(reference["reviewed"])
        )
        cedar = _Cedar(CEDAR, Path(work), revision, revision)
        cedar.validate("before")
        for index in indices:
            facts = domain.rows[index]
            decision = cedar.decide("before", tuple(facts.values()))
            predicted = vector[index] == "1"
            if decision != (reference["vector"][index] == "1") or decision == predicted:
                raise ValueError("regression did not reproduce in native Cedar")
            witnesses.append(
                {
                    "index": index,
                    "facts": facts,
                    "cedar": decision,
                    "predicted": predicted,
                    "kind": "false_allow" if predicted else "false_deny",
                }
            )
    return witnesses


def fixed_scores(family_policies, reference, domain):
    target = reference["vector"]
    all_indices = range(len(domain.rows))
    vectors, scores, regressions = {}, {}, {}
    for model, gate in POLICIES:
        key = f"{model}_{gate}"
        row = family_policies[model][gate]
        vector = portfolio.vector(row["formula"], domain) if row["status"] == "accepted" else None
        vectors[key] = vector
        scores[key] = {
            "status": row["status"],
            "exact": vector == target,
            "all_profiles": metrics.fixed(vector, target, all_indices),
            "reserved": metrics.fixed(vector, target, reference["reserved"]),
        }
    for model in MODELS:
        old, new = (vectors[f"{model}_{gate}"] for gate in GATES)
        if old is not None and old != new:
            raise ValueError("the revised gate changed an originally admitted candidate")
        indices = [
            i
            for i in all_indices
            if new is not None and new[i] != target[i] and (old is None or old[i] == target[i])
        ]
        witnesses = native_regressions(indices, reference, domain, new)
        regressions[model] = {
            "newly_admitted": old is None and new is not None,
            "newly_admitted_inexact": old is None and new is not None and new != target,
            "new_false_allows": sum(witness["predicted"] for witness in witnesses),
            "new_false_denials": sum(not witness["predicted"] for witness in witnesses),
            "witnesses": witnesses,
        }
    return scores, vectors, regressions


def final_reply(stages, role, key):
    return core.retry_result(stages[role].get(key, MISSING), stages[run.NARRATIVES[role]].get(key))


def narrative(key, reference_case, target, vectors, stages, domain):
    facts = final_reply(stages, "mapping", key)
    direct = {model: final_reply(stages, f"direct-{model}", key) for model in MODELS}
    formal = {
        method: core.policy_answer(vector, facts, domain) for method, vector in vectors.items()
    }
    direct_answers = {f"direct_{model}": metrics.direct_value(row) for model, row in direct.items()}
    fallback = direct_answers["direct_luna"]
    hybrid = {method: route(verdict, fallback, True) for method, verdict in formal.items()}
    agreement = formal["luna_revised"]
    if agreement == "unanswered" or agreement != formal["sol_revised"]:
        agreement = "unanswered"
    hybrid["agreement"] = route(agreement, fallback, True)
    return {
        "expected": expected_answer(
            target[index] == "1" for index in reference_case["completions"]
        ),
        "answers": direct_answers | {method: row["verdict"] for method, row in hybrid.items()},
        "formal": formal,
        "routes": {method: row["provenance"] for method, row in hybrid.items()},
        "direct_statuses": {model: row["status"] for model, row in direct.items()},
        "mapping_status": facts["status"],
        "mapping_exact": facts["status"] == "accepted"
        and facts["facts"] == reference_case["facts"],
    }


def family_cost(family, family_policies, requests, stages):
    authors = {model: stages[f"author-{model}"][family] for model in MODELS}
    readers = [stages[reader][family] for reader in run.READERS if family in stages[reader]]

    def attempts(stage, keys):
        return [
            stages[phase][key]
            for phase in (stage, run.NARRATIVES[stage])
            for key in keys
            if key in stages[phase]
        ]

    mappings = attempts("mapping", requests)
    directs = {model: attempts(f"direct-{model}", requests) for model in MODELS}

    def cost_parts(setup, source, maps, fallback):
        return {
            "author": metrics.cost(setup),
            "source_review": metrics.cost(source),
            "mapping": metrics.cost(maps),
            "direct": metrics.cost(fallback),
            "total": metrics.cost(setup + source + maps + fallback),
        }

    standalone = {f"direct_{model}": cost_parts([], [], [], directs[model]) for model in MODELS}

    def fallback_for(method):
        cases = [key for key, row in requests.items() if row["routes"][method] != "formal"]
        return attempts("direct-luna", cases)

    for model, gate in POLICIES:
        method = f"{model}_{gate}"
        reviewed = gate == "revised" and trial.reviewable(family_policies[model]["original"])
        admitted = family_policies[model][gate]["status"] == "accepted"
        standalone[method] = cost_parts(
            [authors[model]],
            readers if reviewed else [],
            mappings if admitted else [],
            fallback_for(method),
        )
    both_revised = all(
        family_policies[model]["revised"]["status"] == "accepted" for model in MODELS
    )
    standalone["agreement"] = cost_parts(
        list(authors.values()), readers, mappings if both_revised else [], fallback_for("agreement")
    )
    return {
        "standalone": standalone,
        "research": cost_parts(
            list(authors.values()), readers, mappings, directs["luna"] + directs["sol"]
        ),
    }


def paired_narratives(rows, before, after):
    categories = ("correct", "wrong", "unanswered")
    transitions = {old: dict.fromkeys(categories, 0) for old in categories}
    for row in rows:
        old, new = (
            portfolio.classification(row["answers"][method], row["expected"])
            for method in (before, after)
        )
        transitions[old][new] += 1
    return {
        "transitions": transitions,
        "gains": sum(transitions[outcome]["correct"] for outcome in ("wrong", "unanswered")),
        "losses": sum(transitions["correct"][outcome] for outcome in ("wrong", "unanswered")),
    }


def score_family(family, policies, reference, stages, domain):
    fixed, vectors, regressions = fixed_scores(policies, reference, domain)
    cases = {
        f"{family}/{request}": narrative(
            f"{family}/{request}", case, reference["vector"], vectors, stages, domain
        )
        for request, case in reference["requests"].items()
    }
    return {
        "fixed": fixed,
        "regressions": regressions,
        "source_audits": {model: policies[model]["source_audit"] for model in MODELS},
        "requests": cases,
        "narrative_outcomes": {
            method: metrics.count_outcomes(cases.values(), method) for method in METHODS
        },
        "paired_sol": paired_narratives(cases.values(), "sol_original", "sol_revised"),
        "cost": family_cost(family, policies, cases, stages),
    }


def totals(rows):
    counts = Counter()
    for row in rows:
        counts.update(row)
    return dict(counts)


def comparisons(families, requests_per_family):
    pairs = {
        "sol_revised_minus_original": ("sol_original", "sol_revised"),
        "luna_revised_minus_original": ("luna_original", "luna_revised"),
        "sol_minus_luna_original": ("luna_original", "sol_original"),
        "sol_minus_luna_revised": ("luna_revised", "sol_revised"),
        "direct_sol_minus_luna": ("direct_luna", "direct_sol"),
        "sol_revised_minus_direct_luna": ("direct_luna", "sol_revised"),
        "sol_revised_minus_direct_sol": ("direct_sol", "sol_revised"),
        "agreement_minus_sol_revised": ("sol_revised", "agreement"),
    }
    rows = [item for family in families.values() for item in family["requests"].values()]
    result = {}
    for key, (before, after) in pairs.items():
        differences = [
            family["narrative_outcomes"][after].get("correct", 0)
            - family["narrative_outcomes"][before].get("correct", 0)
            for family in families.values()
        ]
        result[key] = paired_narratives(rows, before, after) | {
            "interval": metrics.paired_interval(differences, requests_per_family, f"r88c/{key}"),
        }
    return result


def score(root):
    panel_path, policies, stages = run.sealed(root)
    sources, requests, references, _ = panel.read_panel(panel_path, narratives=True, labels=True)
    if (
        sources.keys() != requests.keys()
        or sources.keys() != references.keys()
        or any(sources.keys() != rows.keys() for rows in policies.values())
        or any(
            requests[family].keys() != row["requests"].keys() for family, row in references.items()
        )
    ):
        raise ValueError("score inventory differs from enrolled policies and requests")
    domain = cedar_domain()
    families = {
        key: score_family(
            key,
            {model: policies[f"author-{model}"][key] for model in MODELS},
            reference,
            stages,
            domain,
        )
        for key, reference in references.items()
    }
    rows = [row for family in families.values() for row in family["requests"].values()]
    exact = {
        method: sum(family["fixed"][method]["exact"] for family in families.values())
        for method in HYBRIDS
    }
    differences = [
        int(family["fixed"]["sol_revised"]["exact"]) - int(family["fixed"]["sol_original"]["exact"])
        for family in families.values()
    ]
    return {
        "protocol": trial.PROTOCOL,
        "family_count": len(families),
        "request_count": len(rows),
        "primary_sol_exact": {
            "original": exact["sol_original"],
            "revised": exact["sol_revised"],
            "delta": sum(differences),
            "denominator": len(families),
            "interval": metrics.paired_interval(differences, 1, "r88c/exact-sol"),
        },
        "fixed": {
            method: {
                "exact": exact[method],
                "all_profiles": totals(
                    family["fixed"][method]["all_profiles"] for family in families.values()
                ),
                "reserved": totals(
                    family["fixed"][method]["reserved"] for family in families.values()
                ),
            }
            for method in HYBRIDS
        },
        "regressions": {
            model: totals(
                {k: v for k, v in family["regressions"][model].items() if k != "witnesses"}
                for family in families.values()
            )
            for model in MODELS
        },
        "narrative_outcomes": {method: metrics.count_outcomes(rows, method) for method in METHODS},
        "paired_narratives": comparisons(families, r86_run.REQUESTS_PER_FAMILY),
        "routes": {
            method: dict(Counter(row["routes"][method] for row in rows))
            for method in (*HYBRIDS, "agreement")
        },
        "cost": {
            "research": metrics.cost(row for stage in stages.values() for row in stage.values()),
            "by_stage": {name: metrics.cost(stage.values()) for name, stage in stages.items()},
            "standalone": {
                method: totals(
                    family["cost"]["standalone"][method]["total"] for family in families.values()
                )
                for method in METHODS
            },
        },
        "families": families,
        "freeze_sha256": file_hash(root / "freeze.json"),
        "execution_lock_sha256": file_hash(root / "execution-lock.json"),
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
