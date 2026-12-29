"""Attest native R8.6 replies while preserving network fallback notices."""

from __future__ import annotations

import fcntl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from . import r7_transfer as native
from . import r83fg_native as batches
from .review_trial import TRANSPORT
from .study import digest, file_hash, write

PHASE = batches.PHASE
NOTICE = "Falling back from WebSockets to HTTPS transport."


def filter_notices(runner, raw):
    try:
        events = runner.native_events(raw)
    except ValueError:
        return raw, 0
    lines = [line for line in raw.splitlines() if line.strip()]
    retained = []
    for line, event in zip(lines, events, strict=True):
        if isinstance(event, dict) and event.get("type") == "item.completed":
            item = event.get("item", {})
            if (
                isinstance(item, dict)
                and item.get("type") == "error"
                and isinstance(item.get("message"), str)
                and item["message"].startswith(NOTICE)
            ):
                continue
        retained.append(line)
    removed = len(lines) - len(retained)
    return (b"\n".join(retained) + b"\n", removed) if removed else (raw, 0)


def transport():
    runner = native.transport()
    original = runner.inspect

    def inspect(job, folder, terminal):
        raw = (folder / "events.jsonl").read_bytes()
        cleaned, count = filter_notices(runner, raw)
        if not count:
            return original(job, folder, terminal)
        terminal["transport_notices"] = count
        terminal["attested_events_sha256"] = digest(cleaned)
        with TemporaryDirectory(prefix="policyproof-r86-attestation-") as scratch:
            work = Path(scratch)
            (work / "events.jsonl").write_bytes(cleaned)
            status = original(job, work, terminal)
            for artifact in ("first-message.bin", "journal.jsonl"):
                path = work / artifact
                if path.is_file():
                    runner.save(folder / artifact, path.read_bytes())
        return status

    runner.inspect = inspect
    return runner


def author_id(kind, key):
    return "transfer-" + digest(f"{native.PROTOCOL}/{PHASE}/{kind}.{key}".encode())[:20]


def register(root, kind, packets, parents, modules, *, bound=False):
    if not bound:
        batches.register(root, kind, packets, parents, [*modules, __file__])
        return
    root.mkdir(mode=0o700)
    slots = {f"{kind}.{key}": packet for key, packet in packets.items()}
    write(
        root / "freeze.json",
        {
            "kind": kind,
            "inputs": batches.fingerprint(parents),
            "code": batches.fingerprint([*modules, __file__, batches.__file__, TRANSPORT]),
            "settings": native.SETTINGS,
            "binary_sha256": file_hash(native.BINARY),
            "slots": {PHASE: sorted(slots)},
            "attempts": 1,
        },
    )
    native.create_stage(root, PHASE, slots, {}, {"freeze.json": file_hash(root / "freeze.json")})
    write(
        root / "registration-lock.json", {"sha256": file_hash(root / PHASE / "registration.json")}
    )


def launch(root, workers):
    _, jobs = batches.verified(root, binary=True)
    stage = root / PHASE
    runner = transport()
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("native batch is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, native.BINARY, job), jobs))
