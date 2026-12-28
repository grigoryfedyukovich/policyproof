"""Run a guard-backed, two-round repair comparison on fresh Cedar policy families."""

from __future__ import annotations

import argparse
import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from random import Random

from app.dsl.ast import Expr
from app.verifier.cedar import CedarRevision, compare_cedar_revisions
from pydantic import ValidationError

from bench.policy_authoring_feedback.logic import formula

from .authoring import clauses_for, parse_json, recover_json
from .fresh_policies import FAMILIES
from .mutations import edits, expr_data
from .review_trial import (
    BINARY,
    CEDAR_VOCABULARY,
    SETTINGS,
    TRANSPORT,
    native,
    pair_payload,
    response,
)
from .study import REPO, digest, file_hash, read, stable, write
from .witness import Domain, cedar_domain

SEED = "policyproof-fresh-r6-v1"
CEDAR = REPO / "evidence/cedar-c1/tools/cedar"
ARMS = ("uniform", "solver")
PHASE_SLOTS = {"author": 8, "review1": 16, "review2": 16, "case": 96}
AUTHOR = (
    "Translate the supplied source into one complete Boolean allow expression over the stated "
    "six input fields. Use identifiers, True, False, parentheses, and/or/not and == or !=. "
    "Cover default denial, each grant and overriding restriction. Return one JSON object with "
    "packet_sha256, author, choice='repair', expression, reason and citation (clause_id and one "
    "literal excerpt from that clause). If the source does not support a translation, return "
    "packet_sha256, author, choice='abstain', and reason. Include no other keys."
)
DIRECT = (
    "Use only the source, request and typed vocabulary. Answer yes if permission follows, "
    "no if permission is ruled out, or open if missing facts leave both outcomes possible. "
    "Consider all completions compatible with the facts. Return only packet_sha256, author, "
    "verdict (yes, no, open, or abstain), and reason as a JSON object."
)
MAP = (
    "Map only the supplied request facts into the six named Boolean fields. Exclude unreported "
    "facts entirely. Do not decide authorization. Return packet_sha256, author, status='mapped', "
    "and facts (JSON object with typed Boolean values). If unable to map the request, return "
    "packet_sha256, author, status='abstain', and reason instead."
)


def keyed(label):
    return digest(f"{SEED}/{label}".encode())


def split_rows(rows, key):
    groups = sorted(
        {tuple(row[name] for name in ("member", "owner", "restricted")) for row in rows},
        key=lambda values: keyed(f"{key}/group/{values}"),
    )
    allowed = set(groups[:2])
    guard = [
        index
        for index, row in enumerate(rows)
        if tuple(row[name] for name in ("member", "owner", "restricted")) in allowed
    ]
    return guard, [index for index in range(len(rows)) if index not in guard]


def describe(facts, key, index):
    who = ("Noor", "Ari", "Morgan", "Jordan", "Val", "Remy")[index]
    action = (
        f"{who} asks to {'edit' if facts['edit'] else 'read'} the document."
        if "edit" in facts
        else f"{who} asks to access the document. The requested action is unspecified."
    )
    affiliation = (
        f"{who} is {'a member' if facts['member'] else 'not a member'} "
        f"and {'owns' if facts['owner'] else 'does not own'} the document."
    )
    category = f"The document is {'restricted' if facts['restricted'] else 'unrestricted'}."
    account = (
        f"{who}'s account is {'suspended' if facts['suspended'] else 'active and not suspended'}."
    )
    consent = (
        f"This request {'has' if facts['approved'] else 'does not have'} temporary approval."
        if "approved" in facts
        else "The record leaves temporary approval unspecified."
    )
    return " ".join(
        (action, affiliation, category, account, consent)
        if int(keyed(key)[0], 16) % 2
        else (category, affiliation, account, action, consent)
    )


def selected_cases(key, rows, heldout):
    ordered = sorted(heldout, key=lambda index: keyed(f"{key}/case/{index}"))
    cases = {}
    for index, row_index in enumerate(ordered[:6]):
        facts = rows[row_index].copy()
        if index in (4, 5):
            facts.pop("edit" if index == 4 else "approved")
        cases[f"{key}-{index + 1:02d}"] = {
            "family": key,
            "facts": facts,
            "scenario": describe(facts, key, index),
            "completion_indices": [
                i for i in heldout if all(rows[i][k] == v for k, v in facts.items())
            ],
        }
    return cases


def common_packet(source):
    return {
        "typed_inputs": CEDAR_VOCABULARY,
        "input_types": dict.fromkeys(CEDAR_VOCABULARY, "Bool"),
        "target": "Does the policy allow the described request?",
        "source_clauses": {
            key: value.text for key, value in clauses_for({"source": source}).items()
        },
    }


def code_hashes():
    own = Path(__file__).parent
    paths = [
        Path(__file__),
        own / "fresh_score.py",
        own / "fresh_policies.py",
        TRANSPORT,
        own / "review_trial.py",
        own / "authoring.py",
        own / "witness.py",
        own / "mutations.py",
        REPO / "backend/app/verifier/cedar.py",
        REPO / "bench/policy_authoring_feedback/logic.py",
    ]
    return {str(path.relative_to(REPO)): file_hash(path) for path in paths}


def profile(facts, domain):
    return "".join(str(int(facts[key])) for key in domain.names)


def make_references(binary=CEDAR):
    domain = cedar_domain()
    guard_reference, heldout_reference, sources, cases = {}, {}, {}, {}
    for key, family in sorted(FAMILIES.items()):
        guard, reserved = split_rows(domain.rows, key)
        expected = formula(family.reviewed, domain.fields)
        revision = CedarRevision(family.cedar.encode(), expected)
        receipt = compare_cedar_revisions(revision, revision, cedar=binary)
        if receipt.decisions_checked != 128 or receipt.classification != "equivalent":
            raise ValueError(f"native reference failed for {key}")
        allowed = set(receipt.before_allowed)
        truth = [profile(facts, domain) in allowed for facts in domain.rows]
        guard_reference[key] = {str(i): truth[i] for i in guard}
        heldout_reference[key] = {
            "rows": {str(i): truth[i] for i in reserved},
            "reviewed": expr_data(expected),
            "cedar_sha256": receipt.sha256,
        }
        sources[key] = {"source": family.source, "guard": guard, "reserved": reserved}
        cases.update(selected_cases(key, domain.rows, reserved))
    return guard_reference, heldout_reference, sources, cases


def save_phase(root, name, packets, blocked, parents):
    """Commit a complete slot inventory before dispatch, including blocked slots."""
    if len(packets) + len(blocked) != PHASE_SLOTS[name] or set(packets).intersection(blocked):
        raise ValueError(f"incorrect slot inventory for {name}")
    stage = root / name
    stage.mkdir(mode=0o700)
    (stage / "jobs").mkdir()
    transport = native()
    launcher = transport.LAUNCHER.replace("8192 tokens", f"{SETTINGS['output_tokens']} tokens")
    jobs = []
    for slot, packet in sorted(packets.items()):
        role, key = slot.split(".", 1)
        opaque = "fresh-" + keyed(f"{name}/{slot}")[:20]
        (stage / f"{role}-inbox").mkdir(exist_ok=True)
        folder = stage / "jobs" / opaque
        folder.mkdir(mode=0o700)
        raw = stable(packet)
        h = digest(raw)
        prompt = launcher.format(digest=h, author=opaque).encode() + raw
        (folder / "packet.json").write_bytes(raw)
        (folder / "prompt.txt").write_bytes(prompt)
        jobs.append(
            {
                "job_id": opaque,
                "arm": role,
                "task": key,
                "author": opaque,
                "slot_name": f"{key}.json",
                "packet_sha256": h,
                "prompt_sha256": digest(prompt),
            }
        )
    write(
        stage / "registration.json",
        {
            "jobs": sorted(jobs, key=lambda job: job["job_id"]),
            "blocked": blocked,
            "parent_hashes": parents,
        },
    )
    print(name, "issued slots", len(jobs), "blocked", len(blocked), flush=True)


def freeze(root):
    guard, reserved, sources, cases = make_references()
    root.mkdir(mode=0o700)
    files = {
        "guard.json": guard,
        "hidden-reference.json": reserved,
        "sources.json": sources,
        "case-custody.json": cases,
    }
    for name, value in files.items():
        write(root / name, value)
    write(
        root / "freeze.json",
        {
            "protocol": SEED,
            "settings": SETTINGS,
            "planned": PHASE_SLOTS,
            "files_sha256": {name: file_hash(root / name) for name in files},
            "binary": str(BINARY),
            "binary_sha256": file_hash(BINARY),
            "cedar_sha256": file_hash(CEDAR),
            "code_sha256": code_hashes(),
            "primary": "8 independent fresh families, all 48 reserved profiles per family. "
            "Compare two-round solver vs matched uniform and unchanged author, with fallback.",
            "gate": "accept changes only when preserving every correct guard decision and correcting at least one",
            "end_to_end": "6 frozen narrative requests per family. One shared mapping, one direct reading, "
            "and independent open-result scoring on held-out profiles.",
            "stop": "two review opportunities per arm, one attempt per issued slot, no replacement",
        },
    )
    save_phase(
        root,
        "author",
        {
            f"author.{key}": common_packet(value["source"]) | {"instructions": AUTHOR}
            for key, value in sources.items()
        },
        {},
        {"freeze.json": file_hash(root / "freeze.json")},
    )


def verified(root, *, verify_binary=False, deep=False):
    record = read(root / "freeze.json")
    if record["settings"] != SETTINGS or record["code_sha256"] != code_hashes():
        raise ValueError("frozen implementation or settings changed")
    for name, h in record["files_sha256"].items():
        if name == "hidden-reference.json" and not deep:
            continue
        if file_hash(root / name) != h:
            raise ValueError(f"frozen data changed: {name}")
    if verify_binary and (
        str(BINARY) != record["binary"] or file_hash(BINARY) != record["binary_sha256"]
    ):
        raise ValueError("native launcher changed")
    return record


def registration(root, phase):
    stage = root / phase
    record = read(stage / "registration.json")
    if len(record["jobs"]) + len(record["blocked"]) != PHASE_SLOTS[phase]:
        raise ValueError("phase slot count changed")
    for name, h in record["parent_hashes"].items():
        if file_hash(root / name) != h:
            raise ValueError(f"phase parent changed: {name}")
    for job in record["jobs"]:
        folder = stage / "jobs" / job["job_id"]
        if (
            file_hash(folder / "packet.json") != job["packet_sha256"]
            or file_hash(folder / "prompt.txt") != job["prompt_sha256"]
        ):
            raise ValueError("frozen native packet changed")
    return record


def launch(root, phase, workers):
    verified(root, verify_binary=True)
    record = registration(root, phase)
    stage = root / phase
    runner = native()
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("phase is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, BINARY, job), record["jobs"]))


def decode_case(raw, job):
    repaired, syntax = recover_json(raw)
    value = parse_json(repaired)
    fields = {"author", "packet_sha256"}
    if any(value.get(key) != job[key] for key in fields):
        raise ValueError("response does not bind to the frozen slot")
    if job["arm"] == "direct":
        if set(value) != fields | {"verdict", "reason"} or value["verdict"] not in (
            "yes",
            "no",
            "open",
            "abstain",
        ):
            raise ValueError("invalid direct answer")
        return {
            "status": "abstain" if value["verdict"] == "abstain" else "accepted",
            "verdict": value["verdict"],
            "reason": value["reason"],
            "syntax_repair": syntax,
        }
    if value.get("status") == "abstain" and set(value) == fields | {"status", "reason"}:
        return {"status": "abstain", "reason": value["reason"], "syntax_repair": syntax}
    if (
        set(value) != fields | {"status", "facts"}
        or value["status"] != "mapped"
        or not isinstance(value["facts"], dict)
        or any(
            key not in CEDAR_VOCABULARY or type(boolean) is not bool
            for key, boolean in value["facts"].items()
        )
    ):
        raise ValueError("mapped facts must use the declared Boolean inputs")
    return {"status": "accepted", "facts": value["facts"], "syntax_repair": syntax}


def seal(root, phase):
    verified(root)
    registration_record = registration(root, phase)
    stage = root / phase
    sources, cases = read(root / "sources.json"), read(root / "case-custody.json")
    slots = {
        key: {"status": "blocked", "reason": reason}
        for key, reason in registration_record["blocked"].items()
    }
    sessions = set()
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for job in registration_record["jobs"]:
            key = f"{job['arm']}.{job['task']}"
            folder = stage / "jobs" / job["job_id"]
            terminal = read(folder / "terminal.json")
            ids = terminal.get("sessions", [])
            if len(ids) != len(set(ids)) or sessions.intersection(ids):
                raise ValueError("model session reused within phase")
            sessions.update(ids)
            raw = folder / "first-message.bin"
            h = file_hash(raw) if raw.is_file() else None
            row = {
                "status": terminal["status"],
                "terminal": terminal,
                "terminal_sha256": file_hash(folder / "terminal.json"),
                "raw_sha256": h,
            }
            if row["status"] == "captured":
                if (
                    h != terminal["response_sha256"]
                    or len(ids) != 1
                    or terminal["observed"]
                    != {"model": SETTINGS["model"], "effort": SETTINGS["effort"]}
                ):
                    raise ValueError("captured response lacks session or response attestation")
                try:
                    if phase == "case":
                        if job["task"] not in cases:
                            raise ValueError("unknown case")
                        row.update(decode_case(raw.read_bytes(), job))
                    else:
                        row.update(
                            response(
                                raw.read_bytes(),
                                job,
                                read(folder / "packet.json"),
                                sources[job["task"]],
                            )
                        )
                        if (
                            phase == "author"
                            and row["status"] == "accepted"
                            and row["choice"] != "repair"
                        ):
                            raise ValueError("author must supply a complete expression")
                except (ValueError, TypeError, RecursionError, ValidationError) as error:
                    row.update(status="invalid", error=str(error))
            slots[key] = row
        write(
            stage / "sealed.json",
            {
                "registration_sha256": file_hash(stage / "registration.json"),
                "slots": slots,
            },
        )
    print(phase, "sealed", dict(Counter(row["status"] for row in slots.values())), flush=True)


def sealed(root, phase):
    stage = root / phase
    record = registration(root, phase)
    receipt = read(stage / "sealed.json")
    if receipt["registration_sha256"] != file_hash(stage / "registration.json"):
        raise ValueError("phase seal differs from its registration")
    rows = receipt["slots"]
    expected_keys = set(record["blocked"])
    for job in record["jobs"]:
        key = f"{job['arm']}.{job['task']}"
        expected_keys.add(key)
        row = rows[key]
        folder = stage / "jobs" / job["job_id"]
        raw = folder / "first-message.bin"
        if (
            file_hash(folder / "terminal.json") != row["terminal_sha256"]
            or (file_hash(raw) if raw.is_file() else None) != row["raw_sha256"]
        ):
            raise ValueError("sealed session artifacts changed")
    if set(rows) != expected_keys:
        raise ValueError("unexpected sealed slot inventory")
    return rows


def prior_authors(root):
    rows = sealed(root, "author")
    return {
        key.split(".", 1)[1]: {
            "formula": row.get("formula") if row["status"] == "accepted" else None,
            "author_status": row["status"],
        }
        for key, row in rows.items()
    }


def choose_offer(key, round_number, current, eligible, excluded, domain):
    options = [index for index in eligible if index not in excluded]
    if not options:
        return {"status": "no_unseen_guard_profile"}
    typed = Domain(
        domain.fields, [tuple(domain.rows[i][key] for key in domain.names) for i in options]
    )
    base = Expr.model_validate(current)
    before = typed.table(base)
    seed = f"{key}/round/{round_number}"
    ranked = sorted(
        edits(base, typed.env),
        key=lambda edit: keyed(f"{seed}/{edit.kind}/{edit.location}/{expr_data(edit.alternative)}"),
    )
    tried = {"equivalent": 0, "unknown": 0}
    for edit in ranked:
        alt = edit.alternative
        after = typed.table(alt)
        if before == after:
            tried["equivalent"] += 1
            continue
        checked = typed.compare(base, alt)
        if checked["status"] == "unknown":
            tried["unknown"] += 1
            continue
        if checked["status"] != "distinguished":
            raise RuntimeError("finite interpreter and solver disagree about the mutation")
        sampled = Random(int(keyed(f"{seed}/uniform"), 16)).randrange(len(options))
        witness = typed.rows.index(checked["facts"])
        order = ["original", "alternative"]
        Random(int(keyed(f"{seed}/order"), 16)).shuffle(order)
        return {
            "status": "eligible",
            "original": current,
            "alternative": expr_data(alt),
            "edit": edit.kind,
            "location": list(edit.location),
            "witness_index": options[witness],
            "random_index": options[sampled],
            "facts": checked["facts"],
            "predictions": checked["predictions"],
            "random_scenario": typed.rows[sampled],
            "random_predictions": [before[sampled], after[sampled]],
            "order": order,
            "other_queries": tried,
        }
    return {"status": "no_distinguishing_guard_case", "other_queries": tried}


def guard_decision(current, proposal, truth, domain):
    before = domain.table(Expr.model_validate(current))
    after = domain.table(Expr.model_validate(proposal))
    corrected = sorted(
        int(i) for i, val in truth.items() if before[int(i)] != val and after[int(i)] == val
    )
    regressed = sorted(
        int(i) for i, val in truth.items() if before[int(i)] == val and after[int(i)] != val
    )
    if regressed:
        action = "kept_for_guard_regression"
    elif not corrected:
        action = "kept_without_guard_improvement"
    else:
        action = "adopted"
    return {
        "action": action,
        "guard_corrected": corrected,
        "guard_regressed": regressed,
        "formula": proposal if action == "adopted" else current,
    }


def lock_reviews(root, number):
    verified(root)
    phase = f"review{number}"
    rows = sealed(root, phase)
    offers = read(root / f"{phase}-offers.json")
    authors = prior_authors(root)
    guard = read(root / "guard.json")
    domain = cedar_domain()
    previous = read(root / "review1-lock.json") if number == 2 else None
    lock = {}
    for key in authors:
        for arm in ARMS:
            slot = f"{arm}.{key}"
            initial = authors[key]["formula"] if previous is None else previous[slot]["formula"]
            review = rows[slot]
            outcome = {
                "formula": initial,
                "review_status": review["status"],
                "action": "kept_without_admitted_review"
                if initial is not None
                else "unavailable_author",
            }
            if review["status"] == "accepted":
                if initial is None:
                    raise ValueError("review of an unavailable original")
                offer = offers[slot]
                if offer["original"] != initial:
                    raise ValueError("review is not based on the locked original")
                choice = review["choice"]
                chosen = (
                    "new_expression"
                    if choice == "repair"
                    else offer["order"][0 if choice == "A" else 1]
                )
                proposal = review["formula"] if chosen == "new_expression" else offer[chosen]
                outcome.update(
                    guard_decision(initial, proposal, guard[key], domain), proposal=chosen
                )
            lock[slot] = outcome
    write(root / f"{phase}-lock.json", lock)
    write(
        root / f"{phase}-lock-receipt.json",
        {
            "phase_seal": file_hash(root / phase / "sealed.json"),
            "offers": file_hash(root / f"{phase}-offers.json"),
            "lock": file_hash(root / f"{phase}-lock.json"),
        },
    )
    print(
        phase, "guard decisions", dict(Counter(row["action"] for row in lock.values())), flush=True
    )


def current_lock(root, phase):
    receipt = read(root / f"{phase}-lock-receipt.json")
    for key, path in (
        ("phase_seal", root / phase / "sealed.json"),
        ("offers", root / f"{phase}-offers.json"),
        ("lock", root / f"{phase}-lock.json"),
    ):
        if file_hash(path) != receipt[key]:
            raise ValueError("guard receipt provenance differs")
    return read(root / f"{phase}-lock.json")


def prepare_review(root, number):
    verified(root)
    sources = read(root / "sources.json")
    authors = prior_authors(root)
    phase = f"review{number}"
    domain = cedar_domain()
    previous = current_lock(root, "review1") if number == 2 else None
    prior_offers = read(root / "review1-offers.json") if previous is not None else {}
    packets, blocked, offers = {}, {}, {}
    for key, author in authors.items():
        excluded = set()
        for arm in ARMS:
            shown = prior_offers.get(f"{arm}.{key}", {})
            excluded.update(
                shown[part] for part in ("random_index", "witness_index") if part in shown
            )
        for arm in ARMS:
            slot = f"{arm}.{key}"
            current = author["formula"] if previous is None else previous[slot]["formula"]
            if current is None:
                offered = {"status": "unavailable_author"}
            else:
                offered = choose_offer(
                    key, number, current, sources[key]["guard"], excluded, domain
                )
            offers[slot] = offered
            if offered["status"] == "eligible":
                packets[slot] = pair_payload(
                    sources[key] | {"domain": "cedar", "original": current},
                    offered,
                    "B" if arm == "uniform" else "C",
                )
            else:
                blocked[slot] = offered["status"]
    write(root / f"{phase}-offers.json", offers)
    parents = {
        "author/sealed.json": file_hash(root / "author/sealed.json"),
        f"{phase}-offers.json": file_hash(root / f"{phase}-offers.json"),
    }
    if previous is not None:
        parents["review1-lock-receipt.json"] = file_hash(root / "review1-lock-receipt.json")
    save_phase(root, phase, packets, blocked, parents)


def prepare_cases(root):
    verified(root)
    current_lock(root, "review2")
    sources, cases = read(root / "sources.json"), read(root / "case-custody.json")
    packets = {}
    for key, case in cases.items():
        common = common_packet(sources[case["family"]]["source"]) | {"request": case["scenario"]}
        packets[f"direct.{key}"] = common | {"instructions": DIRECT}
        packets[f"map.{key}"] = common | {"instructions": MAP}
    save_phase(
        root,
        "case",
        packets,
        {},
        {"review2-lock-receipt.json": file_hash(root / "review2-lock-receipt.json")},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "launch", "seal", "prepare", "lock"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--stage", choices=PHASE_SLOTS)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.root)
    elif args.command == "launch" and args.stage:
        launch(args.root, args.stage, args.workers)
    elif args.command == "seal" and args.stage:
        seal(args.root, args.stage)
    elif args.command == "prepare" and args.stage == "case":
        prepare_cases(args.root)
    elif args.command in ("prepare", "lock") and args.stage in ("review1", "review2"):
        number = int(args.stage[-1])
        (prepare_review if args.command == "prepare" else lock_reviews)(args.root, number)
    else:
        parser.error("invalid phase for the selected command")


if __name__ == "__main__":
    main()
