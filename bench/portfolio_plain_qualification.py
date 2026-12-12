"""Freeze the exposed fixed-106 comparison before any reader is dispatched."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from bench.portfolio_corpus_outcomes import INSTRUCTION, _schema_for, prepare as prepare_outcomes
from bench.portfolio_corpus_checks import public_surface
from bench.portfolio_corpus_planning import pack
from bench.portfolio_direct_contract import ROLE, request, unpack
from bench.portfolio_native_wave import MODEL
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

COUNT = 106
MAX_CASES = 3
MAX_BYTES = 56_000
PARALLEL = 2
READER_RESERVATION = 90_000
ADMISSION_FLAGS = {
    "rebind_citations": "admit unique whitespace-only citation matches",
    "rebind_primary_id": "repair an unknown primary ID when an exclusive exact span anchors it",
    "allow_inline_reply_footer": "remove an exact final CASE footer before admission",
}


def admission_options(registration: dict) -> dict[str, bool]:
    """Keep legacy registrations strict and reject an invalid policy before dispatch."""
    selected = registration.get("generation_admission_options", {})
    if (not isinstance(selected, dict) or selected.keys() - ADMISSION_FLAGS.keys()
            or any(type(enabled) is not bool for enabled in selected.values())):
        raise ValueError("invalid frozen generation admission options")
    return dict.fromkeys(ADMISSION_FLAGS, False) | selected


def add_admission_flags(parser: argparse.ArgumentParser) -> None:
    for flag, description in ADMISSION_FLAGS.items():
        parser.add_argument("--" + flag.replace("_", "-"), action="store_true", help=description)


def _cohort(source: Path) -> tuple[dict, dict]:
    runtime = read(source / "runtime.json")
    labels = read(source / "evaluator/labels.json")
    registered = read(source / "registration.json")
    if (
        len(runtime) != COUNT
        or labels.keys() != runtime.keys()
        or any(row["published"] not in {"yes", "no"} for row in labels.values())
        or digest(canonical(runtime)) != registered["public_sha256"]
        or digest(canonical(labels)) != registered["evaluator_sha256"]
    ):
        raise ValueError("source archive differs from the frozen binary cohort")
    confusion = Counter()
    for cid, row in runtime.items():
        answer = row["baseline"]["aggregate_decision"]["answer"]
        label = labels[cid]["published"]
        confusion[answer, label] += 1
    if confusion != {
        ("yes", "yes"): 49, ("no", "no"): 32, ("yes", "no"): 5, ("no", "yes"): 4,
        ("abstain", "yes"): confusion["abstain", "yes"],
        ("abstain", "no"): confusion["abstain", "no"],
    }:
        raise ValueError("archived P0 confusion counts changed")
    return runtime, labels


def _inputs(row: dict) -> dict:
    inputs = row["inputs"]
    return {key: inputs[key] for key in ("question", "scenario", "policy")} | {
        "supplemental_evidence": inputs.get("supplemental_evidence") or [],
    }


def _packed(rows: list[dict]) -> dict:
    return pack(rows, MAX_CASES, MAX_BYTES, case_records=True)


def _check_enrollment(batches: list[dict], expected: dict) -> None:
    members = Counter(cid for batch in batches for cid in batch["case_ids"])
    if members != Counter(expected.keys()) or any(len(batch["case_ids"]) > MAX_CASES for batch in batches):
        raise ValueError("packed groups must cover each enrolled position exactly once")


def _job(out: Path, name: str, role: str, batch: dict) -> dict:
    wire = batch["wire"].encode()
    path = f"{name}.wire"
    seal_bytes(out / path, wire)
    return {"name": name, "role": role, "wire": path, "wire_sha256": digest(wire),
            "wire_bytes": len(wire), "reservation": READER_RESERVATION, "members": batch["members"]}


def _budget(evidence: Path, generation: int, assessment: int) -> dict:
    receipts = (
        ("policyproof-luna-plain-direct-2026-12-10/execution/usage-reconciliation.json", ("accounted_tokens",)),
        ("policyproof-native-wave-live-2026-12-10/summary.json", ("tokens_by_role", "total")),
        ("policyproof-native-assessment-wave-2026-12-10/summary.json", ("usage_by_role",)),
        ("policyproof-plain-direct-end-to-end-2026-12-10/closeout-summary.json", ("shared_usage_total",)),
        ("policyproof-plain-direct-transfer12-2026-12-10/closeout-final-v2.json", ("usage", "total")),
        ("policyproof-fixed106-large-packet-wave-2026-12-10/summary.json", ("closeout", "total")),
    )
    measured = {}
    for filename, keys in receipts:
        value = read(evidence / filename)
        for key in keys:
            value = value[key]
        if isinstance(value, dict):
            value = value["total"] if "total" in value else sum(value.values())
        if type(value) is not int or value < 0:
            raise ValueError(f"invalid measured token count in {filename}")
        measured[filename] = value
    waves = (generation + PARALLEL - 1) // PARALLEL + (assessment + PARALLEL - 1) // PARALLEL
    caps = {"preparation": 2_500_000, "coordination": 46_000_000,
            "generation": generation * READER_RESERVATION, "assessment": assessment * READER_RESERVATION,
            "closeout": 1_250_000}
    central = 4_707_999 * waves // 6 + 70_000 * (generation + assessment) + caps["preparation"] + caps["closeout"]
    protected = sum(caps.values())
    authorization = 100_000_000
    remaining_upper_bound = authorization - sum(measured.values())
    return {"absolute_caps": caps, "protected_total": protected, "central_total": central, "waves": waves,
            "stress_total": 4_277_327 * waves // 3 + caps["generation"] + caps["assessment"]
            + caps["preparation"] + caps["closeout"],
            "prior_usage_lower_bound": sum(measured.values()), "prior_measured_windows": measured,
            "outer_authorization": authorization, "remaining_upper_bound_before_unreconciled_activity": remaining_upper_bound,
            "minimum_protected_shortfall": max(0, protected - remaining_upper_bound),
            "dispatch_budget_verified": False}


def freeze(source: Path, evidence: Path, out: Path, *, admission: dict[str, bool] | None = None) -> dict:
    options = admission_options({"generation_admission_options": admission if admission is not None else {}})
    runtime, labels = _cohort(source)
    direct_rows = []
    sizing_rows = []
    for cid, row in sorted(runtime.items()):
        inputs = _inputs(row)
        packet = {"question": inputs["question"], "scenario": inputs["scenario"],
                  "evidence": inputs["supplemental_evidence"]}
        direct_rows.append({"role": ROLE, "case_id": cid, "request": request(packet, inputs["policy"])})
        surface = public_surface(row["baseline"])
        sizing_rows.append({"role": "outcome/1", "case_id": cid, "request": {
            "instruction": INSTRUCTION, "schema": _schema_for({"A", "B"}),
            "inputs": inputs | {"variants": {"A": surface, "B": surface}},
        }})
    generation, assessment = _packed(direct_rows), _packed(sizing_rows)
    if generation["oversized"] or assessment["oversized"]:
        raise ValueError("frozen qualification has an oversized single request")
    _check_enrollment(generation["batches"], runtime)
    _check_enrollment(assessment["batches"], runtime)
    direct_by_case = {item["case_id"]: item["request"]["inputs"] for item in direct_rows}
    jobs = []
    for index, batch in enumerate(generation["batches"], 1):
        decoded = unpack(batch["wire"].encode())
        if decoded is None or decoded.keys() != batch["members"].keys() or any(
            decoded[rid] != direct_by_case[cid] for rid, members in batch["members"].items() for cid in members
        ):
            raise ValueError("generation wire does not preserve the exact public request")
        jobs.append(_job(out / "generation", f"g{index:02}", "generation", batch))
    groups = [{"case_ids": batch["case_ids"], "sizing_proxy_bytes": len(batch["wire"].encode())}
              for batch in assessment["batches"]]
    budget = _budget(evidence, len(jobs), 2 * len(groups))
    registration = {
        "protocol": "policyproof-fixed106-plain-qualification-v1", "model": MODEL, "parallel": PARALLEL,
        "enrollment": COUNT, "cohort_sha256": digest(canonical(runtime)), "labels_sha256": digest(canonical(labels)),
        "p0": {"correct": 81, "tp": 49, "tn": 32, "fp": 5, "fn": 4, "abstain": 16},
        "exposure": "exposed retrospective benchmark; fresh replies on every position",
        "max_wire_bytes": MAX_BYTES, "max_cases_per_job": MAX_CASES, "retries": 0,
        "generation_jobs": jobs, "assessment_groups": groups, "assessment_readers": [1, 2],
        "assessment_size_proxy": "both anonymous variants use the archived P0 surface for sizing only",
        "oversize_after_capture": "mark both assessor jobs for the affected group missing; no truncation",
        "unadmitted_generation": "keep position and assess P0 alone",
        "budget": budget,
    }
    if any(options.values()):
        registration["generation_admission_options"] = options
    seal(out / "qualification.json", registration)
    return registration


def assessment_queue(source: Path, out: Path, qualification_sha256: str, collected: dict) -> dict:
    """Materialize frozen groups from the native collector's admitted surfaces."""
    raw = (out / "qualification.json").read_bytes()
    if digest(raw) != qualification_sha256:
        raise ValueError("qualification changed after registration")
    registered = read(out / "qualification.json")
    runtime, labels = _cohort(source)
    if (digest(canonical(runtime)) != registered["cohort_sha256"]
            or digest(canonical(labels)) != registered["labels_sha256"]
            or collected.keys() != runtime.keys()):
        raise ValueError("collected cases and retained archive must match the registered cohort")
    baseline = [{"case_id": cid, "inputs": row["inputs"], "response": row["baseline"]}
                for cid, row in runtime.items()]
    final = []
    for cid, row in collected.items():
        surface = row["surface"]
        response = None
        if row["status"] == "valid" and surface is not None:
            response = {"aggregate_decision": {"answer": surface["answer"]},
                        "selected_response": surface, "qualified_or_criteria": []}
        final.append({"case_id": cid, "response": response})
    frontier, key = prepare_outcomes(baseline, final, labels, fixed_count=COUNT, audit_count=0)
    requests = {(row["role"], row["case_id"]): row for row in frontier}
    jobs, oversized = [], []
    for index, group in enumerate(registered["assessment_groups"], 1):
        for judge in registered["assessment_readers"]:
            role = f"outcome/{judge}"
            batch = _packed([requests[role, cid] for cid in group["case_ids"]])
            name = f"a{judge}_{index:02}"
            if batch["oversized"] or len(batch["batches"]) != 1:
                oversized.append({"name": name, "judge": judge, "case_ids": group["case_ids"]})
                continue
            jobs.append(_job(out / "assessment", name, "assessment", batch["batches"][0]) | {"judge": judge})
    queue = {"qualification_sha256": qualification_sha256, "collected_sha256": digest(canonical(collected)),
             "jobs": jobs, "oversized_groups": oversized}
    seal(out / "evaluator/assessment-key.json", key)
    seal(out / "assessment/queue.json", queue)
    return queue


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    add_admission_flags(parser)
    args = parser.parse_args()
    registration = freeze(args.source, args.evidence, args.out, admission={flag: getattr(args, flag) for flag in ADMISSION_FLAGS})
    print(canonical({"enrollment": registration["enrollment"], "budget": registration["budget"],
                     "qualification_sha256": digest(canonical(registration))}).decode())


if __name__ == "__main__":
    main()
