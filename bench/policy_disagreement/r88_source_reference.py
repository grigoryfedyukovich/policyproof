"""Version the independently reviewed owner-read scope for archived Cedar scoring."""

from __future__ import annotations

import argparse
from itertools import product
from pathlib import Path

from app.dsl.ast import Expr

from bench.policy_authoring_feedback.logic import formula

from . import r84_panel as panel
from .fresh_score import expected_answer
from .mutations import expr_data
from .r8_synthesis import bits
from .study import file_hash, read, write
from .witness import cedar_domain

VERSION = "policyproof-r88c-source-aligned-owner-read-v1"
PAIRED_REVIEW = "policyproof-r88-owner-scope-paired-clarification-v1"
FAMILY = "layered-clearance-08"
OWNER_BRANCH = '((resource.owner == principal) && !(action == Action::"edit"))'
RESTRICTED_OWNER_BRANCH = (
    '((resource.owner == principal) && resource.restricted && !(action == Action::"edit"))'
)
REVIEWED_RULE = (
    "not suspended and ((member and (not restricted or approved)) "
    "or (owner and restricted and not edit))"
)


def paired_owner_decisions(source, review, domain):
    """Bind the frozen source judgments to the four fully specified read requests."""
    stage = review / "pair-study/batches/paired_scope"
    source_lock = review / "pair-study/source-lock.json"
    frozen = review / "pair-study/freeze.json"
    score_path = review / "pair-score-3.12.json"
    other_score = review / "pair-score-3.14.json"
    if score_path.read_bytes() != other_score.read_bytes():
        raise ValueError("paired source judgments differ across runtimes")
    sealed = stage / "sealed.json"
    registration = stage / "registration.json"
    score, custody, raw = read(score_path), read(source_lock), read(sealed)
    if (
        score["protocol"] != PAIRED_REVIEW
        or score["source_lock_sha256"] != file_hash(source_lock)
        or custody
        != {"freeze_sha256": file_hash(frozen), "reviewer_receipt_sha256": file_hash(sealed)}
        or raw["registration_sha256"] != file_hash(registration)
    ):
        raise ValueError("paired scope decisions do not bind to sealed source receipts")
    jobs = {job["task"]: job for job in read(registration)["jobs"]}
    if set(jobs) != {"r1", "r2"} or raw["slots"].keys() != jobs.keys():
        raise ValueError("expected two independently registered source readers")
    sessions = set()
    for role, job in jobs.items():
        folder = stage / "jobs" / job["job_id"]
        packet, response = read(folder / "packet.json"), raw["slots"][role]
        if (
            response["status"] != "accepted"
            or packet["source"] != source
            or file_hash(folder / "packet.json") != job["packet_sha256"]
            or response["reply"]["packet_sha256"] != packet["packet_sha256"]
            or file_hash(folder / "first-message.bin") != response["artifacts"]["first-message.bin"]
            or packet["requests"].keys() != score["paired_scope"].keys()
            or any(
                packet["requests"][case] != row["facts"]
                or response["reply"]["cases"][case] != row["reviewers"][role]
                for case, row in score["paired_scope"].items()
            )
        ):
            raise ValueError("paired scope review is incomplete or refers to a different source")
        observed = response["terminal"].get("sessions", ())
        if len(observed) != 1 or observed[0] in sessions:
            raise ValueError("paired scope review needs independent sessions")
        sessions.add(observed[0])

    decisions = {}
    expected = {
        (False, True, restricted, False, False, approved)
        for restricted, approved in product((False, True), repeat=2)
    }
    seen = set()
    for row in score["paired_scope"].values():
        profile = tuple(row["facts"][name] for name in domain.names)
        i = row["index"]
        verdict = "allow" if row["facts"]["restricted"] else "deny"
        if (
            type(i) is not int
            or not 0 <= i < len(domain.rows)
            or any(type(value) is not bool for value in profile)
            or profile not in expected
            or profile in seen
            or row["facts"] != domain.rows[i]
            or row["source_consensus"] != verdict
            or any(row["reviewers"][role]["verdict"] != verdict for role in jobs)
        ):
            raise ValueError("paired source judgments do not support the narrow owner-read grant")
        seen.add(profile)
        decisions[i] = verdict
    if seen != expected:
        raise ValueError("paired source review lacks a required owner-read profile")
    return decisions, {
        "paired_read_score_sha256": file_hash(score_path),
        "paired_read_lock_sha256": file_hash(source_lock),
        "paired_read_receipt_sha256": file_hash(sealed),
    }


def owner_reference(reference, decisions, domain):
    """Compile the reviewed scope independently of any submitted author formula."""
    if reference["cedar"].count(OWNER_BRANCH) != 1:
        raise ValueError("the enrolled reference lacks the expected owner-read branch")
    reviewed = formula(REVIEWED_RULE, domain.fields)
    vector = bits(domain.table(reviewed))
    original = reference["vector"]
    changes = [
        i for i, (before, after) in enumerate(zip(original, vector, strict=True)) if before != after
    ]
    expected = [
        i
        for i, verdict in sorted(decisions.items())
        if (original[i] == "1") != (verdict == "allow")
    ]
    if (
        len(changes) != 2
        or changes != expected
        or any(original[i] != "1" or vector[i] != "0" for i in changes)
    ):
        raise ValueError("the owner-read version changes profiles beyond the reviewed discrepancy")
    if any((vector[i] == "1") != (verdict == "allow") for i, verdict in decisions.items()):
        raise ValueError("the reference derivation disagrees with the paired source review")
    cedar = reference["cedar"].replace(OWNER_BRANCH, RESTRICTED_OWNER_BRANCH)
    return (
        reference | {"cedar": cedar, "reviewed": expr_data(reviewed), "vector": vector},
        [
            {"index": i, "facts": domain.rows[i], "before": "allow", "after": "deny"}
            for i in changes
        ],
    )


def request_changes(original, revised):
    return {
        key: {"before": before, "after": after, "completions": case["completions"]}
        for key, case in original["requests"].items()
        if (before := expected_answer(original["vector"][i] == "1" for i in case["completions"]))
        != (after := expected_answer(revised["vector"][i] == "1" for i in case["completions"]))
    }


def materialize(panel_root, review):
    sources, requests, references, _ = panel.read_panel(panel_root, narratives=True, labels=True)
    if sources.keys() != requests.keys() or sources.keys() != references.keys():
        raise ValueError("reference inputs do not cover the frozen panel")
    domain = cedar_domain()
    source = sources[FAMILY]["source"]
    decisions, evidence = paired_owner_decisions(source, review, domain)
    original = references[FAMILY]
    revised, changes = owner_reference(original, decisions, domain)
    panel.validate_native(
        (FAMILY, revised["vector"], Expr.model_validate(revised["reviewed"]), revised["cedar"])
    )
    manifest = {
        "version": VERSION,
        "baseline_panel_sha256": file_hash(panel_root / "freeze.json"),
        "baseline_reference_sha256": file_hash(panel_root / "custody/reference.json"),
        "family": FAMILY,
        "family_count": len(references),
        "request_count": sum(map(len, requests.values())),
        "evidence": evidence,
        "fixed_changes": changes,
        "request_changes": request_changes(original, revised),
    }
    return manifest, {FAMILY: revised}, references


def freeze(panel_root, review, output):
    manifest, patch, _ = materialize(panel_root, review)
    output.mkdir(mode=0o700)
    write(output / "reference.json", patch)
    write(
        output / "freeze.json",
        manifest | {"reference_sha256": file_hash(output / "reference.json")},
    )


def load(panel_root, review, version):
    manifest, expected, original = materialize(panel_root, review)
    patch_path = version / "reference.json"
    patch = read(patch_path)
    record = read(version / "freeze.json")
    if patch != expected or record != manifest | {"reference_sha256": file_hash(patch_path)}:
        raise ValueError("versioned reference or provenance differs from the source review")
    return record, original, original | patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify"))
    parser.add_argument("panel", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("version", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args.panel, args.review, args.version)
    else:
        load(args.panel, args.review, args.version)


if __name__ == "__main__":
    main()
