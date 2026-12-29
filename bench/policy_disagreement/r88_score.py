"""Score sealed R8.8 source diagnostics against the unchanged R8.7 evidence."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from app.dsl.ast import Expr

from . import r83_portfolio as portfolio
from . import r84_panel as panel
from . import r84_score as metrics
from . import r86_run, r86_score, r87_score, r87_trial
from . import r88_context as ctx
from . import r88_replay as replay
from .fresh_score import expected_answer
from .r84_replay import native_witness
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain


def native_profile(reference, domain, index):
    facts = domain.rows[index]
    verdict = native_witness(
        reference["cedar"], Expr.model_validate(reference["reviewed"]), tuple(facts.values())
    )
    if verdict != (reference["vector"][index] == "1"):
        raise ValueError("native Cedar disagrees with the enrolled table")
    return {"index": index, "facts": facts, "cedar": verdict}


def compare_errors(score, shared, csv_path):
    sol, luna = (score["arms"][arm]["requests"] for arm in ("sol", "luna"))
    fields = {}
    kinds, verdicts, incorrect = Counter(), Counter(), Counter()
    for key, row in sol.items():
        verdict, route = (row["replacement"][field] for field in ("verdict", "route"))
        correct = verdict == row["expected"]
        if route == "formal":
            verdicts[verdict] += 1
            if not correct:
                incorrect[(verdict, row["expected"])] += 1
        if correct:
            continue
        kinds["shared_formal" if key in shared else route] += 1
        fields[key] = {
            "request_id": key,
            "expected": row["expected"],
            "archived_direct": row["answers"]["direct"],
            "archived_formal": row["answers"]["formal"],
            "luna_replacement_verdict": luna[key]["replacement"]["verdict"],
            "luna_replacement_route": luna[key]["replacement"]["route"],
            "sol_replacement_verdict": verdict,
            "sol_replacement_route": route,
            "sol_agreement_verdict": row["agreement"]["verdict"],
            "shared_formal_error": str(key in shared),
        }
    with csv_path.open(newline="") as stream:
        supplied = list(csv.DictReader(stream))
    recorded = {row["request_id"]: row for row in supplied}
    if len(recorded) != len(supplied) or recorded != fields:
        raise ValueError("the supplied Sol errors differ from the archived results")
    return {
        "matched_csv_rows": len(supplied),
        "error_routes": dict(kinds),
        "formal_verdicts": dict(verdicts),
        "incorrect_formal_verdicts": [
            {"verdict": verdict, "expected": expected, "count": count}
            for (verdict, expected), count in sorted(incorrect.items())
        ],
    }


def sensitivity(score, family):
    sol = score["arms"]["sol"]["requests"]
    cases = {
        name: {key: row["answers"][name] for key, row in sol.items()}
        for name in r87_score.REFERENCE_ARMS
    }
    for arm, result in score["arms"].items():
        for method in r87_score.METHODS:
            cases[f"{arm}_{method}"] = {
                key: row[method]["verdict"] for key, row in result["requests"].items()
            }
    return {
        arm: {
            "all_correct": sum(verdict == sol[key]["expected"] for key, verdict in rows.items()),
            "excluded_family_correct": sum(
                verdict == sol[key]["expected"]
                for key, verdict in rows.items()
                if sol[key]["family"] == family
            ),
            "retained_correct": sum(
                verdict == sol[key]["expected"]
                for key, verdict in rows.items()
                if sol[key]["family"] != family
            ),
        }
        for arm, rows in cases.items()
    }


def checked_edits(variants, original, reference, domain, rows, source, readings):
    result = {}
    for patch in variants:
        vector = portfolio.vector(patch["derived_formula"], domain)
        expected = reference["vector"]
        introduced = [
            native_profile(reference, domain, index) | {"predicted": predicted == "1"}
            for index, (before, predicted, target) in enumerate(
                zip(original, vector, expected, strict=True)
            )
            if before == target != predicted
        ]
        changes = {}
        for key, row in rows.items():
            before = row["answers"]["hybrid"]
            after = (
                row["answers"]["direct"]
                if row["fallback_routed"]
                else expected_answer(r87_score.possible(vector, row["completion_indices"]))
            )
            if before != after:
                changes[key] = {"before": before, "after": after, "expected": row["expected"]}
        fixed = metrics.fixed(vector, expected, range(64))
        if fixed != patch["all_profile_score"]:
            raise ValueError("archived patch did not reproduce")
        result[patch["kind"]] = {
            "reason": patch["reason"],
            "source_rules": patch["source_rules"],
            "fixed": fixed,
            "new_false_allows": [w for w in introduced if w["predicted"]],
            "new_false_denials": [w for w in introduced if not w["predicted"]],
            "narrative_changes": changes,
            "source_audit": asdict(
                ctx.audit(source, readings, replay.decision_table(domain, patch["derived_formula"]))
            ),
        }
    return result


def shared_analysis(stored, readings, incumbent, references, domain, rows, shared, patches):
    results = {}
    for alias, family in stored["identities"].items():
        if family not in replay.SHARED:
            continue
        source = stored["sources"][alias]
        reference = references[family]
        table = {
            replay.profile(row): decision == "1"
            for row, decision in zip(domain.rows, reference["vector"], strict=True)
        }
        source_vs_cedar = ctx.audit(source, readings[alias], table)
        family_rows = {key: row for key, row in rows.items() if row["family"] == family}
        shared_witnesses = {}
        for key, error in shared.items():
            if key not in family_rows:
                continue
            index = error["witness"]["index"]
            checked = native_profile(reference, domain, index)
            if checked["cedar"] is not True or index not in family_rows[key]["completion_indices"]:
                raise ValueError("shared denial witness did not reproduce")
            probe = replay.profile(checked["facts"])
            traces = ctx.audit(source, readings[alias], table, (probe,)).flagged_profiles
            shared_witnesses[key] = {
                "recorded": error,
                "cedar_replay": checked,
                "source_traces": [asdict(witness) for witness in traces],
            }
        original = portfolio.vector(incumbent[family]["formula"], domain)
        results[family] = {
            "reference_source_audit": asdict(source_vs_cedar),
            "shared_denials": shared_witnesses,
            "before_fixed": metrics.fixed(original, reference["vector"], range(64)),
            "archived_edits": checked_edits(
                patches[family], original, reference, domain, family_rows, source, readings[alias]
            ),
        }
    return results


def score(root, errors):
    stored, readings = replay.bound_readings(root)
    diagnostic_path = root / "diagnostic.json"
    diagnostic = read(diagnostic_path)
    if (
        diagnostic["protocol"] != replay.PROTOCOL
        or diagnostic["readings_sha256"] != file_hash(root / "readings.json")
        or read(root / "diagnostic-lock.json")
        != {
            "diagnostic_sha256": file_hash(diagnostic_path),
        }
    ):
        raise ValueError("source decisions must be sealed before scoring")
    r87 = Path(stored["r87"])
    baseline = read(r87 / "score.json")
    manifest, authors = r87_trial.sealed(r87 / "study")
    archive = Path(manifest["archive"]) / "study"
    incumbent = r86_run.policy_lock(archive)
    stages = r86_score.registered_rows(archive)
    _, _, references, _ = panel.read_panel(Path(manifest["panel"]), narratives=True, labels=True)
    inputs = read(Path(manifest["audit"]))["requests"]
    domain = cedar_domain()
    sol = dict(authors["sol"])
    prior = baseline["arms"]["sol"]
    flags = {}
    for family, finding in diagnostic["flags"].items():
        row = sol[family]
        unchecked = row["unchecked"]
        if (
            row["status"] != "flagged"
            or unchecked["status"] != "accepted"
            or finding["candidate_sha256"] != digest(stable(unchecked["formula"]))
        ):
            raise ValueError("diagnosed candidate differs from the sealed submission")
        if finding["may_admit"]:
            sol[family] = row | {"status": "accepted", "formula": unchecked["formula"]}
        ref = references[family]
        vector = portfolio.vector(unchecked["formula"], domain)
        flags[family] = {
            "admitted_in_diagnostic_replay": finding["may_admit"],
            "unchanged_candidate_fixed": metrics.fixed(vector, ref["vector"], range(64)),
            "unchanged_candidate_exact": vector == ref["vector"],
            "candidate_witness": metrics.profile_witness(vector, ref, domain),
        }
    revised = r87_score.evaluate_arm(sol, inputs, incumbent, references, stages, domain, "r88")
    if not any(flag["admitted_in_diagnostic_replay"] for flag in flags.values()) and (
        any(revised[k] != prior[k] for k in ("requests", "policy_status", "fixed"))
    ):
        raise ValueError("replay changed routes or scores without releasing a source flag")
    shared = read(r87 / "shared-errors.json")["incumbent_wrong_verdict_persists_in_both"]
    patches = read(r87 / "source-replay.json")["families"]
    usage = Counter()
    for item in stored["review_evidence"].values():
        usage.update(item["usage"])
    return {
        "protocol": replay.PROTOCOL,
        "development_only": True,
        "new_authoring_calls": 0,
        "source_review_sessions": len(stored["review_evidence"]),
        "source_review_usage": dict(usage),
        "diagnostic_sha256": file_hash(diagnostic_path),
        "flags": flags,
        "before": {key: prior[key] for key in ("policy_status", "fixed", "methods")},
        "after": {key: revised[key] for key in ("policy_status", "fixed", "methods")},
        "route_or_verdict_changes": {
            key: {
                method: {"before": prior["requests"][key][method], "after": row[method]}
                for method in r87_score.METHODS
                if prior["requests"][key][method] != row[method]
            }
            for key, row in revised["requests"].items()
            if any(prior["requests"][key][method] != row[method] for method in r87_score.METHODS)
        },
        "verified_sol_errors": compare_errors(baseline, shared, errors),
        "approval_06_exclusion": sensitivity(baseline, "approval-state-06"),
        "shared_families": shared_analysis(
            stored, readings, incumbent, references, domain, inputs, shared, patches
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("sol_errors_csv", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, score(args.study, args.sol_errors_csv))


if __name__ == "__main__":
    main()
