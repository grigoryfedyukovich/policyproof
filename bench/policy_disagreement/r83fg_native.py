"""Register and seal bounded, host-bound Luna packets for the R8.3f–g studies."""

from __future__ import annotations

import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r7_transfer as native
from .review_trial import TRANSPORT
from .study import digest, file_hash, read, stable, write

PHASE = "sessions"


def fingerprint(files):
    return {str(Path(file).resolve()): file_hash(Path(file)) for file in files}


def register(root, kind, packets, parent_files, modules):
    root.mkdir(mode=0o700)
    slots = sorted(f"{kind}.{key}" for key in packets)
    write(
        root / "freeze.json",
        {
            "kind": kind,
            "inputs": fingerprint(parent_files),
            "code": fingerprint([*modules, __file__, TRANSPORT]),
            "settings": native.SETTINGS,
            "binary_sha256": file_hash(native.BINARY),
            "slots": {PHASE: slots},
            "attempts": 1,
        },
    )
    stage = root / PHASE
    (stage / "jobs").mkdir(parents=True, mode=0o700)
    (stage / f"{kind}-inbox").mkdir(mode=0o700)
    jobs = []
    for slot, payload in sorted(packets.items()):
        raw = stable(payload)
        packet_hash = digest(raw)
        identity = digest(stable([kind, slot, packet_hash]))
        folder = stage / "jobs" / identity
        folder.mkdir(mode=0o700)
        (folder / "packet.json").write_bytes(raw)
        (folder / "prompt.txt").write_bytes(raw)
        jobs.append(
            {
                "job_id": identity,
                "task": slot,
                "slot_name": f"{identity}.json",
                "arm": kind,
                "author": None,
                "packet_sha256": packet_hash,
                "prompt_sha256": packet_hash,
            }
        )
    write(
        stage / "registration.json",
        {
            "jobs": jobs,
            "blocked": {},
            "parents": {"freeze.json": file_hash(root / "freeze.json")},
        },
    )
    write(
        root / "registration-lock.json",
        {
            "sha256": file_hash(stage / "registration.json"),
        },
    )
    print(kind, "registered", len(jobs), flush=True)


def verified(root, *, binary=False):
    freeze = read(root / "freeze.json")
    if (
        freeze["settings"] != native.SETTINGS
        or freeze["inputs"] != fingerprint(freeze["inputs"])
        or freeze["code"] != fingerprint(freeze["code"])
        or read(root / "registration-lock.json")["sha256"]
        != file_hash(root / PHASE / "registration.json")
    ):
        raise ValueError("native study inputs, code or registration changed")
    if binary and freeze["binary_sha256"] != file_hash(native.BINARY):
        raise ValueError("native Luna executable changed")
    return freeze, native.registered(root, PHASE)["jobs"]


def launch(root, workers):
    _, jobs = verified(root, binary=True)
    stage = root / PHASE
    runner = native.transport()
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("native batch is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, native.BINARY, job), jobs))


def rows(root, decode):
    _, jobs = verified(root)
    stage = root / PHASE
    records = {}
    for job in jobs:
        folder = stage / "jobs" / job["job_id"]
        terminal = read(folder / "terminal.json")
        record = {
            "status": terminal["status"],
            "terminal": terminal,
            "artifacts": native.captures(terminal, folder),
            "packet_sha256": job["packet_sha256"],
        }
        if terminal["status"] == "captured":
            try:
                record.update(
                    decode(
                        (folder / "first-message.bin").read_bytes(), read(folder / "packet.json")
                    )
                )
            except (ValueError, RecursionError) as error:
                record.update(status="invalid", error=str(error))
        records[job["task"]] = record
    native.ensure_independent([records])
    return {"slots": records, "registration_sha256": file_hash(stage / "registration.json")}


def seal(root, decode):
    stage = root / PHASE
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = rows(root, decode)
        write(stage / "sealed.json", receipt)
    print("sealed", dict(Counter(row["status"] for row in receipt["slots"].values())), flush=True)


def sealed(root, decode):
    receipt = rows(root, decode)
    if receipt != read(root / PHASE / "sealed.json"):
        raise ValueError("sealed responses do not match native captures")
    return receipt["slots"]
