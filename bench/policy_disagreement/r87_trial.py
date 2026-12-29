"""Register and capture matched, source-only Luna and Sol policy authors."""

from __future__ import annotations

import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r7_transfer as native
from . import r83fg_native as batches
from . import r84_panel as panel
from . import r85_source_checks as checks
from . import r86_run as original
from . import r86_transport as transport
from .r84_run import add
from .review_trial import TRANSPORT
from .study import file_hash, read, write

VERSION = "policyproof-r87-matched-authors-v1"
MODELS = {"luna": "gpt-6-luna", "sol": "gpt-6-sol"}
PHASE = batches.PHASE


def code():
    files = (
        "r87_trial",
        "r87_score",
        "r87_audit",
        "r86_run",
        "r86_transport",
        "r85_source_checks",
        "r85_composed",
        "r85_context_replay",
        "r8_clauses",
        "r7_transfer",
        "r83fg_native",
        "authoring",
        "study",
    )
    return batches.fingerprint(
        [TRANSPORT, *(Path(__file__).with_name(f"{name}.py") for name in files)]
    )


def settings():
    return {
        "models": MODELS,
        "author_settings": {key: value for key, value in native.SETTINGS.items() if key != "model"},
        "families": 32,
        "maximum_first_attempts": 64,
        "maximum_admissible_output_tokens": 64 * native.SETTINGS["output_tokens"],
        "new_mapping_direct_reader_slots": 0,
        "policy_input": "exact R8.6 source packets and author envelopes",
        "old_fallbacks": "preserve all 32 archived direct fallback decisions",
        "primary_development_endpoints": [
            "standalone checked narrative correctness",
            "exact Cedar truth tables",
        ],
        "ensemble_rule": "preserve the original on agreement or unavailable challenger, otherwise use saved direct",
    }


def freeze(root, archive, audit_path):
    old_root = archive / "study"
    predecessor = original.registered(old_root, binary=True)
    evidence = read(audit_path)
    if (
        evidence["protocol"] != "policyproof-r87-offline-audit-v1"
        or evidence["r86_score_sha256"] != file_hash(archive / "score.json")
        or evidence["r86_study_freeze_sha256"] != file_hash(old_root / "freeze.json")
        or evidence["r86_policy_lock_sha256"] != file_hash(old_root / "policy-lock.json")
        or evidence["r86_narrative_lock_sha256"] != file_hash(old_root / "narrative-lock.json")
        or len(evidence["errors"]) != 16
    ):
        raise ValueError("the R8.7 audit does not bind to the sealed R8.6 run")
    (sources,) = panel.read_panel(Path(predecessor["panel"]))
    packets = original.author_packets(sources)
    prompts = original.packet_index("author", packets)
    if len(packets) != 32 or prompts != read(old_root / "prompt-lock.json")["author"]:
        raise ValueError("challengers must receive the exact R8.6 author prompts")
    root.mkdir(mode=0o700)
    write(root / "prompt-lock.json", prompts)
    write(
        root / "freeze.json",
        {
            "protocol": VERSION,
            "settings": settings(),
            "code": code(),
            "binary_sha256": file_hash(native.BINARY),
            "prompt_lock_sha256": file_hash(root / "prompt-lock.json"),
            "archive": str(archive.resolve()),
            "audit": str(audit_path.resolve()),
            "panel": predecessor["panel"],
            "parents": batches.fingerprint(
                [
                    old_root / "freeze.json",
                    old_root / "prompt-lock.json",
                    old_root / "policy-lock.json",
                    old_root / "narrative-lock.json",
                    archive / "score.json",
                    audit_path,
                    Path(predecessor["panel"]) / "freeze.json",
                ]
            ),
        },
    )
    for arm in MODELS:
        folder = root / arm
        folder.mkdir(mode=0o700)
        slots = {f"author.{key}": packet for key, packet in packets.items()}
        write(
            folder / "freeze.json",
            {
                "slots": {PHASE: sorted(slots)},
                "settings": native.SETTINGS | {"model": MODELS[arm]},
            },
        )
        native.create_stage(
            folder, PHASE, slots, {}, {"freeze.json": file_hash(folder / "freeze.json")}
        )
    write(
        root / "registration-lock.json",
        {
            name: file_hash(root / name)
            for arm in MODELS
            for name in (f"{arm}/freeze.json", f"{arm}/{PHASE}/registration.json")
        },
    )


def registered(root, *, binary=False):
    record = read(root / "freeze.json")
    if (
        record["protocol"] != VERSION
        or record["settings"] != settings()
        or record["code"] != code()
        or record["prompt_lock_sha256"] != file_hash(root / "prompt-lock.json")
        or record["parents"] != batches.fingerprint(record["parents"])
        or (binary and record["binary_sha256"] != file_hash(native.BINARY))
    ):
        raise ValueError("the R8.7 frozen author comparison changed")
    if read(root / "registration-lock.json") != {
        name: file_hash(root / name)
        for arm in MODELS
        for name in (f"{arm}/freeze.json", f"{arm}/{PHASE}/registration.json")
    }:
        raise ValueError("an author registration differs from its lock")
    prompts = read(root / "prompt-lock.json")
    registrations = {}
    for arm, model in MODELS.items():
        folder = root / arm
        if read(folder / "freeze.json")["settings"] != native.SETTINGS | {"model": model}:
            raise ValueError("registered author settings changed")
        jobs = native.registered(folder, PHASE)["jobs"]
        if prompts != {
            job["task"]: {key: job[key] for key in ("packet_sha256", "prompt_sha256")}
            for job in jobs
        }:
            raise ValueError("the two arms must use the frozen prompts")
        registrations[arm] = jobs
    return record, registrations


def rows(root, arm, jobs):
    model = MODELS[arm]
    results = {}
    for job in jobs:
        folder = root / arm / PHASE / "jobs" / job["job_id"]
        terminal = read(folder / "terminal.json")
        files = (
            "terminal.json",
            "first-message.bin",
            "events.jsonl",
            "stderr.log",
            "journal.jsonl",
        )
        artifacts = {name: file_hash(folder / name) for name in files if (folder / name).is_file()}
        row = {"status": terminal["status"], "terminal": terminal, "artifacts": artifacts}
        if terminal["status"] == "captured":
            if (
                terminal["observed"] != {"model": model, "effort": native.SETTINGS["effort"]}
                or len(terminal.get("sessions", [])) != 1
                or terminal["response_sha256"] != artifacts.get("first-message.bin")
                or not 0 <= terminal["usage"]["output_tokens"] <= native.SETTINGS["output_tokens"]
            ):
                raise ValueError(
                    "captured reply lacks its registered model, settings or output evidence"
                )
            try:
                row.update(
                    checks.admit(
                        (folder / "first-message.bin").read_bytes(), read(folder / "packet.json")
                    )
                )
            except (ValueError, RecursionError) as error:
                row.update(status="invalid", error=str(error))
        results[job["task"]] = row
    native.ensure_independent([results])
    return results


def launch_arm(root, arm, jobs, workers):
    stage = root / arm / PHASE
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            return
        runner = transport.transport()
        runner.MODEL = MODELS[arm]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, native.BINARY, job), jobs))
        write(stage / "sealed.json", rows(root, arm, jobs))


def sealed(root):
    record, registrations = registered(root)
    locks = {arm: file_hash(root / arm / PHASE / "sealed.json") for arm in MODELS}
    if read(root / "author-lock.json") != locks:
        raise ValueError("both author arms must seal before scoring")
    captures = {}
    for arm, jobs in registrations.items():
        captures[arm] = rows(root, arm, jobs)
        if captures[arm] != read(root / arm / PHASE / "sealed.json"):
            raise ValueError("sealed author replies changed")
    native.ensure_independent(captures.values())
    return record, captures


def live(root, workers_per_arm):
    _, registrations = registered(root, binary=True)
    with ThreadPoolExecutor(max_workers=len(MODELS)) as pool:
        tasks = [
            pool.submit(launch_arm, root, arm, jobs, workers_per_arm)
            for arm, jobs in registrations.items()
        ]
        for task in tasks:
            task.result()
    add(
        root / "author-lock.json",
        {arm: file_hash(root / arm / PHASE / "sealed.json") for arm in MODELS},
    )
    sealed(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prepare = commands.add_parser("freeze")
    prepare.add_argument("root", type=Path)
    prepare.add_argument("archive", type=Path)
    prepare.add_argument("audit", type=Path)
    dispatch = commands.add_parser("live")
    dispatch.add_argument("root", type=Path)
    dispatch.add_argument("--workers-per-arm", type=int, choices=range(1, 7), default=4)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args.root, args.archive, args.audit)
    else:
        live(args.root, args.workers_per_arm)


if __name__ == "__main__":
    main()
