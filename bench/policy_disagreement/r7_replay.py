"""Freeze R7 reconstructions and scope proofs, then open the archived R6 references."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from app.dsl.ast import Expr

from bench.policy_authoring_feedback.logic import formula

from .authoring import input_evidence, parse_json, recover_json
from .fresh_score import expected_answer
from .fresh_trial import current_lock, guard_decision, registration, sealed, verified
from .mutations import expr_data
from .preservation import check, restricted
from .scope import apprentice_read_control, extract_scope
from .semantic_recovery import recover
from .study import REPO, file_hash, read, write
from .witness import Theory, cedar_domain

PROTOCOL = "policyproof-r7-archive-replay-v1"
METHODS = (
    "original",
    "unique_recovery",
    "consensus",
    "archived_uniform",
    "archived_solver",
    "reviewed",
)


def hash_code():
    return {
        str(Path(__file__).with_name(f"{name}.py").relative_to(REPO)): file_hash(
            Path(__file__).with_name(f"{name}.py")
        )
        for name in (
            "r7_replay",
            "syntax_recovery",
            "semantic_recovery",
            "structured",
            "scope",
            "preservation",
        )
    }


def truth_bits(values):
    return "".join("1" if value else "0" for value in values)


def raw_responses(parent, phase):
    stage = parent / phase
    return {
        f"{job['arm']}.{job['task']}": stage / "jobs" / job["job_id"] / "first-message.bin"
        for job in registration(parent, phase)["jobs"]
    }


def freeze_authors(parent, domain):
    rows = sealed(parent, "author")
    captures = raw_responses(parent, "author")
    report = {}
    for slot, row in sorted(rows.items()):
        key = slot.split(".", 1)[1]
        record = {
            "original_status": row["status"],
            "original_error": row.get("error"),
            "status": "unresolved",
            "behaviors": [],
        }
        raw = captures[slot].read_bytes() if slot in captures and captures[slot].is_file() else None
        if raw is not None:
            record["raw"] = input_evidence(raw)
        if row["status"] == "accepted":
            expression = Expr.model_validate(row["formula"])
            record.update(
                status="original",
                assumption="unaltered_admitted_formula",
                behaviors=[
                    {
                        "truth": truth_bits(domain.table(expression)),
                        "formula": row["formula"],
                        "offsets": [],
                    }
                ],
            )
        elif (
            row["status"] == "invalid"
            and row["terminal"]["status"] == "captured"
            and raw is not None
        ):
            try:
                sanitized, repair = recover_json(raw)
                authored = parse_json(sanitized)
                text = authored["expression"]
                if not isinstance(text, str):
                    raise ValueError("authored expression is not text")
                record["expression_bytes"] = input_evidence(text.encode())
                if repair:
                    record["same_r6_json_repair"] = repair
                result = recover(text, domain)
                record.update(
                    status=result.status,
                    assumption=result.assumption,
                    reason=result.reason,
                    behaviors=[
                        {
                            "truth": truth_bits(group.truth),
                            "formula": expr_data(group.expression),
                            "offsets": list(group.offsets),
                        }
                        for group in result.behavior
                    ],
                    rejected_offsets=list(result.rejected_offsets),
                    distinguishing=result.distinguishing,
                    consensus_profiles=sum(value is not None for value in result.consensus),
                )
            except (KeyError, ValueError, TypeError) as error:
                record["reason"] = str(error)
        report[key] = record
    return report


def proposal_formula(review, offer, raw, job, domain):
    if review["status"] == "accepted":
        choice = review["choice"]
        return (
            review["formula"]
            if choice == "repair"
            else offer[offer["order"][0 if choice == "A" else 1]]
        ), review["citation"]
    if review["status"] != "invalid" or raw is None:
        raise ValueError("no executable reviewer proposal")
    body = parse_json(recover_json(raw)[0])
    if any(body.get(key) != job[key] for key in ("author", "packet_sha256")):
        raise ValueError("inadmissible review has incorrect packet binding")
    choice = body.get("choice")
    if choice == "repair":
        return expr_data(formula(body.get("expression"), domain.fields)), body.get("citation")
    if choice in ("A", "B"):
        return offer[offer["order"][0 if choice == "A" else 1]], body.get("citation")
    raise ValueError("no executable reviewer proposal")


def scope_proofs(original, proposal, scope, domain):
    frozen_scope = (
        None
        if scope is None
        else {
            **asdict(scope),
            "expression": expr_data(scope.expression),
            "citation": scope.citation.model_dump(mode="json"),
            "provenance": [span.model_dump(mode="json") for span in scope.provenance],
        }
    )
    detail = {"scope": frozen_scope, "check": check(original, proposal, scope, domain)}
    if scope is not None:
        clipped = restricted(original, proposal, scope)
        detail.update(
            restricted=expr_data(clipped), restricted_check=check(original, clipped, scope, domain)
        )
    return detail


def freeze_proposals(parent, domain):
    sources = read(parent / "sources.json")
    output = {}
    for phase in ("review1", "review2"):
        rows = sealed(parent, phase)
        offers_path = parent / f"{phase}-offers.json"
        offers = read(offers_path)
        jobs = {f"{job['arm']}.{job['task']}": job for job in registration(parent, phase)["jobs"]}
        captures = raw_responses(parent, phase)
        for key, review in sorted(rows.items()):
            policy = key.split(".", 1)[1]
            offer = offers[key]
            record = {
                "phase": phase,
                "slot": key,
                "family": policy,
                "admission": review["status"],
                "status": "unavailable",
            }
            output[f"{phase}/{key}"] = record
            if offer["status"] != "eligible":
                record["reason"] = offer["status"]
                continue
            if key not in captures or not captures[key].is_file():
                record["reason"] = "no retained review response"
                continue
            raw = captures[key].read_bytes()
            record["raw"] = input_evidence(raw)
            try:
                decision, citation = proposal_formula(review, offer, raw, jobs[key], domain)
                before = Expr.model_validate(offer["original"])
                after = Expr.model_validate(decision)
                domain.table(after)
            except (ValueError, KeyError, TypeError, RecursionError) as error:
                record["reason"] = str(error)
                continue
            scope = None
            if isinstance(citation, dict):
                try:
                    scope = extract_scope(sources[policy]["source"], citation, domain.fields)
                except ValueError as error:
                    record["citation_error"] = str(error)
            record.update(
                status="executable",
                parent=offer["original"],
                proposed=decision,
                automatic=scope_proofs(before, after, scope, domain),
            )
            manual = apprentice_read_control(scope, domain.fields) if scope is not None else None
            if manual is not None:
                record["manual_apprentice"] = scope_proofs(before, after, manual, domain)
    return output


def freeze(root, parent):
    verified(parent)
    domain = cedar_domain()
    recovery = freeze_authors(parent, domain)
    proposals = freeze_proposals(parent, domain)
    root.mkdir(mode=0o700)
    write(root / "reconstruction.json", recovery)
    write(root / "proposals.json", proposals)
    inputs = [
        "freeze.json",
        "sources.json",
        "guard.json",
        "hidden-reference.json",
        "case-custody.json",
    ]
    inputs += [f"{phase}/sealed.json" for phase in ("author", "review1", "review2", "case")]
    inputs += [
        f"{phase}{suffix}.json"
        for phase in ("review1", "review2")
        for suffix in ("-offers", "-lock", "-lock-receipt")
    ]
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "archived_root": str(parent.resolve()),
            "code": hash_code(),
            "parent_hashes": {name: file_hash(parent / name) for name in inputs},
            "reconstruction_sha256": file_hash(root / "reconstruction.json"),
            "proposals_sha256": file_hash(root / "proposals.json"),
            "selection": "no reference outcomes used in syntax or scope decisions",
            "replay": "separate archived parent per proposal, no re-running authoring or review",
        },
    )


def reference(root):
    lock = read(root / "freeze.json")
    parent = Path(lock["archived_root"])
    if (
        lock["protocol"] != PROTOCOL
        or lock["code"] != hash_code()
        or lock["reconstruction_sha256"] != file_hash(root / "reconstruction.json")
        or lock["proposals_sha256"] != file_hash(root / "proposals.json")
    ):
        raise ValueError("R7 code or label-blind selections changed")
    if any(file_hash(parent / key) != h for key, h in lock["parent_hashes"].items()):
        raise ValueError("R6 artifact changed after the R7 holdout freeze")
    verified(parent, deep=True)
    return parent


def parse_table(row):
    choices = [[bit == "1" for bit in case["truth"]] for case in row["behaviors"]]
    return tuple(value[0] if len(set(value)) == 1 else None for value in zip(*choices, strict=True))


def totals(table, truth):
    if not table:
        return {"correct": 0, "wrong": 0, "unanswered": len(truth), "exact": False}
    correct = sum(table[index] is val for index, val in truth.items())
    unanswered = sum(table[index] is None for index in truth)
    return {
        "correct": correct,
        "wrong": len(truth) - correct - unanswered,
        "unanswered": unanswered,
        "exact": correct == len(truth),
    }


def mapped_verdict(expressions, mapping, domain):
    if mapping["status"] != "accepted" or not expressions:
        return "unanswered"
    possible = set()
    for payload in expressions:
        answer = domain.possible(Theory(Expr.model_validate(payload)), mapping["facts"])
        if answer.status not in ("decided", "open"):
            return "unanswered"
        possible.add(expected_answer(answer.values))
    return possible.pop() if len(possible) == 1 else "unanswered"


def recovery_score(recovery, hidden, cases, narratives, uniform, solver, domain):
    policies, by_case = {}, {}
    for key, row in recovery.items():
        current = [group["formula"] for group in row["behaviors"]]
        original = current if row["status"] == "original" else []
        unique = current if row["status"] in ("original", "unique_behavior") else []
        expressions = {
            "original": original,
            "unique_recovery": unique,
            "consensus": current,
            "archived_uniform": [uniform[key]] if uniform[key] is not None else [],
            "archived_solver": [solver[key]] if solver[key] is not None else [],
            "reviewed": [hidden[key]["reviewed"]],
        }
        consensus = parse_table(row)
        decisions = {
            method: (domain.table(Expr.model_validate(items[0])) if items else ())
            for method, items in expressions.items()
            if method != "consensus"
        }
        decisions["consensus"] = consensus
        truth = {int(index): answer for index, answer in hidden[key]["rows"].items()}
        policies[key] = {method: totals(values, truth) for method, values in decisions.items()}
        for case_id, case in cases.items():
            if case["family"] != key:
                continue
            expected = expected_answer(truth[index] for index in case["completion_indices"])
            mapped = narratives[f"map.{case_id}"]
            results = {
                method: mapped_verdict(items, mapped, domain)
                for method, items in expressions.items()
            }
            by_case[case_id] = {
                "family": key,
                "truth": expected,
                "mapping_status": mapped["status"],
                "outcomes": results,
            }
    fixed = {
        method: {
            field: sum(row[method][field] for row in policies.values())
            for field in ("correct", "wrong", "unanswered", "exact")
        }
        for method in METHODS
    }
    narrative = {
        method: dict(
            Counter(
                "unanswered"
                if row["outcomes"][method] == "unanswered"
                else "correct"
                if row["outcomes"][method] == row["truth"]
                else "wrong"
                for row in by_case.values()
            )
        )
        for method in METHODS
    }
    return {"fixed": fixed, "fixed_by_family": policies, "narrative": narrative, "cases": by_case}


def compare(reference, original, proposed):
    corrected = sorted(
        i for i, truth in reference.items() if original[i] != truth and proposed[i] == truth
    )
    regressed = sorted(
        i for i, truth in reference.items() if original[i] == truth and proposed[i] != truth
    )
    return {"corrected": corrected, "regressed": regressed, "net": len(corrected) - len(regressed)}


def gated_alternatives(proposal, original, truth, domain):
    record = {
        "original_guard": (
            guard_decision(original, proposal["proposed"], truth, domain)
            if proposal["admission"] == "accepted"
            else {"formula": original, "action": "kept_unadmitted_review"}
        )
    }
    for label, stage in (("scope_rejection", "check"), ("scope_limited", "restricted_check")):
        evidence = proposal["automatic"]
        if (
            proposal["admission"] == "accepted"
            and evidence.get(stage, {}).get("status") == "preserved"
        ):
            chosen = proposal["proposed"] if label == "scope_rejection" else evidence["restricted"]
            record[label] = guard_decision(original, chosen, truth, domain)
        else:
            state = evidence.get(stage, evidence["check"])["status"]
            record[label] = {"formula": original, "action": f"kept_{state}"}
    manual = proposal.get("manual_apprentice")
    if (
        manual is not None
        and proposal["admission"] == "accepted"
        and manual["restricted_check"]["status"] == "preserved"
    ):
        record["manual_limited"] = guard_decision(original, manual["restricted"], truth, domain)
    return record


def proposal_score(proposals, guard, hidden, locks, cases, narratives, domain):
    output = {}
    for key, proposal in proposals.items():
        family = proposal["family"]
        result = {
            "family": family,
            "status": proposal["status"],
            "admission": proposal["admission"],
        }
        output[key] = result
        if proposal["status"] != "executable":
            continue
        guard_truth = guard[family]
        guarded = {int(i): v for i, v in guard_truth.items()}
        reserved = {int(i): v for i, v in hidden[family]["rows"].items()}
        original = proposal["parent"]
        gated = gated_alternatives(proposal, original, guard_truth, domain)
        if (
            gated["original_guard"]["formula"]
            != locks[proposal["phase"]][proposal["slot"]]["formula"]
        ):
            raise RuntimeError("archived guard replay selected a different policy")
        base = domain.table(Expr.model_validate(original))
        treatments = {
            "raw_proposal": {"formula": proposal["proposed"], "action": "counterfactual"},
            **gated,
        }
        scores = {}
        for method, treatment in treatments.items():
            candidate = domain.table(Expr.model_validate(treatment["formula"]))
            verdicts = {}
            for case_id, case in cases.items():
                if case["family"] == family:
                    truth = expected_answer(reserved[i] for i in case["completion_indices"])
                    mapping = narratives[f"map.{case_id}"]
                    verdicts[case_id] = {
                        "truth": truth,
                        "parent": mapped_verdict([original], mapping, domain),
                        "candidate": mapped_verdict([treatment["formula"]], mapping, domain),
                    }
            scores[method] = {
                "action": treatment["action"],
                "guard": compare(guarded, base, candidate),
                "reserved": compare(reserved, base, candidate),
                "narrative": verdicts,
            }
        result.update(
            methods=scores,
            scope_status=proposal["automatic"]["check"]["status"],
            scope_origin=proposal["automatic"]["scope"]["extraction"]
            if proposal["automatic"]["scope"] is not None
            else None,
        )
    return output


def score(root):
    parent = reference(root)
    domain = cedar_domain()
    recovery, proposals = read(root / "reconstruction.json"), read(root / "proposals.json")
    hidden, guard = read(parent / "hidden-reference.json"), read(parent / "guard.json")
    cases, narratives = read(parent / "case-custody.json"), sealed(parent, "case")
    old_locks = {phase: current_lock(parent, phase) for phase in ("review1", "review2")}
    truth = recovery_score(
        recovery,
        hidden,
        cases,
        narratives,
        {family: old_locks["review2"][f"uniform.{family}"]["formula"] for family in recovery},
        {family: old_locks["review2"][f"solver.{family}"]["formula"] for family in recovery},
        domain,
    )
    return {
        "freeze_sha256": file_hash(root / "freeze.json"),
        "author_recovery": dict(Counter(row["status"] for row in recovery.values())),
        "recovery_scores": truth,
        "proposal_replay": proposal_score(
            proposals, guard, hidden, old_locks, cases, narratives, domain
        ),
        "authoring_sessions": 0,
        "review_sessions": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("freeze", "score"))
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "path", type=Path, help="R6 archive for freeze; fresh output file for score"
    )
    args = parser.parse_args()
    if args.phase == "freeze":
        freeze(args.root, args.path)
    else:
        outcome = score(args.root)
        write(args.path, outcome)
        print(outcome["author_recovery"], outcome["recovery_scores"]["fixed"], flush=True)


if __name__ == "__main__":
    main()
