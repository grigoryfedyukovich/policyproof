"""Capture and replay the frozen R8.8c trial without opening Cedar references."""

from __future__ import annotations

import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from app.verifier import cedar as cedar_verifier

from . import r7_transfer as native
from . import r84_panel as panel
from . import r85_source_checks as original
from . import r86_run, r86_transport, r87_trial
from . import r88_replay as replay
from . import r88c_trial as trial
from .authoring import parse_json, recover_json
from .r83fg_native import fingerprint
from .study import digest, file_hash, read, stable, write

AUTHORS = tuple(f"author-{name}" for name in r87_trial.MODELS)
READERS = ("reader-1", "reader-2")
NARRATIVES = {
    "mapping": "mapping-retry",
    **{f"direct-{name}": f"direct-retry-{name}" for name in r87_trial.MODELS},
}


def keep(path, value, *, save):
    """Seal an artifact atomically or verify its exact bytes on replay."""
    raw = stable(value)
    if not save or path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"sealed artifact differs on replay: {path.name}")
        return
    with NamedTemporaryFile(prefix=".seal-", dir=path.parent, delete=False) as stream:
        scratch = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            scratch.replace(path)
        finally:
            scratch.unlink(missing_ok=True)


def publish_native_record(path, record):
    # The transport uses this writer for the pre-dispatch claim and the terminal record.
    # Publish each record whole so resumption never encounters partially written JSON.
    keep(path, record, save=True)


def execution_lock(root, *, save=False):
    manifest = trial.registered(root)
    keep(
        root / "execution-lock.json",
        {
            "protocol": trial.PROTOCOL,
            "trial_freeze_sha256": file_hash(root / "freeze.json"),
            "prompt_lock_sha256": manifest["prompt_lock_sha256"],
            "implementation": fingerprint(
                [
                    __file__,
                    Path(__file__).with_name("r88c_score.py"),
                    Path(__file__).with_name("fresh_score.py"),
                    cedar_verifier.__file__,
                ]
            ),
        },
        save=save,
    )
    return Path(manifest["panel"])


def phase_model(stage):
    return r87_trial.MODELS["sol"] if stage.endswith("-sol") else native.SETTINGS["model"]


def decode_reader(raw, packet):
    reply = parse_json(recover_json(raw)[0])
    replay.source_readings({"reader": {"policy": reply}}, {"policy": packet["source"]})
    return {"status": "accepted", "reading": reply}


def decoder(stage):
    if stage in AUTHORS:
        return original.admit
    if stage in READERS:
        return decode_reader
    return r86_run.DECODE[stage] if stage.startswith("mapping") else r86_run.DECODE["direct"]


def batch_path(root, stage):
    return root / "batches" / stage


def receipt(root, stage):
    return batch_path(root, stage) / "sealed.json"


def registration(root, stage, packets, parents):
    locked = read(root / "prompt-lock.json")[stage]
    launcher = native.transport().LAUNCHER.replace(
        "8192 tokens", f"{native.SETTINGS['output_tokens']} tokens"
    )
    prepared = {}
    for key, packet in sorted(packets.items()):
        author = packet["author"] if stage in AUTHORS else None
        raw = stable(packet)
        packet_sha = digest(raw)
        prefix = launcher.format(digest=packet_sha, author=author).encode() if author else b""
        prompt = prefix + raw
        binding = {"packet_sha256": packet_sha, "prompt_sha256": digest(prompt)}
        if locked.get(key) != binding:
            raise ValueError(f"{stage} packet or prompt differs from its frozen binding")
        job_id = digest(stable([trial.PROTOCOL, stage, key, packet_sha]))
        prepared[key] = (
            {
                "job_id": job_id,
                "arm": stage,
                "task": key,
                "slot_name": f"{job_id}.json",
                "author": author,
                **binding,
            },
            raw,
            prompt,
        )
    record = {
        "stage": stage,
        "settings": native.SETTINGS | {"model": phase_model(stage)},
        "attempts_per_slot": 1,
        "parents": {
            str(path.relative_to(root)): file_hash(path)
            for path in (root / "execution-lock.json", *parents)
        },
        "jobs": [job for job, _, _ in prepared.values()],
    }
    return record, prepared


def install_batch(target, record, prepared):
    target.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".register-", dir=target.parent) as scratch:
        staged = Path(scratch) / "batch"
        staged.mkdir(mode=0o700)
        (staged / "jobs").mkdir()
        (staged / f"{record['stage']}-inbox").mkdir()
        for job, raw, prompt in prepared.values():
            folder = staged / "jobs" / job["job_id"]
            folder.mkdir()
            (folder / "packet.json").write_bytes(raw)
            (folder / "prompt.txt").write_bytes(prompt)
        write(staged / "registration.json", record)
        staged.rename(target)


def evidence(folder, job, model, decode):
    terminal = read(folder / "terminal.json")
    names = (
        "claim.json",
        "terminal.json",
        "first-message.bin",
        "events.jsonl",
        "stderr.log",
        "journal.jsonl",
    )
    artifacts = {name: file_hash(folder / name) for name in names if (folder / name).is_file()}
    reported = dict(terminal)
    if terminal["status"] == "interrupted" and "events.jsonl" in artifacts:
        # Account for a completed turn followed by an interruption without admitting its reply.
        raw = (folder / "events.jsonl").read_bytes()
        stream = raw if raw.endswith(b"\n") else raw.rpartition(b"\n")[0]
        try:
            events = native.transport().native_events(stream)
        except ValueError:
            events = []
        reported["sessions"] = [
            item["thread_id"] for item in events if item.get("type") == "thread.started"
        ]
        turns = [item["usage"] for item in events if item.get("type") == "turn.completed"]
        reported["usage"] = turns[0] if len(turns) == 1 else {}
    row = {
        "status": terminal["status"],
        "terminal": reported,
        "artifacts": artifacts,
        "packet_sha256": job["packet_sha256"],
    }
    if terminal["status"] == "captured":
        output_tokens = terminal.get("usage", {}).get("output_tokens")
        if (
            terminal["observed"] != {"model": model, "effort": native.SETTINGS["effort"]}
            or len(terminal.get("sessions", [])) != 1
            or terminal["response_sha256"] != artifacts.get("first-message.bin")
            or type(output_tokens) is not int
            or not 0 <= output_tokens <= native.SETTINGS["output_tokens"]
        ):
            raise ValueError("captured reply lacks its registered settings, bytes or usage")
        try:
            row.update(
                decode((folder / "first-message.bin").read_bytes(), read(folder / "packet.json"))
            )
        except (ValueError, RecursionError) as error:
            row.update(status="invalid", error=str(error))
    return row


def batch(root, stage, packets, parents, *, workers=None):
    target = batch_path(root, stage)
    live = workers is not None
    expected, prepared = registration(root, stage, packets, parents)
    if live and not target.exists():
        install_batch(target, expected, prepared)
    keep(target / "registration.json", expected, save=False)
    jobs = expected["jobs"]
    for job in jobs:
        folder = target / "jobs" / job["job_id"]
        if any(
            file_hash(folder / name) != job[key]
            for name, key in (("packet.json", "packet_sha256"), ("prompt.txt", "prompt_sha256"))
        ):
            raise ValueError(f"{stage} registered packet or prompt changed")
    sealed = receipt(root, stage)
    if live and not sealed.exists() and jobs:
        runner = r86_transport.transport()
        runner.MODEL = phase_model(stage)
        runner.write = publish_native_record
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(target, native.BINARY, job), jobs))
    decode = decoder(stage)
    rows = {
        job["task"]: evidence(target / "jobs" / job["job_id"], job, phase_model(stage), decode)
        for job in jobs
    }
    native.ensure_independent([rows])
    keep(
        sealed,
        {"registration_sha256": file_hash(target / "registration.json"), "slots": rows},
        save=live,
    )
    return rows


def source_phase(root, panel_path, *, workers=None):
    live = workers is not None
    (sources,) = panel.read_panel(panel_path)
    packets = r86_run.author_packets(sources)
    stages = {stage: batch(root, stage, packets, (), workers=workers) for stage in AUTHORS}
    native.ensure_independent(stages.values())
    author_lock = root / "author-lock.json"
    keep(author_lock, {stage: file_hash(receipt(root, stage)) for stage in AUTHORS}, save=live)
    review_keys = {
        key for rows in stages.values() for key, row in rows.items() if trial.reviewable(row)
    }
    review_packets = {key: trial.source_packet(sources[key]["source"]) for key in review_keys}
    for stage in READERS:
        stages[stage] = batch(root, stage, review_packets, (author_lock,), workers=workers)
    native.ensure_independent(stages.values())
    paired = {}
    for stage in AUTHORS:
        folder = batch_path(root, stage)
        jobs = {job["task"]: job for job in read(folder / "registration.json")["jobs"]}
        paired[stage] = {}
        for key, row in stages[stage].items():
            readers = {
                reviewer: stages[stage_name][key]["reading"]
                for reviewer, stage_name in zip(replay.REVIEWERS, READERS, strict=True)
                if stages[stage_name].get(key, {}).get("status") == "accepted"
            }
            old = {
                k: v for k, v in row.items() if k not in ("terminal", "artifacts", "packet_sha256")
            }
            if trial.reviewable(row) and readers.keys() == set(replay.REVIEWERS):
                raw = (folder / "jobs" / jobs[key]["job_id"] / "first-message.bin").read_bytes()
                result = trial.paired_admission(raw, packets[key], readers)
                if result["original"] != old:
                    raise ValueError("paired admission changed the frozen baseline")
            else:
                result = {"original": old, "revised": old, "source_audit": None}
            paired[stage][key] = result
    keep(root / "policies.json", paired, save=live)
    keep(
        root / "policy-lock.json",
        {
            "authors_sha256": file_hash(author_lock),
            "reader_seals": {stage: file_hash(receipt(root, stage)) for stage in READERS},
            "policies_sha256": file_hash(root / "policies.json"),
        },
        save=live,
    )
    return paired, stages


def narrative_phase(root, panel_path, policies, *, workers=None):
    live = workers is not None
    sources, requests = panel.read_panel(panel_path, narratives=True)
    packets = r86_run.narrative_packets(sources, requests)
    mapped_families = {
        family
        for author in policies.values()
        for family, pair in author.items()
        if any(pair[gate]["status"] == "accepted" for gate in ("original", "revised"))
    }
    rows = {}
    for first, retry in NARRATIVES.items():
        primary = packets["mapping"] if first == "mapping" else packets["direct"]
        retry_pool = packets["mapping-retry"] if first == "mapping" else packets["direct-retry"]
        if first == "mapping":
            primary = {
                key: packet
                for key, packet in primary.items()
                if key.split("/", 1)[0] in mapped_families
            }
        rows[first] = batch(root, first, primary, (root / "policy-lock.json",), workers=workers)
        followup = {key: retry_pool[key] for key in r86_run.retry_keys(rows[first])}
        rows[retry] = batch(root, retry, followup, (receipt(root, first),), workers=workers)
    keep(
        root / "narrative-lock.json",
        {stage: file_hash(receipt(root, stage)) for stage in rows},
        save=live,
    )
    return rows


def sealed(root):
    panel_path = execution_lock(root)
    policies, stages = source_phase(root, panel_path)
    stages.update(narrative_phase(root, panel_path, policies))
    native.ensure_independent(stages.values())
    return panel_path, policies, stages


def run(root, phase, workers):
    with (root / "execution.guard").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        panel_path = execution_lock(root, save=True)
        if phase == "prepare":
            return
        policies, stages = source_phase(root, panel_path, workers=workers)
        if phase == "run":
            stages.update(narrative_phase(root, panel_path, policies, workers=workers))
        native.ensure_independent(stages.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "source", "run", "verify"))
    parser.add_argument("study", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=8)
    args = parser.parse_args()
    if args.action == "verify":
        _, _, stages = sealed(args.study)
        for stage, rows in stages.items():
            print(stage, len(rows))
    else:
        run(args.study, args.action, args.workers)


if __name__ == "__main__":
    main()
