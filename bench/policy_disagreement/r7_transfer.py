"""Freeze, issue and lock the fresh-family R7.7 comparison."""

from __future__ import annotations

import argparse
import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from app.dsl.ast import BOOL, FrozenModel, PolicyModule, SymbolDecl
from pydantic import Field
from z3 import Z3Exception

from . import fresh_trial, structured
from .authoring import (
    Citation,
    Contract,
    clauses_for,
    correction_packet,
    input_evidence,
    parse_json,
    recover_json,
    resolve,
)
from .fresh_trial import BINARY, CEDAR, DIRECT, MAP, choose_offer, common_packet, decode_case
from .mutations import expr_data
from .review_trial import CEDAR_VOCABULARY, native, pair_payload
from .study import REPO, digest, file_hash, read, stable, write
from .transfer_policies import FAMILIES, qualified_panel
from .witness import cedar_domain

PROTOCOL = "policyproof-r7.7-transfer-v1"
SETTINGS = fresh_trial.SETTINGS | {"output_tokens": 2048}
MAX_EXPANDED_NODES = 2048
ARMS = ("uniform", "solver")
STAGES = ("author", "correction", "review", "case")
TREATMENTS = ("original_guard", "scope_rejection", "scope_limited", "manual_limited")


class ReviewReply(FrozenModel):
    author: str
    packet_sha256: str
    choice: Literal["A", "B", "repair", "abstain"]
    reason: str = Field(min_length=1)
    citation: Citation | None = None
    program: structured.Program | None = None


def contract(source):
    return Contract(
        "document_access",
        {"source": source},
        tuple(
            SymbolDecl(symbol_id=key, name=key, sort=BOOL, description=meaning)
            for key, meaning in CEDAR_VOCABULARY.items()
        ),
        "allow",
        "Does the complete document request have permission?",
    )


def author_packet(source):
    packet = structured.make_packet(contract(source))
    packet["instructions"] += (
        " The policy denies by default if no grant applies. Account for overriding restrictions."
    )
    return packet


def review_packet(source, offer, arm):
    packet = pair_payload(
        {"source": source, "domain": "cedar", "original": offer["original"]},
        offer,
        "B" if arm == "uniform" else "C",
    )
    return packet | {
        "response_schema": ReviewReply.model_json_schema(),
        "instructions": (
            "Assess the two anonymous complete Boolean policies against the supplied source. "
            "The scenario shows predictions, not a reference answer. Choose A or B, supply a "
            "complete repaired program, or abstain if the source is unclear. Explain your choice. "
            "For A, B or repair, cite the exact full sentence that most directly warrants your "
            "change, with its clause_id. Use the named allow decision for any repair. Input "
            "indices refer to earlier steps, indexed from zero. The last step is the decision. "
            "Use every step. For branch provide condition, Boolean then-result and Boolean "
            "else-result in that order. Include program only for repair. For abstain omit "
            "program and citation. Return one JSON object."
        ),
    }


def expression(module):
    return expr_data(PolicyModule.model_validate(module).rules[0].assertion.right)


def bound_program(program):
    sizes = []
    for index, step in enumerate(program.steps):
        if any(child >= index for child in step.inputs):
            raise ValueError(f"steps[{index}] inputs must point to earlier steps")
        operands = [sizes[child] for child in step.inputs]
        size = 1 + sum(operands)
        if step.op == "branch" and len(operands) == 3:
            size += 3 + operands[0]
        if size > MAX_EXPANDED_NODES:
            raise ValueError(f"steps[{index}] exceeds the expanded decision size limit")
        sizes.append(size)


def decode_author(raw, job, source, first=None, packet=None):
    author_contract = contract(source)
    try:
        payload = structured.FragmentReply.model_validate(parse_json(recover_json(raw)[0]))
        if payload.program is not None:
            bound_program(payload.program)
    except ValueError as error:
        return {"status": "invalid", "original": input_evidence(raw), "error": str(error)}
    if first is not None:
        return structured.admit_correction(
            author_contract,
            first,
            packet,
            raw,
            job["packet_sha256"],
            job["author"],
        )["correction"]
    return structured.admit(author_contract, raw, job["packet_sha256"], job["author"])


def decode_review(raw, job, source, offer):
    candidate, repair = recover_json(raw)
    reply = ReviewReply.model_validate(parse_json(candidate))
    if (reply.author, reply.packet_sha256) != (job["author"], job["packet_sha256"]):
        raise ValueError("review is not bound to its frozen packet")
    if not reply.reason.strip():
        raise ValueError("review reason must contain text")
    if reply.choice == "abstain":
        if reply.program is not None or reply.citation is not None:
            raise ValueError("abstention must omit program and citation")
        return {"status": "abstain", "reason": reply.reason, "syntax_repair": repair}
    if reply.citation is None or (reply.choice == "repair") != (reply.program is not None):
        raise ValueError("citation is required and only a repair takes a replacement program")
    sources = {"source": source}
    span = resolve(reply.citation, clauses_for(sources), sources)
    if reply.program is not None:
        bound_program(reply.program)
        proposed = expression(structured.construct(contract(source), reply.program, reply.author))
    else:
        proposed = offer[offer["order"][0 if reply.choice == "A" else 1]]
    return {
        "status": "accepted",
        "choice": reply.choice,
        "reason": reply.reason,
        "formula": proposed,
        "citation": reply.citation.model_dump(mode="json"),
        "span": span.model_dump(mode="json"),
        "syntax_repair": repair,
    }


def code_hashes():
    paths = [
        Path(__file__),
        *(
            Path(__file__).with_name(f"{stem}.py")
            for stem in (
                "transfer_policies",
                "r7_transfer_score",
                "structured",
                "preservation",
                "scope",
                "r7_replay",
                "study",
                "syntax_recovery",
                "semantic_recovery",
            )
        ),
    ]
    return fresh_trial.code_hashes() | {
        str(path.relative_to(REPO)): file_hash(path) for path in paths
    }


def transport():
    runner = native()
    runner.OUTPUT_BUDGET = SETTINGS["output_tokens"]
    return runner


def stage_slots(phase, families, cases=()):
    if phase in ("author", "correction"):
        return {f"author.{family}" for family in families}
    if phase == "review":
        return {f"{arm}.{family}" for arm in ARMS for family in families}
    return {f"{role}.{case}" for case in cases for role in ("direct", "map")}


def create_stage(root, phase, packets, blocked, parents):
    study = read(root / "freeze.json")
    if set(packets) & set(blocked) or set(packets) | set(blocked) != set(study["slots"][phase]):
        raise ValueError("phase inventory differs from the freeze")
    stage = root / phase
    stage.mkdir(mode=0o700)
    (stage / "jobs").mkdir()
    launcher = transport().LAUNCHER.replace("8192 tokens", f"{SETTINGS['output_tokens']} tokens")
    jobs = []
    for slot, packet in sorted(packets.items()):
        arm, task = slot.split(".", 1)
        identity = "transfer-" + digest(f"{PROTOCOL}/{phase}/{slot}".encode())[:20]
        folder = stage / "jobs" / identity
        folder.mkdir(mode=0o700)
        (stage / f"{arm}-inbox").mkdir(exist_ok=True)
        raw = stable(packet)
        packet_sha = digest(raw)
        prompt = launcher.format(digest=packet_sha, author=identity).encode() + raw
        (folder / "packet.json").write_bytes(raw)
        (folder / "prompt.txt").write_bytes(prompt)
        jobs.append(
            {
                "job_id": identity,
                "author": identity,
                "arm": arm,
                "task": task,
                "slot_name": f"{task}.json",
                "packet_sha256": packet_sha,
                "prompt_sha256": digest(prompt),
            }
        )
    write(stage / "registration.json", {"jobs": jobs, "blocked": blocked, "parents": parents})
    print(phase, "issued", len(jobs), "blocked", len(blocked), flush=True)


def freeze(root):
    inputs = qualified_panel()
    root.mkdir(mode=0o700)
    for name, value in inputs.items():
        write(root / name, value)
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "settings": SETTINGS,
            "files": {name: file_hash(root / name) for name in inputs},
            "code": code_hashes(),
            "binary": {"path": str(BINARY), "sha256": file_hash(BINARY)},
            "cedar_sha256": file_hash(CEDAR),
            "slots": {
                phase: sorted(stage_slots(phase, FAMILIES, inputs["case-custody.json"]))
                for phase in STAGES
            },
            "partition": "8 fresh replication families. Each has 16 guard and 48 held-out profiles.",
            "primary": "Same solver-example proposals, original guard versus scope-limited guard. "
            "Report corrections and regressions by family, including the scope-rejection control.",
            "secondary": "Matched uniform review, manual scope control, first and final author, "
            "direct answer and shared fact mapping on 48 narrative cases.",
            "stop": "One attempt per issued slot. One diagnostic correction for a captured invalid "
            "author response. One independent review per example type. No proposal chaining.",
        },
    )
    create_stage(
        root,
        "author",
        {f"author.{key}": author_packet(family.source) for key, family in FAMILIES.items()},
        {},
        {"freeze.json": file_hash(root / "freeze.json")},
    )


def verified(root, *, deep=False, binary=False):
    study = read(root / "freeze.json")
    if (
        study["protocol"] != PROTOCOL
        or study["code"] != code_hashes()
        or study["settings"] != SETTINGS
    ):
        raise ValueError("frozen code, protocol or settings differ")
    for name, expected in study["files"].items():
        if name == "hidden-reference.json" and not deep:
            continue
        if file_hash(root / name) != expected:
            raise ValueError(f"frozen input differs: {name}")
    if binary and study["binary"] != {"path": str(BINARY), "sha256": file_hash(BINARY)}:
        raise ValueError("native launcher changed")
    return study


def registered(root, phase):
    stage = root / phase
    record = read(stage / "registration.json")
    for name, expected in record["parents"].items():
        if file_hash(root / name) != expected:
            raise ValueError(f"registered parent differs: {name}")
    keys = list(record["blocked"])
    for job in record["jobs"]:
        keys.append(f"{job['arm']}.{job['task']}")
        folder = stage / "jobs" / job["job_id"]
        if (
            file_hash(folder / "packet.json") != job["packet_sha256"]
            or file_hash(folder / "prompt.txt") != job["prompt_sha256"]
        ):
            raise ValueError("registered packet or prompt differs")
    if sorted(keys) != read(root / "freeze.json")["slots"][phase]:
        raise ValueError("registered slot inventory differs")
    return record


def launch(root, phase, workers):
    verified(root, binary=True)
    stage = root / phase
    jobs = registered(root, phase)["jobs"]
    runner = transport()
    with (stage / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("phase is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, BINARY, job), jobs))


def captures(terminal, folder):
    files = ("terminal.json", "first-message.bin", "events.jsonl", "stderr.log", "journal.jsonl")
    artifacts = {name: file_hash(folder / name) for name in files if (folder / name).is_file()}
    if terminal["status"] == "captured" and (
        terminal["response_sha256"] != artifacts.get("first-message.bin")
        or len(terminal.get("sessions", [])) != 1
        or terminal["observed"] != {"model": SETTINGS["model"], "effort": SETTINGS["effort"]}
        or not 0 <= terminal["usage"]["output_tokens"] <= SETTINGS["output_tokens"]
    ):
        raise ValueError("capture lacks the registered session, settings, usage or bytes")
    return artifacts


def seal(root, phase):
    verified(root)
    registration = registered(root, phase)
    sources = read(root / "sources.json")
    stage = root / phase
    slots = {
        key: {"status": "blocked", "reason": reason}
        for key, reason in registration["blocked"].items()
    }
    first = sealed(root, "author") if phase == "correction" else {}
    offers = read(root / "offers.json") if phase == "review" else {}
    with (stage / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for job in registration["jobs"]:
            key = f"{job['arm']}.{job['task']}"
            folder = stage / "jobs" / job["job_id"]
            terminal = read(folder / "terminal.json")
            row = {
                "status": terminal["status"],
                "terminal": terminal,
                "artifacts": captures(terminal, folder),
            }
            if row["status"] == "captured":
                raw = (folder / "first-message.bin").read_bytes()
                try:
                    if phase == "case":
                        row.update(decode_case(raw, job))
                    elif phase == "review":
                        row.update(
                            decode_review(
                                raw, job, sources[job["task"]]["source"], offers[job["task"]]
                            )
                        )
                    else:
                        result = decode_author(
                            raw,
                            job,
                            sources[job["task"]]["source"],
                            first[key]["admission"] if phase == "correction" else None,
                            read(folder / "packet.json"),
                        )
                        row.update(status=result["status"], admission=result)
                        if result["status"] == "accepted":
                            row["formula"] = expression(result["module"])
                except (
                    ValueError,
                    TypeError,
                    ArithmeticError,
                    RecursionError,
                    Z3Exception,
                ) as error:
                    row.update(status="invalid", error=str(error))
            slots[key] = row
        ensure_independent([slots])
        write(
            stage / "sealed.json",
            {
                "registration_sha256": file_hash(stage / "registration.json"),
                "slots": slots,
            },
        )
    print(phase, "sealed", dict(Counter(row["status"] for row in slots.values())), flush=True)


def sealed(root, phase):
    registration = registered(root, phase)
    stage = root / phase
    record = read(stage / "sealed.json")
    slots = record["slots"]
    if (
        record["registration_sha256"] != file_hash(stage / "registration.json")
        or sorted(slots) != read(root / "freeze.json")["slots"][phase]
    ):
        raise ValueError("phase seal differs from registration")
    for job in registration["jobs"]:
        key = f"{job['arm']}.{job['task']}"
        folder = stage / "jobs" / job["job_id"]
        row = slots[key]
        terminal = read(folder / "terminal.json")
        if row["terminal"] != terminal or row["artifacts"] != captures(terminal, folder):
            raise ValueError("sealed native artifacts changed")
    return slots


def ensure_independent(phases):
    sessions = [
        thread
        for slots in phases
        for row in slots.values()
        for thread in row.get("terminal", {}).get("sessions", [])
    ]
    if len(set(sessions)) != len(sessions):
        raise ValueError("native session reused across slots")
    return len(sessions)


def prepare_correction(root):
    verified(root)
    received = sealed(root, "author")
    sources = read(root / "sources.json")
    packets, blocked = {}, {}
    for slot, row in received.items():
        if row["status"] == "invalid" and "admission" in row:
            family = slot.split(".", 1)[1]
            packets[slot] = correction_packet(
                author_packet(sources[family]["source"]), row["admission"]
            )
        else:
            blocked[slot] = f"first_attempt_{row['status']}"
    create_stage(
        root,
        "correction",
        packets,
        blocked,
        {
            "author/sealed.json": file_hash(root / "author/sealed.json"),
        },
    )


def author_rows(root):
    first, correction = (sealed(root, phase) for phase in ("author", "correction"))
    ensure_independent([first, correction])
    return {
        key: (row, correction[key] if correction[key]["status"] == "accepted" else row)
        for key, row in first.items()
    }


def prepare_review(root):
    verified(root)
    sources = read(root / "sources.json")
    domain = cedar_domain()
    packets, blocked, offers = {}, {}, {}
    for slot, (_, author) in author_rows(root).items():
        family = slot.split(".", 1)[1]
        current = author.get("formula")
        source = sources[family]
        offer = (
            choose_offer(f"r7.7/{family}", 1, current, source["guard"], set(), domain)
            if current is not None
            else {"status": "unavailable_author"}
        )
        offer["original"] = current
        offers[family] = offer
        for arm in ARMS:
            key = f"{arm}.{family}"
            if offer["status"] == "eligible":
                packets[key] = review_packet(source["source"], offer, arm)
            else:
                blocked[key] = offer["status"]
    write(root / "offers.json", offers)
    create_stage(
        root,
        "review",
        packets,
        blocked,
        {
            name: file_hash(root / name)
            for name in ("author/sealed.json", "correction/sealed.json", "offers.json")
        },
    )


def prepare_cases(root):
    from .r7_transfer_score import locked

    verified(root)
    locked(root)
    sources, cases = read(root / "sources.json"), read(root / "case-custody.json")
    packets = {}
    for key, case in cases.items():
        common = common_packet(sources[case["family"]]["source"]) | {"request": case["scenario"]}
        packets[f"direct.{key}"] = common | {"instructions": DIRECT}
        packets[f"map.{key}"] = common | {"instructions": MAP}
    create_stage(
        root,
        "case",
        packets,
        {},
        {
            "lock-receipt.json": file_hash(root / "lock-receipt.json"),
        },
    )


def main():
    from .r7_transfer_score import lock, score

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("freeze", "prepare", "launch", "seal", "lock", "score"),
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--workers", default=4, type=int, choices=range(1, 9))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args.root)
    elif args.action == "prepare":
        preparers = {
            "correction": prepare_correction,
            "review": prepare_review,
            "case": prepare_cases,
        }
        if args.stage not in preparers:
            parser.error("prepare requires correction, review or case")
        preparers[args.stage](args.root)
    elif args.action in ("launch", "seal"):
        if args.stage is None:
            parser.error("launch and seal require --stage")
        if args.action == "launch":
            launch(args.root, args.stage, args.workers)
        else:
            seal(args.root, args.stage)
    elif args.action == "lock":
        lock(args.root)
    else:
        if args.output is None:
            parser.error("score requires --output")
        outcome = score(args.root)
        write(args.output, outcome)
        print(outcome["fixed_totals"], flush=True)


if __name__ == "__main__":
    main()
