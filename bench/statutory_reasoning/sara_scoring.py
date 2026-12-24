"""Seal blinded SARA case responses and replay the frozen comparison rules."""

from __future__ import annotations

import argparse
import base64
import csv
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from app.dsl.ast import Claim, FrozenModel, PolicyModule
from app.verifier.batch import verify_many
from app.verifier.models import Finding, VerificationResult
from app.verifier.verification import verify_claim
from pydantic import Field
from z3 import Z3Exception

from .sara_holdout import (
    PROTOCOL,
    Attempt,
    ClaimResponse,
    DirectResponse,
    checked,
    digest,
    frozen_manifest,
    json_bytes,
    read_json,
    write,
)

ROLES = ("direct", "extract", "reference_facts")
STRATA = ("exception", "numeric_threshold", "cross_reference")
REFERENCE_PROTOCOL = "sara-3.1-prolog-holdout-reference-v1"
FINDING_STATUS = {
    Finding.IMPOSSIBLE_PREMISES: "inconsistent",
    Finding.NO_TRANSLATION: "unmapped",
    Finding.TRANSLATION_AMBIGUOUS: "unmapped",
    Finding.POLICY_MODEL_INVALID: "invalid",
    Finding.INTERNAL_VALIDATION_ERROR: "invalid",
}


class Bill(FrozenModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount_micros: int = Field(strict=True, ge=0)
    receipt_id: str = Field(min_length=1)


class ReviewTime(FrozenModel):
    role: Literal["direct", "policy", "extract", "reference_facts", "reference_program"]
    slot: str
    elapsed_ms: int = Field(strict=True, ge=0)


def scorer_sha256() -> str:
    return digest(Path(__file__).read_bytes())


def require_scorer(expected: str) -> None:
    if expected != scorer_sha256():
        raise ValueError("Scorer differs from the registered implementation")


def load_inputs(
    root: Path,
    manifest_sha: str,
    lock: Path,
    lock_sha: str,
    issued: Path,
    issue_sha: str,
) -> tuple[dict, dict, dict, dict]:
    manifest = frozen_manifest(root, manifest_sha)
    policies = checked(lock, lock_sha)
    release = checked(issued / "issuance.json", issue_sha)
    cases = checked(root / "operator/cases.json", manifest["operator_sha256"]["cases"])
    expected = manifest["policy_packet_sha256"]
    if (
        policies["protocol"] != PROTOCOL
        or release["protocol"] != PROTOCOL
        or policies["manifest_sha256"] != manifest_sha
        or release["manifest_sha256"] != manifest_sha
        or release["policy_lock_sha256"] != lock_sha
        or policies["slots"].keys() != expected.keys()
        or set(release["packet_sha256"]) != set(ROLES)
        or release["planned_cases"] != len(cases)
        or len(cases) != manifest["summary"]["selected"]
    ):
        raise ValueError("Policy lock, issuance and cohort must belong to the same run")

    unlocked = set()
    blocked = {}
    for slot, case in cases.items():
        entry = policies["slots"][case["policy_id"]]
        if entry["status"] == "accepted":
            unlocked.add(slot)
        else:
            blocked[slot] = entry["status"]
    if (
        release["packet_sha256"]["direct"].keys() != cases.keys()
        or release["packet_sha256"]["extract"].keys() != unlocked
        or release["packet_sha256"]["reference_facts"].keys() != unlocked
        or release["blocked_formal_cases"] != blocked
    ):
        raise ValueError("Issuance does not account for the frozen case and policy inventory")
    return manifest, policies, release, cases


def author_ids(rows) -> set[str]:
    authors = [
        row["attempt"]["author"] for row in rows if row.get("attempt", {}).get("author") is not None
    ]
    if len(authors) != len(set(authors)):
        raise ValueError("Each slot requires a distinct isolated author")
    return set(authors)


def admit(raw: bytes, packet: dict, packet_sha: str, attempt: Attempt) -> dict:
    settings = packet["settings"]
    if (
        not attempt.author
        or attempt.observed_model != settings["model"]
        or attempt.observed_reasoning != settings["reasoning"]
        or attempt.elapsed_ms is None
        or attempt.elapsed_ms > 1_000 * settings["case_timeout_seconds"]
        or attempt.output_tokens is None
        or attempt.output_tokens > settings["case_output_budget_tokens"]
    ):
        raise ValueError("Unattested case settings or exceeded author limits")
    payload = read_json(raw)
    schema = DirectResponse if packet["role"] == "direct" else ClaimResponse
    response = schema.model_validate(payload)
    if response.author != attempt.author or response.packet_sha256 != packet_sha:
        raise ValueError("Response does not match the issued case packet and author")
    if isinstance(response, DirectResponse):
        if response.answer == "abstain":
            return {"status": "abstain", "reason": response.reason}
        return {"status": "answered", "prediction": response.answer}
    if response.claim is None:
        return {"status": "abstain", "reason": response.reason}
    claim = response.claim
    if claim.claim_id != packet["case_id"] or claim.source_text != packet["question"]:
        raise ValueError("Typed claim must retain the assigned ID and exact question")
    return {
        "status": "unmapped" if claim.unsupported_fragments else "translated",
        "claim": claim.model_dump(mode="json"),
        "reason": response.reason,
    }


def collect(
    role: str,
    issued: Path,
    release: dict,
    cases: dict,
    inbox: Path,
    attempts_path: Path,
) -> tuple[dict, str]:
    hashes = release["packet_sha256"][role]
    raw_attempts = attempts_path.read_bytes()
    records = read_json(raw_attempts)
    if not inbox.is_dir() or set(records) != hashes.keys():
        raise ValueError("Provide an inbox and a terminal record for each issued case")
    attempts = {slot: Attempt.model_validate(value) for slot, value in records.items()}
    rows = {}
    for slot, case in cases.items():
        if slot not in hashes:
            rows[slot] = {
                "status": "blocked_policy",
                "policy_id": case["policy_id"],
                "policy_status": release["blocked_formal_cases"][slot],
            }
            continue
        packet_sha = hashes[slot]
        packet = checked(issued / role / f"{slot}.json", packet_sha)
        if packet["role"] != role or any(packet[key] != value for key, value in case.items()):
            raise ValueError("Issued case packet identity differs from the frozen case")
        attempt = attempts[slot]
        row = {
            "status": attempt.status,
            "policy_id": case["policy_id"],
            "packet_sha256": packet_sha,
            "attempt": attempt.model_dump(mode="json"),
        }
        path = inbox / f"{slot}.json"
        if path.is_file():
            raw = path.read_bytes()
            row.update({"raw_sha256": digest(raw), "raw_b64": base64.b64encode(raw).decode()})
            if attempt.status == "completed":
                try:
                    row.update(admit(raw, packet, packet_sha, attempt))
                except (TypeError, ValueError) as error:
                    row.update({"status": "invalid", "reason": str(error)})
        elif attempt.status == "completed":
            row["status"] = "missing"
        rows[slot] = row
    return rows, digest(raw_attempts)


def verify_rows(rows: dict, policies: dict, manifest: dict) -> None:
    groups = defaultdict(list)
    for row in rows.values():
        if row["status"] == "translated":
            groups[row["policy_id"]].append(row)
    projection = manifest["protocol_rules"]["scoring"]["label_projection"]
    timeout = manifest["settings"]["solver_timeout_ms"]
    for policy_id, cases in groups.items():
        policy = policies["slots"][policy_id]
        if policy["status"] != "accepted":
            raise ValueError("A translated case refers to a failed policy slot")
        if digest(json_bytes(policy["module"])) != policy["module_sha256"]:
            raise ValueError("Locked policy module digest differs")
        module = PolicyModule.model_validate(policy["module"])
        claims = [Claim.model_validate(row["claim"]) for row in cases]
        results: list[VerificationResult | Exception] = []
        try:
            results.extend(verify_many(module, claims, timeout_ms=timeout))
        except (ArithmeticError, ValueError, Z3Exception):
            # An exceptional solver failure must not discard its sibling claims.
            for claim in claims:
                try:
                    results.append(verify_claim(module, claim, timeout_ms=timeout))
                except (ArithmeticError, ValueError, Z3Exception) as error:
                    results.append(error)
        for row, result in zip(cases, results, strict=True):
            if isinstance(result, Exception):
                row.update({"status": "verification_error", "verification_error": str(result)})
                continue
            row["verification"] = result.model_dump(mode="json")
            prediction = projection.get(result.finding.value)
            if prediction is not None and result.independently_validated:
                row.update({"status": "answered", "prediction": prediction})
            else:
                row["status"] = FINDING_STATUS.get(result.finding, "unknown")


def seal(
    root: Path,
    manifest_sha: str,
    lock: Path,
    lock_sha: str,
    issued: Path,
    issue_sha: str,
    role: str,
    inbox: Path,
    attempts: Path,
    output: Path,
    *,
    scorer_sha: str,
) -> dict:
    require_scorer(scorer_sha)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    manifest, policies, release, cases = load_inputs(
        root,
        manifest_sha,
        lock,
        lock_sha,
        issued,
        issue_sha,
    )
    rows, attempts_sha = collect(role, issued, release, cases, inbox, attempts)
    if author_ids(rows.values()) & author_ids(policies["slots"].values()):
        raise ValueError("Case authors must be independent from policy authors")
    if role != "direct":
        verify_rows(rows, policies, manifest)
    receipt = {
        "protocol": PROTOCOL,
        "scorer_sha256": scorer_sha,
        "manifest_sha256": manifest_sha,
        "policy_lock_sha256": lock_sha,
        "issuance_sha256": issue_sha,
        "role": role,
        "attempts_sha256": attempts_sha,
        "cases": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    return {
        "sha256": write(output, receipt),
        "statuses": dict(Counter(row["status"] for row in rows.values())),
    }


def bind_receipts(
    paths: dict[str, tuple[Path, str]],
    policies: dict,
    release: dict,
    manifest_sha: str,
    lock_sha: str,
    issue_sha: str,
    scorer_sha: str,
) -> tuple[dict, set[str]]:
    receipts = {}
    authors = author_ids(policies["slots"].values())
    case_ids = release["packet_sha256"]["direct"].keys()
    for role in ROLES:
        receipt = checked(*paths[role])
        bindings = (
            receipt["protocol"],
            receipt["role"],
            receipt["scorer_sha256"],
            receipt["manifest_sha256"],
            receipt["policy_lock_sha256"],
            receipt["issuance_sha256"],
        )
        if bindings != (PROTOCOL, role, scorer_sha, manifest_sha, lock_sha, issue_sha):
            raise ValueError("Case receipt comes from a different run or scorer")
        if receipt["cases"].keys() != case_ids:
            raise ValueError("Sealed response stream must account for all selected cases")
        for slot, row in receipt["cases"].items():
            packet_sha = release["packet_sha256"][role].get(slot)
            if packet_sha is None:
                if row["status"] != "blocked_policy" or row.get("attempt") is not None:
                    raise ValueError("Sealed response claims an attempt in a blocked slot")
            elif row.get("packet_sha256") != packet_sha or row.get("attempt") is None:
                raise ValueError("Sealed response does not match its issued packet")
        role_authors = author_ids(receipt["cases"].values())
        if authors & role_authors:
            raise ValueError("Author sessions must be distinct across all streams")
        authors.update(role_authors)
        receipts[role] = receipt
    return receipts, authors


def decisions(custody: dict, reference: dict, receipts: dict) -> list[dict]:
    rows = []
    for slot, data in custody.items():
        original = reference[data["official_id"]]
        label = "entailment" if data["label"] == "entailment" else "non_entailment"
        agrees = (
            original["label"] == data["label"]
            and original["reference_entails"] is (label == "entailment")
            and original["result"]["status"] == "passed"
            and not original["discrepancy"]
        )
        arms = {}
        for role in ROLES:
            answer = receipts[role]["cases"][slot]
            prediction = answer.get("prediction")
            outcome = answer["status"]
            if prediction is not None:
                outcome = (
                    ("correct" if prediction == label else "wrong")
                    if agrees
                    else "reference_unresolved"
                )
            arms[role] = {
                "status": answer["status"],
                "outcome": outcome,
                "prediction": prediction,
                "finding": answer.get("verification", {}).get("finding"),
            }
        rows.append(
            {
                "case_id": slot,
                "section": data["section"],
                "strata": data["strata"],
                "label": label,
                "reference_agrees": agrees,
                "reference_status": original["result"]["status"],
                "arms": arms,
            }
        )
    return rows


def aggregate(rows: list[dict]) -> dict:
    stats = {}
    for role in ROLES:
        votes = [row["arms"][role] for row in rows]
        outcomes = Counter(row["outcome"] for row in votes)
        stats[role] = {
            "correct": outcomes.pop("correct", 0),
            "wrong": outcomes.pop("wrong", 0),
            "covered": sum(row["status"] == "answered" for row in votes),
            "other": dict(outcomes),
            "findings": dict(
                Counter(row["finding"] for row in votes if row["finding"] is not None)
            ),
        }
    pairs = Counter(
        (
            row["arms"]["direct"]["outcome"] == "correct",
            row["arms"]["extract"]["outcome"] == "correct",
        )
        for row in rows
    )
    return {
        "cases": len(rows),
        "arms": stats,
        "paired": {
            "direct_only": pairs[True, False],
            "formal_only": pairs[False, True],
            "both_correct": pairs[True, True],
            "neither_correct": pairs[False, False],
        },
    }


def usage(attempts: list[dict], ledger: dict[str, Bill]) -> dict:
    metered = [ledger[attempt["author"]] for attempt in attempts if attempt["author"] in ledger]
    currencies = {entry.currency for entry in metered}
    billed = None
    if len(metered) == len(attempts) and len(currencies) == 1:
        billed = {
            "currency": currencies.pop(),
            "amount_micros": sum(entry.amount_micros for entry in metered),
        }
    totals = {
        key: {
            "known_total": sum(row[key] for row in attempts if row[key] is not None),
            "records": sum(row[key] is not None for row in attempts),
        }
        for key in ("input_tokens", "cached_input_tokens", "output_tokens", "elapsed_ms")
    }
    return {"attempts": len(attempts), **totals, "billed": billed}


def cost(
    selected: list[str],
    cases: dict,
    policies: dict,
    receipts: dict,
    ledger: dict[str, Bill],
    review: list[ReviewTime],
) -> dict:
    policy_slots = {cases[slot]["policy_id"] for slot in selected}
    setup = [policies["slots"][slot]["attempt"] for slot in sorted(policy_slots)]
    attempts = {
        role: [
            receipts[role]["cases"][slot]["attempt"]
            for slot in selected
            if "attempt" in receipts[role]["cases"][slot]
        ]
        for role in ROLES
    }
    review_totals = Counter()
    for item in review:
        if item.slot in (policy_slots if item.role == "policy" else selected):
            review_totals[item.role] += item.elapsed_ms
    return {
        "direct": usage(attempts["direct"], ledger),
        "formal": usage(setup + attempts["extract"], ledger),
        "formal_setup": usage(setup, ledger),
        "formal_extraction": usage(attempts["extract"], ledger),
        "reference_facts": usage(attempts["reference_facts"], ledger),
        "manual_review_ms": dict(review_totals) if review else None,
    }


def favorable(tally: dict, costs: dict, saving: Fraction) -> bool:
    direct = tally["arms"]["direct"]
    formal = tally["arms"]["extract"]
    if formal["correct"] < direct["correct"] or formal["wrong"] > direct["wrong"]:
        return False
    if formal["correct"] > direct["correct"] or formal["wrong"] < direct["wrong"]:
        return True
    baseline, alternative = (costs[role]["billed"] for role in ("direct", "formal"))
    return bool(
        baseline
        and alternative
        and baseline["currency"] == alternative["currency"]
        and baseline["amount_micros"] > 0
        and alternative["amount_micros"] <= (1 - saving) * baseline["amount_micros"]
    )


def write_jsonl(path: Path, rows) -> None:
    with path.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")


def save_score(
    output: Path, summary: dict, rows: list[dict], policies: dict, receipts: dict
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".sara-score-") as temporary:
        stage = Path(temporary) / "score"
        stage.mkdir(mode=0o700)
        write(stage / "summary.json", summary)
        write_jsonl(stage / "decisions.jsonl", rows)
        write_jsonl(
            stage / "policies.jsonl",
            ({"policy_id": slot, **row} for slot, row in policies["slots"].items()),
        )
        write_jsonl(
            stage / "claims.jsonl",
            (
                {"role": role, "case_id": slot, "claim": row["claim"]}
                for role in ("extract", "reference_facts")
                for slot, row in receipts[role]["cases"].items()
                if "claim" in row
            ),
        )
        write_jsonl(
            stage / "witnesses.jsonl",
            (
                {"role": role, "case_id": slot, "verification": row["verification"]}
                for role in ("extract", "reference_facts")
                for slot, row in receipts[role]["cases"].items()
                if "verification" in row
            ),
        )
        with (stage / "summary.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("case_id", "section", "reference_agrees", *ROLES))
            for row in rows:
                writer.writerow(
                    (
                        row["case_id"],
                        row["section"],
                        row["reference_agrees"],
                        *(row["arms"][role]["outcome"] for role in ROLES),
                    )
                )
        stage.rename(output)


def score(
    root: Path,
    manifest_sha: str,
    lock: Path,
    lock_sha: str,
    issued: Path,
    issue_sha: str,
    reference: Path,
    reference_sha: str,
    receipt_paths: dict[str, tuple[Path, str]],
    output: Path,
    *,
    scorer_sha: str,
    billing: Path | None = None,
    manual_review: Path | None = None,
) -> dict:
    require_scorer(scorer_sha)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    manifest, policies, release, cases = load_inputs(
        root,
        manifest_sha,
        lock,
        lock_sha,
        issued,
        issue_sha,
    )
    receipts, authors = bind_receipts(
        receipt_paths,
        policies,
        release,
        manifest_sha,
        lock_sha,
        issue_sha,
        scorer_sha,
    )
    operator = checked(root / "operator/custody.json", manifest["operator_sha256"]["custody"])
    source = checked(reference, reference_sha)
    custody = operator["cases"]
    if (
        operator["protocol"] != PROTOCOL
        or operator["archive_sha256"] != manifest["archive"]["sha256"]
        or source["protocol"] != REFERENCE_PROTOCOL
        or source["archive_sha256"] != manifest["archive"]["sha256"]
        or source["selection_sha256"] != manifest["operator_sha256"]["selection"]
        or custody.keys() != cases.keys()
        or source["cases"].keys() != {row["official_id"] for row in custody.values()}
        or any(cases[slot]["primary_section"] != item["section"] for slot, item in custody.items())
    ):
        raise ValueError("Case custody and Prolog reference must match the frozen holdout")

    billing_raw = billing.read_bytes() if billing is not None else None
    manual_raw = manual_review.read_bytes() if manual_review is not None else None
    ledger = (
        {key: Bill.model_validate(value) for key, value in read_json(billing_raw).items()}
        if billing_raw is not None
        else {}
    )
    if set(ledger) - authors:
        raise ValueError("Billing records must identify registered sessions")
    review = (
        [ReviewTime.model_validate(value) for value in read_json(manual_raw)]
        if manual_raw is not None
        else []
    )
    if any(
        item.slot not in (policies["slots"] if item.role == "policy" else cases) for item in review
    ):
        raise ValueError("Review entries must identify registered policy or case slots")

    rows = decisions(custody, source["cases"], receipts)
    totals = aggregate(rows)
    costs = cost(list(cases), cases, policies, receipts, ledger, review)
    rules = manifest["protocol_rules"]["stopping"]
    saving = Fraction(str(rules["strict_correctness_gain_or_cost_saving_fraction"]))
    by_section = defaultdict(list)
    for row in rows:
        by_section[row["section"]].append(row)
    sections = {}
    for section, section_rows in by_section.items():
        slots = [row["case_id"] for row in section_rows]
        per_section = aggregate(section_rows)
        prefixes = {
            str(n): cost(slots[:n], cases, policies, receipts, ledger, review)
            if len(slots) >= n
            else None
            for n in (1, 5, 10)
        }
        prefixes["all"] = cost(slots, cases, policies, receipts, ledger, review)
        sections[section] = {
            "results": per_section,
            "cost_by_prefix": prefixes,
            "favorable": favorable(per_section, prefixes["all"], saving),
        }
    favorable_sections = sum(value["favorable"] for value in sections.values())
    discrepancies = sum(not row["reference_agrees"] for row in rows)
    can_expand = (
        manifest["summary"]["study_scope"] == "comparison"
        and favorable(totals, costs, saving)
        and favorable_sections >= rules["minimum_sections_with_favorable_direction"]
    )
    decision = (
        "pause_reference_discrepancy" if discrepancies else "expand" if can_expand else "stop"
    )
    summary = {
        "protocol": PROTOCOL,
        "scorer_sha256": scorer_sha,
        "manifest_sha256": manifest_sha,
        "policy_lock_sha256": lock_sha,
        "issuance_sha256": issue_sha,
        "reference_sha256": reference_sha,
        "receipt_sha256": {role: receipt_paths[role][1] for role in ROLES},
        "billing_sha256": digest(billing_raw) if billing_raw is not None else None,
        "manual_review_sha256": digest(manual_raw) if manual_raw is not None else None,
        "decision": decision,
        "reference_discrepancies": discrepancies,
        "favorable_sections": favorable_sections,
        "results": totals,
        "cost": costs,
        "by_section": sections,
        "by_stratum": {
            key: aggregate([row for row in rows if row["strata"][key]]) for key in STRATA
        },
    }
    save_score(output, summary, rows, policies, receipts)
    return {
        "decision": decision,
        "reference_discrepancies": discrepancies,
        "favorable_sections": favorable_sections,
        **totals,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sealer = commands.add_parser("seal")
    scorer = commands.add_parser("score")
    for command in (sealer, scorer):
        command.add_argument("cohort", type=Path)
        command.add_argument("manifest_sha")
        command.add_argument("policy_lock", type=Path)
        command.add_argument("policy_lock_sha")
        command.add_argument("issued", type=Path)
        command.add_argument("issuance_sha")
        command.add_argument("--scorer-sha", required=True)
    sealer.add_argument("role", choices=ROLES)
    sealer.add_argument("inbox", type=Path)
    sealer.add_argument("attempts", type=Path)
    sealer.add_argument("output", type=Path)
    scorer.add_argument("reference", type=Path)
    scorer.add_argument("reference_sha")
    for role in ROLES:
        scorer.add_argument(role, type=Path)
        scorer.add_argument(f"{role}_sha")
    scorer.add_argument("output", type=Path)
    scorer.add_argument("--billing", type=Path)
    scorer.add_argument("--manual-review", type=Path)
    args = parser.parse_args()
    run = (
        args.cohort,
        args.manifest_sha,
        args.policy_lock,
        args.policy_lock_sha,
        args.issued,
        args.issuance_sha,
    )
    if args.command == "seal":
        result = seal(
            *run,
            args.role,
            args.inbox,
            args.attempts,
            args.output,
            scorer_sha=args.scorer_sha,
        )
    else:
        receipts = {role: (getattr(args, role), getattr(args, f"{role}_sha")) for role in ROLES}
        result = score(
            *run,
            args.reference,
            args.reference_sha,
            receipts,
            args.output,
            scorer_sha=args.scorer_sha,
            billing=args.billing,
            manual_review=args.manual_review,
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
