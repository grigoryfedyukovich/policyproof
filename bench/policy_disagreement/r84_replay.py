"""Replay the development selections and mappings from sealed native receipts."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app.dsl.ast import Expr
from app.verifier.cedar import CedarRevision, _Cedar

from . import r83_portfolio as portfolio
from . import r83e_design, r83e_trial, r83f_expansion, r83fg_native, r83fg_replay, r83g_mapping
from . import r84_core as core
from .fresh_policies import FAMILIES as R6
from .fresh_score import expected_answer
from .fresh_trial import CEDAR
from .r8_synthesis import bits, fixed_counts
from .study import digest, file_hash, read, write
from .transfer_policies import FAMILIES as R77
from .witness import cedar_domain


def replay_units(root):
    e = root / "r8.3e/reader"
    fg = root / "r8.3f-g"
    upstream = root / "r8.3/expansion"
    parent, archives, catalog, previous, _, _ = r83fg_replay.inputs(e)
    live_e, _ = r83e_trial.verified(e)
    design, _ = r83e_design.checked_design(Path(live_e["offline"]))
    e_choices = r83e_trial.choose_all(design, read(e / "custody.json"), r83e_trial.sealed(e))
    if e_choices != read(e / "selections.json"):
        raise ValueError("R8.3e reader selections differ from the saved native answers")
    authors = r83fg_native.sealed(fg / "authors", r83f_expansion.author_decode)
    _, _, _, _, original, triggered = r83f_expansion.panel(e, upstream)
    retained = r83f_expansion.locked_selection(fg / "policy", e)
    question_rows, old_questions, registry = r83f_expansion.question_data(fg / "policy", e)
    new_maps = r83fg_native.sealed(fg / "mapping", r83g_mapping.decode)
    older_maps = r83g_mapping.scenario_inventory(e)
    domain = cedar_domain()
    units = {}
    for key, item in catalog.items():
        source, cohort, family = item["source"], item["cohort"], item["family"]
        permitted = previous["families"][key]["permitted"]
        incumbent = e_choices[key]["random_split"]["vector"]
        alternatives = {}
        for arm, roles in r83f_expansion.ARMS.items():
            if key not in triggered:
                alternatives[arm] = [incumbent]
                continue
            authored = {role: authors[f"{key}.{role}"] for role in roles}
            combined = r83f_expansion.enriched(original[key], authored, source, domain)
            alternatives[arm] = portfolio.compiled_vectors(combined, domain)
        units[key] = {
            "identity": digest(source.encode()),
            "incumbent": incumbent,
            # The legacy experiment keyed RNG by the original family name. Keep its registered seed identity.
            "seed": f"{r83f_expansion.SEED}/{key}",
            "arms": alternatives,
            "permitted": permitted,
            "reader_packets": registry[key],
            "cases": {
                case_id: core.retry_result(old, new_maps.get(case_id))
                for case_id, (old, case) in older_maps.items()
                if case_id.startswith(f"{cohort}-") and case["family"] == family
            },
        }
    return parent, archives, catalog, original, retained, units, old_questions | question_rows


def infer(units, replies):
    domain = cedar_domain()
    result = {}
    for row in units.values():
        choices = {}
        for arm, vectors in row["arms"].items():
            tree = core.plan(vectors, row["permitted"], row["seed"])
            choices[arm] = core.choose(
                tree,
                vectors,
                row["incumbent"],
                r83e_trial.reader_reply(row["reader_packets"][arm], replies),
            )
        result[row["identity"]] = {
            "choices": choices,
            "case_answers": {
                key: core.policy_answer(choices["special"]["vector"], value, domain)
                for key, value in row["cases"].items()
            },
        }
    return result


def native_witness(cedar, reviewed, profile):
    with TemporaryDirectory(prefix="policyproof-r84-cedar-") as work:
        revision = CedarRevision(cedar.encode(), reviewed)
        runner = _Cedar(CEDAR, Path(work), revision, revision)
        runner.validate("before")
        return runner.decide("before", profile)


def audit(root):
    _, archives, catalog, original, retained, units, replies = replay_units(root)
    inferred = infer(units, replies)
    renamed = {
        f"renamed-{position}": row
        | {
            "arms": dict(reversed(tuple(row["arms"].items()))),
            "cases": dict(reversed(tuple(row["cases"].items()))),
        }
        for position, row in enumerate(reversed(tuple(units.values())))
    }
    if inferred != infer(renamed, dict(reversed(tuple(replies.items())))):
        raise ValueError("reordered and renamed receipt replay differed")
    data = portfolio.panel_data(archives)
    paired = Counter()
    fixed = Counter()
    families = {}
    domain = cedar_domain()
    for key, info in catalog.items():
        cohort, name = info["cohort"], info["family"]
        held, guard, authored, cases, mappings = data[cohort]
        result = inferred[units[key]["identity"]]
        if result["choices"] != retained[key]:
            raise ValueError("replay did not reproduce the historical chosen policy and path")
        selected = result["choices"]["special"]["vector"]
        labels = {int(i): value for i, value in held[name]["rows"].items()}
        full = {int(i): value for i, value in (held[name]["rows"] | guard[name]).items()}
        reference = bits(full[i] for i in range(64))
        fixed["correct"] += fixed_counts(selected, labels)["correct"]
        exact = selected == reference
        fixed["exact"] += exact
        earlier = [row["vector"] for row in original[key]["candidates"]]
        whole = portfolio.vector(authored[name], domain)
        specialist = core.pool(earlier + units[key]["arms"]["special"], whole)
        union = core.pool(specialist + units[key]["arms"]["ordinary"], units[key]["incumbent"])
        for method, pool in (
            ("conditional_oracle", units[key]["arms"]["special"]),
            ("earlier_plus_specialist_oracle", specialist),
            ("all_available_oracle", union),
        ):
            fixed[method] += max(fixed_counts(vector, labels)["correct"] for vector in pool)
        good = 0
        for case_id, case in cases.items():
            if case["family"] != name:
                continue
            truth = expected_answer(labels[i] for i in case["completion_indices"])
            answer = result["case_answers"][f"{cohort}-{case_id}"]
            direct = mappings[f"direct.{case_id}"]
            prior = direct["verdict"] if direct["status"] == "accepted" else "unanswered"
            paired[
                portfolio.classification(prior, truth), portfolio.classification(answer, truth)
            ] += 1
            good += answer == truth
        witness = None
        if good == 6 and not exact:
            index = next(i for i in labels if (selected[i] == "1") != labels[i])
            facts = domain.rows[index]
            original_policy = (R6 if cohort == "r6" else R77)[name]
            decision = native_witness(
                original_policy.cedar,
                Expr.model_validate(held[name]["reviewed"]),
                tuple(facts.values()),
            )
            if decision is not labels[index] or decision == (selected[index] == "1"):
                raise ValueError("native Cedar did not confirm the saved disagreement")
            witness = {
                "profile": index,
                "facts": facts,
                "cedar": decision,
                "selected": selected[index] == "1",
            }
        families[key] = {
            "fixed_correct": fixed_counts(selected, labels)["correct"],
            "exact": exact,
            "narrative_correct": good,
            "witness": witness,
        }
    total = sum(row["narrative_correct"] for row in families.values())
    if (fixed["correct"], fixed["exact"], total, fixed["conditional_oracle"]) != (745, 9, 92, 745):
        raise ValueError("archived development results did not reproduce")
    return {
        "configuration": core.CONFIG.record(),
        "fixed": dict(fixed),
        "narrative_correct": total,
        "narrative_perfect_families": sum(
            row["narrative_correct"] == 6 for row in families.values()
        ),
        "paired_direct": {
            lhs: {rhs: paired[lhs, rhs] for rhs in r83fg_replay.OUTCOMES}
            for lhs in r83fg_replay.OUTCOMES
        },
        "families": families,
        "rename_and_reorder_parity": True,
        "new_sessions": 0,
        "accepted_mappings_retained": 86,
        "failed_mappings_recovered": 10,
        "archived_baseline_sha256": file_hash(root / "r8.3e/reader/selection-lock.json"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, audit(args.evidence_root))


if __name__ == "__main__":
    main()
