"""Freeze and score the offline R8.5 citation, routing and inventory replays."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r83_portfolio as portfolio
from . import r84_core as core
from . import r84_panel as panel
from . import r84_run as run
from . import r84_score as metrics
from . import r85_contract as contract
from .authoring import parse_json, recover_json
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

VIEWS = {"registered": "transfer-results.json", "audited": "transport-sensitivity.json"}
VARIANTS = {
    "A": ("frozen", False),
    "B": ("frozen", True),
    "C": ("recovered", False),
    "D": ("recovered", True),
}
PHASES = ("whole", "whole-diagnostic")


def shape(value):
    if not isinstance(value, dict):
        return None
    fields = {}
    for key in ("citation", "citations"):
        if key not in value:
            continue
        item = value[key]
        fields[key] = {"type": type(item).__name__}
        if isinstance(item, list):
            fields[key]["count"] = len(item)
            fields[key]["items"] = [
                sorted(cite) if isinstance(cite, dict) else None for cite in item
            ]
    return fields


def admission(root, stage):
    folder = root / "batches" / stage / "sessions"
    sealed = metrics.receipt_rows(root, stage)
    results = {}
    for job in read(folder / "registration.json")["jobs"]:
        key = job["task"]
        entry = sealed[key]
        paths = folder / "jobs" / job["job_id"]
        packet = read(paths / "packet.json")
        raw = (paths / "first-message.bin").read_bytes()
        if (
            entry["status"] != "invalid"
            or entry["terminal"]["status"] != "captured"
            or file_hash(paths / "prompt.txt") != job["prompt_sha256"]
            or file_hash(paths / "packet.json") != job["packet_sha256"]
            or digest(raw) != entry["terminal"]["response_sha256"]
        ):
            raise ValueError("unexpected whole-policy capture or binding")
        try:
            run.whole_decode(raw, packet)
        except ValueError as error:
            if str(error) != entry["error"]:
                raise ValueError("whole-policy rejection changed") from error
        else:
            raise ValueError("archived rejection no longer reproduces")
        result = {
            "original_status": entry["status"],
            "original_error": entry["error"],
            "raw_sha256": digest(raw),
            "packet_sha256": job["packet_sha256"],
            "prompt_sha256": job["prompt_sha256"],
            "path": str(paths),
            "normalized_indices": [],
            "diagnostic": packet.get("compiler_diagnostic"),
        }
        results[key] = result
        try:
            candidate, formatting = recover_json(raw)
            reply = parse_json(candidate)
            result.update(
                top_level=shape(reply),
                program_citations=shape(reply.get("program")),
                original_formatting_recovery=formatting,
            )
            revised, changed = contract.normalize_archived_citations(reply)
            result["normalized_indices"] = changed
            if not changed:
                result.update(status="invalid", error=entry["error"])
                continue
            derived = stable(revised)
            result["derived_sha256"] = digest(derived)
            result["normalized_citations"] = shape(revised["program"])
            result.update(run.whole_decode(derived, packet))
        except ValueError as error:
            result.update(status="invalid", error=str(error))
    return results


def freeze(archive, output):
    root = archive / "study"
    manifest = run.registered(root)
    policies = run.policy_lock(root)
    narrative_lock = read(root / "narrative-lock.json")
    expected_files = {f"batches/{stage}/sessions/sealed.json" for stage in run.NARRATIVE_STAGES}
    if narrative_lock.keys() != expected_files or any(
        file_hash(root / name) != checksum for name, checksum in narrative_lock.items()
    ):
        raise ValueError("R8.4 narrative lock changed")
    (sources,) = panel.read_panel(Path(manifest["panel"]))
    attempts = {phase: admission(root, phase) for phase in PHASES}
    missing = {key for key, arms in policies.items() if arms["special"]["vector"] is None}
    if any(rows.keys() != missing for rows in attempts.values()) or len(missing) != 3:
        raise ValueError("whole-policy phases differ from the three missing selections")
    singleton = {
        job["task"]: job["packet_sha256"]
        for job in read(root / "batches/singleton/sessions/registration.json")["jobs"]
    }
    domain = cedar_domain()
    recovered = {}
    for key in sorted(missing):
        first, diagnostic = (attempts[phase][key] for phase in PHASES)
        if diagnostic["diagnostic"] != first["original_error"]:
            raise ValueError("diagnostic packet does not bind to its first failure")
        selected = next(
            (phase for phase in PHASES if attempts[phase][key]["status"] == "accepted"), None
        )
        if selected is None:
            continue
        row = attempts[selected][key]
        absent = [
            role
            for roles in run.authors.ARMS.values()
            for role in roles
            if singleton.get(f"{key}/{role}")
            != digest(stable(run.authors.author_packet(sources[key]["source"], role)))
        ]
        recovered[key] = {
            "phase": selected,
            "vector": portfolio.vector(row["formula"], domain),
            "diagnostic_evidence_only": selected == "whole",
            "later_path": "incomplete_missing_author_packets" if absent else "unreplayed",
            "missing_singleton_roles": absent,
            "diagnostic_matches_replayed_failure": diagnostic["diagnostic"] == first.get("error"),
        }
    tracked = {
        "study/freeze.json",
        "study/policy-lock.json",
        "study/narrative-lock.json",
        "study/inventory.json",
        *VIEWS.values(),
        "transport-attestations.json",
        *(f"study/batches/{phase}/sessions/sealed.json" for phase in PHASES),
    }
    output.mkdir(mode=0o700)
    write(
        output / "freeze.json",
        {
            "protocol": "r85-offline-v1",
            "archive": str(archive.resolve()),
            "inputs": {name: file_hash(archive / name) for name in sorted(tracked)},
            "code": {
                str(p.resolve()): file_hash(p) for p in (Path(__file__), Path(contract.__file__))
            },
            "variants": {key: list(value) for key, value in VARIANTS.items()},
            "admissions": attempts,
            "recovered": recovered,
            "cost_rule": "reuse recorded setup, omit evidence-only diagnostics, send requests with no policy directly, and bill all actual mapping and direct attempts on each simulated route",
            "new_benchmark_calls": 0,
        },
    )


def route(formal, direct, fallback):
    if formal != "unanswered":
        return {"verdict": formal, "provenance": "formal"}
    if fallback and direct != "unanswered":
        return {"verdict": direct, "provenance": "direct"}
    return {"verdict": "unanswered", "provenance": "unanswered"}


def score_cases(old, policies, recovered):
    domain = cedar_domain()
    rows = {}
    for key, family in old["families"].items():
        original = policies[key]["special"]["vector"]
        changed = recovered.get(key, {}).get("vector", original)
        for case, record in family["narratives"].items():
            mapping = {"status": record["mapping_status"], "facts": record.get("mapping_facts")}
            formal = {
                "frozen": core.policy_answer(original, mapping, domain),
                "recovered": core.policy_answer(changed, mapping, domain),
            }
            if formal["frozen"] != record["answers"]["special"]:
                raise ValueError("archived specialist verdict did not reproduce")
            direct = record["answers"]["direct"]
            rows[f"{key}/{case}"] = {
                "family": key,
                "request": case,
                "expected": record["expected"],
                "direct": direct,
                "mapping_status": record["mapping_status"],
                "no_policy": {"frozen": original is None, "recovered": changed is None},
                "unanswered_cause": {
                    model: "missing_policy" if vector is None else "failed_mapping"
                    for model, vector in (("frozen", original), ("recovered", changed))
                    if formal[model] == "unanswered"
                },
                "variants": {
                    name: route(formal[policy], direct, fallback)
                    | {"direct_routed": fallback and formal[policy] == "unanswered"}
                    for name, (policy, fallback) in VARIANTS.items()
                },
            }
    if len(rows) != 192:
        raise ValueError("expected every held-out request")
    return rows


def summarize(rows, name, view):
    outcomes, pairs, provenance = Counter(), Counter(), Counter()
    differences = dict.fromkeys(sorted({row["family"] for row in rows.values()}), 0)
    for row in rows.values():
        chosen = row["variants"][name]
        old = portfolio.classification(row["direct"], row["expected"])
        new = portfolio.classification(chosen["verdict"], row["expected"])
        outcomes[new] += 1
        provenance[chosen["provenance"]] += 1
        outcomes["open"] += chosen["verdict"] == "open"
        pairs[f"{old}_to_{new}"] += 1
        differences[row["family"]] += (new == "correct") - (old == "correct")
    return {
        "outcomes": dict(outcomes),
        "provenance": dict(provenance),
        "paired_vs_direct": dict(pairs),
        "gains": sum(
            v for k, v in pairs.items() if k.endswith("_to_correct") and k != "correct_to_correct"
        ),
        "losses": sum(
            v for k, v in pairs.items() if k.startswith("correct_to_") and k != "correct_to_correct"
        ),
        "family_differences": differences,
        "interval": metrics.paired_interval(list(differences.values()), 6, f"r85/{view}/{name}"),
    }


def estimate(rows, name, receipts, setup, omitted):
    policy, _ = VARIANTS[name]
    billed = {
        "policy_setup": Counter(setup),
        "mapping": Counter(),
        "direct": Counter(),
    }
    if policy == "recovered":
        billed["policy_setup"].subtract(metrics.cost(omitted))
    for key, row in rows.items():
        for kind, use in (
            ("mapping", not row["no_policy"][policy]),
            ("direct", row["variants"][name]["direct_routed"]),
        ):
            if use:
                billed[kind].update(
                    metrics.cost(
                        receipts[stage][key]
                        for stage in (kind, f"{kind}-retry")
                        if key in receipts[stage]
                    )
                )
    return {
        "by_role": {k: dict(v) for k, v in billed.items()},
        "total": dict(sum(billed.values(), Counter())),
    }


def best_reserved(vectors, truth, reserved):
    return max((metrics.fixed(v, truth, reserved)["correct"] for v in vectors), default=0)


def inventory_report(inventory, policies, references, sources, repaired):
    report = {}
    for key, reference in references.items():
        truth, reserved = reference["vector"], reference["reserved"]
        current = policies[key]["special"]
        item = inventory[key]["arms"]
        specialist, ordinary = (item[arm]["vectors"] for arm in ("special", "ordinary"))
        union = core.pool(specialist + ordinary, None)
        permitted = sources[key]["permitted"]
        exact_missed = truth in specialist and current["vector"] != truth
        report[key] = {
            "specialist_behaviors": len(specialist),
            "ordinary_behaviors": len(ordinary),
            "union_behaviors": len(union),
            "specialist_exact_available": truth in specialist,
            "ordinary_adds_exact": truth not in specialist and truth in ordinary,
            "specialist_selected_exact": current["vector"] == truth,
            "specialist_executable": current["vector"] is not None,
            "specialist_reserved": metrics.fixed(current["vector"], truth, reserved)["correct"],
            "specialist_oracle_reserved": best_reserved(specialist, truth, reserved),
            "ordinary_oracle_reserved": best_reserved(ordinary, truth, reserved),
            "union_oracle_reserved": best_reserved(union, truth, reserved),
            "union_with_recovery_oracle_reserved": best_reserved(
                core.pool(union, repaired.get(key, {}).get("vector")), truth, reserved
            ),
            "exact_missed": exact_missed,
            "separating_permitted": [i for i in permitted if current["vector"][i] != truth[i]]
            if exact_missed
            else [],
            "observations": [
                part | {"reference_answer": truth[part["row"]] == "1"}
                for part in current["observations"]
            ]
            if exact_missed
            else [],
        }
    return report


def score(output):
    freeze_record = read(output / "freeze.json")
    archive = Path(freeze_record["archive"])
    root = archive / "study"
    if (
        freeze_record["variants"] != {key: list(value) for key, value in VARIANTS.items()}
        or any(
            file_hash(archive / name) != hashed for name, hashed in freeze_record["inputs"].items()
        )
        or any(file_hash(Path(name)) != hashed for name, hashed in freeze_record["code"].items())
    ):
        raise ValueError("R8.5 freeze changed")
    original = run.registered(root)
    policies = run.policy_lock(root)
    sources, _, references, _ = panel.read_panel(
        Path(original["panel"]), narratives=True, labels=True
    )
    recovered = freeze_record["recovered"]
    missing = {key for key, arms in policies.items() if arms["special"]["vector"] is None}
    receipts = {
        stage: metrics.receipt_rows(root, stage)
        for stage in (*run.NARRATIVE_STAGES, "whole-diagnostic")
    }
    omitted = [
        receipts["whole-diagnostic"][key]
        for key, row in recovered.items()
        if row["diagnostic_evidence_only"]
    ]
    views = {}
    for view, filename in VIEWS.items():
        baseline = read(archive / filename)
        rows = score_cases(baseline, policies, recovered)
        setup = baseline["cost"]["standalone"]["special"]["policy_setup"]
        views[view] = {
            "rows": rows,
            "summary": {
                name: summarize(rows, name, view)
                | {"deployment_estimate": estimate(rows, name, receipts, setup, omitted)}
                for name in VARIANTS
            },
            "historical_research": baseline["cost"]["actual_research"],
        }
    audited = views["audited"]["rows"]
    missed = Counter(
        row["unanswered_cause"].get("frozen")
        for row in audited.values()
        if row["variants"]["A"]["verdict"] == "unanswered"
    )
    if (
        missed != {"missing_policy": 18, "failed_mapping": 1}
        or sum(row["mapping_status"] == "accepted" for row in audited.values()) != 191
    ):
        raise ValueError("audited coverage does not match R8.4")
    for view, expected in (("registered", (134, 14, 44)), ("audited", (179, 13, 0))):
        row = views[view]["summary"]["B"]["outcomes"]
        if tuple(row.get(key, 0) for key in ("correct", "wrong", "unanswered")) != expected:
            raise ValueError("retrospective routing did not reproduce")
    domain = cedar_domain()
    recovered_families = {}
    for key in sorted(missing):
        ref, vector = references[key], recovered.get(key, {}).get("vector")
        recovered_families[key] = {
            "executable": vector is not None,
            "exact": vector == ref["vector"],
            "reserved": metrics.fixed(vector, ref["vector"], ref["reserved"]),
            "all_profiles": metrics.fixed(vector, ref["vector"], range(64)),
            "witness": metrics.profile_witness(vector, ref, domain),
            "narratives": {
                view: [row for row in record["rows"].values() if row["family"] == key]
                for view, record in views.items()
            },
        }
    inventory = inventory_report(
        read(root / "inventory.json"), policies, references, sources, recovered
    )
    write(
        output / "results.json",
        {
            "freeze_sha256": file_hash(output / "freeze.json"),
            "views": views,
            "original_audited_unanswered": dict(missed),
            "failed_mapping": next(
                row for row in audited.values() if row["mapping_status"] != "accepted"
            ),
            "affected_families": recovered_families,
            "inventory": inventory,
            "new_benchmark_calls": 0,
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("freeze")
    prepare.add_argument("archive", type=Path)
    prepare.add_argument("output", type=Path)
    scoring = commands.add_parser("score")
    scoring.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.archive, args.output)
    else:
        score(args.output)


if __name__ == "__main__":
    main()
