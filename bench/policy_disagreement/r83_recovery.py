"""Reissue only unresolved normative sentences from the R8 candidate lock."""

from __future__ import annotations

import argparse
import base64
import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r8_trial as r8
from . import r83_portfolio as portfolio
from .fresh_score import usage
from .r8_clauses import packet
from .r8_synthesis import enumerate_family
from .study import file_hash, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r83-targeted-sentence-recovery-v1"
PHASES = ("priority", "remaining", "sentence-correction")
PRIORITY = {"r6-incident-recovery", "r6-workroom-rotation"}


def code_hashes():
    return {path.name: file_hash(path) for path in (Path(__file__), Path(portfolio.__file__))}


def recovery_tasks(rows):
    tasks = {}
    for family, row in rows.items():
        for anchor, state in row["missing"].items():
            identity = f"{family}-{anchor.split(':', 1)[1].replace('.', '-')}"
            if state not in ("timeout", "invalid") or state != row["choices"][anchor]["status"]:
                raise ValueError("recovery inventory includes an ineligible sentence")
            tasks[identity] = {"family": family, "anchor": anchor, "failure": state}
    return tasks


def recovery_packet(source, task, previous):
    anchor = task["anchor"]
    value = packet(source, anchor.rsplit(".", 1)[0], focus=[anchor])
    value["original_failure"] = {"status": task["failure"]}
    if task["failure"] == "invalid":
        value["original_failure"]["diagnostic"] = previous[anchor]["error"]
    value["admitted_readings_for_context"] = {
        key: row["readings"][:1] for key, row in previous.items() if row["status"] == "interpreted"
    }
    value["instructions"] += (
        " Supply one sentence only. Admitted sibling readings are immutable. A reference to "
        "an existing grant still requires that grant. For an exception sentence without a grant, "
        "attach it to the exact source restriction it qualifies. Use another normative sentence "
        "as target, including a later sentence when it states the governing restriction."
    )
    return value


def freeze(root, parent, replay):
    _, catalog, rows = portfolio.archive(parent)
    if portfolio.policies(parent) != read(replay / "selection.json"):
        raise ValueError("prior portfolio replay does not match the R8 archive")
    tasks = recovery_tasks(rows)
    root.mkdir(mode=0o700)
    write(root / "tasks.json", tasks)
    slots = {
        "priority": sorted(
            f"clause.{key}" for key, row in tasks.items() if row["family"] in PRIORITY
        ),
        "remaining": sorted(
            f"clause.{key}" for key, row in tasks.items() if row["family"] not in PRIORITY
        ),
        "sentence-correction": sorted(f"clause.{key}" for key in tasks),
    }
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "code": code_hashes(),
            "slots": slots,
            "parent": str(parent.resolve()),
            "parent_sha256": file_hash(parent / "candidate-lock.json"),
            "replay": str(replay.resolve()),
            "replay_sha256": {
                name: file_hash(replay / name) for name in ("selection.json", "score.json")
            },
            "tasks_sha256": file_hash(root / "tasks.json"),
            "settings": r8.r7.SETTINGS,
            "binary_sha256": file_hash(r8.r7.BINARY),
            "selection": "retain all prior readings and original selection for untouched families; "
            "first executable combination by the original R8 ranking for recovered families",
            "budget": "one session per missing sentence and one diagnostic correction for a newly "
            "captured invalid submission; no second attempt for a transport failure",
        },
    )
    prepare_batch(root, "priority", catalog, rows)


def verified(root, *, binary=False):
    receipt = read(root / "freeze.json")
    if (
        receipt["protocol"] != PROTOCOL
        or receipt["code"] != code_hashes()
        or receipt["settings"] != r8.r7.SETTINGS
        or receipt["tasks_sha256"] != file_hash(root / "tasks.json")
    ):
        raise ValueError("recovery code, settings or tasks changed")
    parent, replay = Path(receipt["parent"]), Path(receipt["replay"])
    if receipt["parent_sha256"] != file_hash(parent / "candidate-lock.json") or any(
        file_hash(replay / name) != sha for name, sha in receipt["replay_sha256"].items()
    ):
        raise ValueError("recovery inputs changed")
    if binary and receipt["binary_sha256"] != file_hash(r8.r7.BINARY):
        raise ValueError("native launcher changed")
    return receipt, parent


def prepare_batch(root, phase, catalog, rows):
    receipt, _ = verified(root)
    tasks = read(root / "tasks.json")
    parents = {"freeze.json": file_hash(root / "freeze.json")}
    if phase == "remaining":
        r8.seal_rows(root, "priority", existing=True)
        parents["priority/sealed.json"] = file_hash(root / "priority/sealed.json")
    packets = {}
    for slot in receipt["slots"][phase]:
        task = tasks[slot.split(".", 1)[1]]
        family = task["family"]
        packets[slot] = recovery_packet(catalog[family]["source"], task, rows[family]["choices"])
    r8.r7.create_stage(root, phase, packets, {}, parents)


def prepare_remaining(root):
    _, parent = verified(root)
    _, catalog, rows = portfolio.archive(parent)
    prepare_batch(root, "remaining", catalog, rows)


def launch(root, phase, workers):
    verified(root, binary=True)
    stage = root / phase
    registered = r8.r7.registered(root, phase)
    runner = r8.r7.transport()
    with (stage / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("targeted recovery phase already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, r8.r7.BINARY, job), registered["jobs"]))


def seal(root, phase):
    verified(root)
    with (root / phase / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r8.seal_rows(root, phase)


def prepare_correction(root):
    _, parent = verified(root)
    _, catalog, rows = portfolio.archive(parent)
    tasks = read(root / "tasks.json")
    first = {}
    for phase in PHASES[:2]:
        first.update(r8.seal_rows(root, phase, existing=True))
    packets, blocked = {}, {}
    for slot, row in first.items():
        task = tasks[slot.split(".", 1)[1]]
        family, anchor = task["family"], task["anchor"]
        admission = row["admission"]
        result = admission["sentences"][anchor]
        if result["status"] != "invalid":
            blocked[slot] = "no_new_captured_invalid_sentence"
            continue
        template = recovery_packet(catalog[family]["source"], task, rows[family]["choices"])
        capture = admission["capture"]
        packets[slot] = template | {
            "correction": {
                "response_sha256": capture["sha256"],
                "validation_error": result["error"],
                "response": base64.b64decode(capture["raw_b64"]).decode("utf-8", errors="replace"),
            },
            "instructions": template["instructions"] + " Correct this one validation issue once.",
        }
    r8.r7.create_stage(
        root,
        PHASES[2],
        packets,
        blocked,
        {f"{phase}/sealed.json": file_hash(root / phase / "sealed.json") for phase in PHASES[:2]},
    )


def merge_recovered(original, updates):
    if set(updates) - set(original["missing"]) or any(
        original["choices"][key]["status"] == "interpreted" for key in updates
    ):
        raise ValueError("recovery tried to replace an admitted sentence")
    return original["choices"] | updates


def reconstruct(root):
    _, parent = verified(root)
    _, catalog, original = portfolio.archive(parent)
    stages = {phase: r8.seal_rows(root, phase, existing=True) for phase in PHASES}
    sessions = r8.r7.ensure_independent(stages.values())
    tasks = read(root / "tasks.json")
    first = stages[PHASES[0]] | stages[PHASES[1]]
    changes = {family: {} for family in catalog}
    outcomes = {}
    for identity, task in tasks.items():
        slot = f"clause.{identity}"
        family, anchor = task["family"], task["anchor"]
        attempt = first[slot]["admission"]["sentences"][anchor]
        corrected = stages[PHASES[2]][slot].get("admission", {}).get("sentences")
        if corrected is not None and attempt["status"] != "invalid":
            raise ValueError("diagnostic correction has an ineligible first result")
        final = attempt if corrected is None else corrected[anchor]
        changes[family][anchor] = final
        outcomes[identity] = task | {
            "first": attempt["status"],
            "correction": None if corrected is None else corrected[anchor]["status"],
            "final": final["status"],
        }
    domain = cedar_domain()
    rows = {
        key: enumerate_family(info["source"], merge_recovered(original[key], changes[key]), domain)
        if changes[key]
        else original[key]
        for key, info in catalog.items()
    }
    return rows, {
        "sessions": sessions,
        "outcomes": outcomes,
        "counts": dict(Counter(item["final"] for item in outcomes.values())),
        "cost": {phase: usage(stage.values()) for phase, stage in stages.items()}
        | {"total": usage(row for stage in stages.values() for row in stage.values())},
    }


def lock(root):
    rows, audit = reconstruct(root)
    write(root / "candidates.json", rows)
    write(root / "audit.json", audit)
    write(
        root / "candidate-lock.json",
        {
            name: file_hash(root / name)
            for name in (
                "freeze.json",
                "candidates.json",
                "audit.json",
                *(f"{phase}/sealed.json" for phase in PHASES),
            )
        },
    )
    print(
        "sentence recovery",
        audit["counts"],
        "complete policies",
        sum(bool(row["candidates"]) for row in rows.values()),
        flush=True,
    )


def recovered(root):
    _, parent = verified(root)
    lock = read(root / "candidate-lock.json")
    required = {
        "freeze.json",
        "candidates.json",
        "audit.json",
        *(f"{phase}/sealed.json" for phase in PHASES),
    }
    if lock.keys() != required or any(file_hash(root / name) != sha for name, sha in lock.items()):
        raise ValueError("recovered candidates differ from their lock")
    return parent, read(root / "candidates.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("freeze", "remaining", "launch", "seal", "correction", "lock", "score")
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--portfolio", type=Path)
    parser.add_argument("--stage", choices=PHASES)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        if args.archive is None or args.portfolio is None:
            parser.error("freeze requires --archive and --portfolio")
        freeze(args.root, args.archive, args.portfolio)
    elif args.action == "remaining":
        prepare_remaining(args.root)
    elif args.action == "correction":
        prepare_correction(args.root)
    elif args.action == "lock":
        lock(args.root)
    elif args.action == "score":
        if args.output is None:
            parser.error("score requires --output")
        parent, rows = recovered(args.root)
        result = portfolio.score(parent, portfolio.policies(parent, {"recovered": rows}))
        write(args.output, result)
    else:
        if args.stage is None:
            parser.error("launch and seal require --stage")
        if args.action == "launch":
            launch(args.root, args.stage, args.workers)
        else:
            seal(args.root, args.stage)


if __name__ == "__main__":
    main()
