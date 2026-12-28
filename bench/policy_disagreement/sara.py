"""Replay SARA's recorded admission failures and stage matched development inputs."""

from __future__ import annotations

import argparse
from base64 import b64decode
from collections import Counter
from hashlib import sha256
from pathlib import Path

from app.dsl.ast import BOOL, INT, SymbolDecl
from z3 import Z3Exception

from bench.policy_authoring_feedback.design import SARA_VOCABULARY
from bench.statutory_reasoning.sara_holdout import Attempt, admitted_module, read_json, write

from .authoring import Contract, input_evidence, recover_json

REPO = Path(__file__).resolve().parents[2]
SARA = REPO / "evidence/statutory-sara-s2"
EXPERIMENT = SARA / "experiment"
FROZEN = SARA / "frozen"
SCORE = EXPERIMENT / "replay/python-3.12/score"
DEVELOPMENT_VOCABULARY = {
    "63": (
        "Bind applicability under subsection (c)(6)(B) to the relevant taxpayer or entity.",
        "Separate entity classification, including business trusts, from the applicable date range.",
        "Represent year and person roles explicitly when a provision distinguishes them.",
    ),
}


def digest(raw):
    return sha256(raw).hexdigest()


def read(path):
    return read_json(path.read_bytes())


def jsonl(path):
    return [read_json(line) for line in path.read_bytes().splitlines() if line]


def section68_trigger(source: str) -> Contract:
    inputs = tuple(
        SymbolDecl(
            symbol_id=name,
            name=name,
            description=description,
            sort=INT if name in {"tax_year", "agi_usd"} else BOOL,
        )
        for name, description in SARA_VOCABULARY.items()
    )
    return Contract(
        "sara68_trigger_development",
        {"section68": source},
        inputs,
        "trigger",
        "Whether the unadjusted section 68(A) limitation triggers in the calendar tax year. "
        "The deduction amount is outside this decision.",
    )


def receipts():
    registration = read(EXPERIMENT / "study-registration.json")
    manifest_raw = (FROZEN / "manifest.json").read_bytes()
    if digest(manifest_raw) != registration["manifest_sha256"]:
        raise ValueError("frozen SARA manifest differs from registration")
    manifest = read_json(manifest_raw)
    if manifest["settings"] != registration["settings"]:
        raise ValueError("registered SARA settings differ")
    result = {}
    for slot, expected in manifest["policy_packet_sha256"].items():
        raw = (FROZEN / "policy-packets" / f"{slot}.json").read_bytes()
        if digest(raw) != expected:
            raise ValueError(f"frozen policy packet differs for {slot}")
        result[slot] = raw
    return registration, result


def stage(root: Path):
    """Preserve the same sections and native budgets in a separate dev experiment."""
    registration, packets = receipts()
    root.mkdir(mode=0o700)
    (root / "original").mkdir()
    (root / "revised").mkdir()
    issued = {}
    for slot, raw in sorted(packets.items()):
        old = read_json(raw)
        path = root / "original" / f"{slot}.json"
        with path.open("xb") as stream:
            stream.write(raw)
        revised = Contract(slot, old["statutes"]).packet()
        revised.update(
            {
                "role": "policy",
                "primary_section": old["primary_section"],
                "source_context": old["source_context"],
                "settings": old["settings"],
                "source_document_ids": old["source_document_ids"],
            }
        )
        if concepts := DEVELOPMENT_VOCABULARY.get(str(old["primary_section"])):
            revised["development_vocabulary"] = concepts
        issued[slot] = {
            "original": digest(raw),
            "revised": write(root / "revised" / path.name, revised),
        }
    write(
        root / "manifest.json",
        {
            "protocol": "sara-authoring-interface-dev-v1",
            "settings": registration["settings"],
            "packets": issued,
            "parent": registration["manifest_sha256"],
            "case_access": "operator only; each candidate must lock before mapping",
            "revised_feedback": "one optional separate correction, charged separately",
            "primary_endpoint": "first-attempt admissions at matched ceilings",
        },
    )


def audit():
    registration, packets = receipts()
    lock = read(EXPERIMENT / "policy-lock.json")
    summary = read(SCORE / "summary.json")
    decisions = jsonl(SCORE / "decisions.jsonl")
    costs = Counter(str(row["section"]) for row in decisions)
    policies = {}
    for row in jsonl(SCORE / "policies.jsonl"):
        slot = row["policy_id"]
        attempt = Attempt.model_validate(row["attempt"])
        try:
            raw = b64decode(row["raw_b64"], validate=True) if "raw_b64" in row else None
            if raw is not None and digest(raw) != row["raw_sha256"]:
                raise ValueError("saved response bytes differ from score binding")
        except (KeyError, ValueError) as error:
            raise ValueError(f"invalid receipt for {slot}") from error
        if raw is not None and lock["slots"][slot].get("raw_sha256") != digest(raw):
            raise ValueError(f"saved response bytes differ from policy lock for {slot}")
        item = {
            "recorded": row["status"],
            "replay": row["status"],
            "cases": costs[slot.removeprefix("sara_s2_section")],
            "tokens": {
                name: getattr(attempt, name)
                for name in ("input_tokens", "output_tokens", "cached_input_tokens")
            },
            "raw_sha256": row.get("raw_sha256"),
        }
        if raw is not None and attempt.status == "completed":
            try:
                repaired, operation = recover_json(raw)
                if operation:
                    item["syntax_repair"] = {
                        "operation": operation,
                        "original": input_evidence(raw),
                        "repaired": input_evidence(repaired),
                    }
                packet = packets[slot]
                status, module = admitted_module(
                    read_json(packet), repaired, digest(packet), attempt
                )
                item["replay"] = status
                if operation is not None and module is not None:
                    item["recovered_module"] = module.model_dump(mode="json")
                if status == "abstain":
                    item["reason"] = read_json(repaired)["reason"]
            except (ValueError, TypeError, RecursionError, ArithmeticError, Z3Exception) as error:
                item.update(replay="invalid", reason=str(error))
        policies[slot] = item

    if sum(row["cases"] for row in policies.values()) != len(decisions):
        raise ValueError("policy accounting differs from the frozen cohort")
    old = sum(row["cases"] for row in policies.values() if row["recorded"] == "accepted")
    new = sum(row["cases"] for row in policies.values() if row["replay"] == "accepted")
    extract = read(EXPERIMENT / "replay/python-3.12/extract.json")["cases"]
    facts = read(EXPERIMENT / "replay/python-3.12/reference_facts.json")["cases"]
    newly_eligible = []
    for decision in decisions:
        key = decision["case_id"]
        policy = policies[extract[key]["policy_id"]]
        if policy["replay"] == "accepted" and policy["recorded"] != "accepted":
            newly_eligible.append(key)
    source_gaps = {
        "case-032": ("vocabulary", "Applicability of the separately named statutory provision."),
        "case-042": ("vocabulary", "Business-trust status with entity and year binding."),
        "case-022": (
            "scenario_information",
            "The independent fact receipt leaves AGI unspecified.",
        ),
    }
    gaps = [
        {
            "case": key,
            "category": category,
            "development_note": note,
            "extract_reason": extract[key].get("reason"),
            "independent_fact_reason": facts[key].get("reason"),
            "extract_status": extract[key]["status"],
            "independent_fact_status": facts[key]["status"],
        }
        for key, (category, note) in source_gaps.items()
    ]
    return {
        "parent_manifest": registration["manifest_sha256"],
        "policies": policies,
        "recorded_admitted_policies": sum(
            row["recorded"] == "accepted" for row in policies.values()
        ),
        "offline_admitted_policies": sum(row["replay"] == "accepted" for row in policies.values()),
        "recorded_policy_eligible_cases": old,
        "offline_policy_eligible_cases": new,
        "newly_eligible_unmapped": newly_eligible,
        "frozen_scores": summary["results"],
        "development_gap_regressions": gaps,
        "model_calls": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("stage", "audit"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "stage":
        stage(args.output)
    else:
        write(args.output, audit())


if __name__ == "__main__":
    main()
