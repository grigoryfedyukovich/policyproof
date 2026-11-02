"""Protected offline task packs with recoverable, immutable first receipts."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

import direct_measurement as journal
from app.translation.decision import fingerprint


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_state(path, value):
    path = Path(path)
    temp = path.with_suffix(".next.json")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def create_pack(out, archive, *, protocol, method_id, stage, frames, guide, message):
    if message.count("\n") != 1 or not message.endswith("\n"):
        raise ValueError("Pack msg.txt must be one line")
    tasks = {}
    members = {"TASK_GUIDE.md": guide.encode(), "msg.txt": message.encode()}
    for tid, value in sorted(frames.items()):
        frame, task = value
        journal.immutable(out / "requests" / (tid + ".json"), frame)
        tasks[tid] = {
            **task,
            "stage": stage,
            "status": "PENDING",
            "request_sha256": frame["request_sha256"],
        }
        members[f"tasks/{tid}/request.json"] = (out / "requests" / (tid + ".json")).read_bytes()
        members[f"tasks/{tid}/response.json"] = json.dumps(
            {
                "request_sha256": frame["request_sha256"],
                "provider": "",
                "model": "",
                "settings": "",
                "response": None,
            },
            indent=2,
        ).encode()
    manifest = {"protocol": protocol, "method_id": method_id, "stage": stage, "tasks": tasks}
    manifest["export_id"] = fingerprint({**manifest, "guide": guide, "message": message})
    members["manifest.json"] = json.dumps(manifest, indent=2).encode()
    registry = {
        "protocol": protocol,
        "method_id": method_id,
        "stage": stage,
        "task_ids": sorted(tasks),
        "members": sorted(members),
        "nonresponse_sha256": {
            n: hashlib.sha256(b).hexdigest()
            for n, b in members.items()
            if not n.endswith("/response.json")
        },
    }
    journal.immutable(out / "exports" / (manifest["export_id"] + ".json"), registry)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, blob in members.items():
            z.writestr(name, blob)
    return tasks, {
        "stage": stage,
        "export_id": manifest["export_id"],
        "task_ids": sorted(tasks),
        "registry_sha256": sha(out / "exports" / (manifest["export_id"] + ".json")),
    }


def inspect_archive(out, state, archive):
    """Validate every member and envelope before writing any intake evidence."""
    blob = archive.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    envelopes = []
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or sum(i.file_size for i in z.infolist()) > 200_000_000:
            raise ValueError("Duplicate members or oversized pack")
        manifest = journal.parse_json(z.read("manifest.json"))
        batches = {b["export_id"]: b for b in state["batches"]}
        if (
            manifest.get("protocol") != state["protocol"]
            or manifest.get("method_id") != state["method_id"]
            or manifest.get("export_id") not in batches
        ):
            raise ValueError("Unknown registered protocol/method/export")
        batch = batches[manifest["export_id"]]
        if not re.fullmatch(r"[a-f0-9]{64}", batch["export_id"]):
            raise ValueError("Invalid registered export identity")
        registry = journal.read(out / "exports" / (batch["export_id"] + ".json"))
        if set(names) != set(registry["members"]) or any(
            hashlib.sha256(z.read(n)).hexdigest() != h
            for n, h in registry["nonresponse_sha256"].items()
        ):
            raise ValueError("Protected pack membership/bytes changed")
        for tid in batch["task_ids"]:
            task = state["tasks"][tid]
            rb = z.read(f"tasks/{tid}/response.json")
            env = journal.parse_json(rb)
            if (
                not isinstance(env, dict)
                or set(env) != {"request_sha256", "provider", "model", "settings", "response"}
                or env["request_sha256"] != task["request_sha256"]
            ):
                raise ValueError("Changed response envelope/request binding")
            if env["response"] is None and all(
                env[k] == "" for k in ("provider", "model", "settings")
            ):
                continue
            if any(
                not isinstance(env[k], str) or not env[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("Actual self-reported metadata required")
            record = {
                "archive_sha256": digest,
                "response_member_sha256": hashlib.sha256(rb).hexdigest(),
                "envelope": env,
            }
            receipt_path = "receipts/" + tid + ".json"
            existing = out / receipt_path
            first = journal.read(existing) if existing.exists() else None
            if first is not None and first["envelope"] != env:
                raise ValueError("The first reply cannot be overwritten")
            if "receipt" in task:
                if task["receipt"] != receipt_path or first is None:
                    raise ValueError("First receipt changed or missing")
                continue
            if task["stage"] <= state["completed_stage"]:
                raise ValueError("This method stage is already frozen")
            envelopes.append((tid, receipt_path, record, first))
    return digest, blob, envelopes


def import_pack(out, state, archive):
    digest, blob, prepared = inspect_archive(out, state, archive)
    new = recovered = 0
    if prepared:
        raw = out / "returned" / (digest + ".zip")
        raw.parent.mkdir(exist_ok=True)
        if raw.exists() and raw.read_bytes() != blob:
            raise ValueError("Original archive identity changed")
        if not raw.exists():
            raw.write_bytes(blob)
        for tid, receipt_path, record, first in prepared:
            if first is None:
                journal.immutable(out / receipt_path, record)
                new += 1
            else:
                # An interruption may have installed a first receipt before the
                # atomic state commit. Recover its ORIGINAL archive/member hash.
                recovered += 1
            state["tasks"][tid].update(status="RETURNED", receipt=receipt_path)
        atomic_state(out / "state.json", state)
    return {
        "recorded_first_replies": new,
        "recovered_first_receipts": recovered,
        "archive_sha256": digest,
    }


def verify_receipts(out, state):
    archives = {}
    checked_protection = set()
    try:
        for tid, task in state["tasks"].items():
            if "receipt" not in task:
                if (out / "receipts" / (tid + ".json")).exists():
                    # Kept recoverable for import, never a silent retry slot.
                    continue
                if task["status"] != "PENDING":
                    raise ValueError("Task status differs from its missing first receipt")
                continue
            if task["receipt"] != "receipts/" + tid + ".json":
                raise ValueError("First receipt path changed")
            record = journal.read(out / task["receipt"])
            digest = record["archive_sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError("Invalid original archive identity")
            if digest not in archives:
                path = out / "returned" / (digest + ".zip")
                if sha(path) != digest:
                    raise ValueError("Original first archive changed")
                archives[digest] = zipfile.ZipFile(path)
            z = archives[digest]
            batch = next(b for b in state["batches"] if tid in b["task_ids"])
            protection_key = (digest, batch["export_id"])
            if protection_key not in checked_protection:
                registry = journal.read(out / "exports" / (batch["export_id"] + ".json"))
                if (
                    len(z.namelist()) != len(set(z.namelist()))
                    or set(z.namelist()) != set(registry["members"])
                    or any(
                        hashlib.sha256(z.read(n)).hexdigest() != h
                        for n, h in registry["nonresponse_sha256"].items()
                    )
                ):
                    raise ValueError("Original protected archive members changed")
                checked_protection.add(protection_key)
            rb = z.read(f"tasks/{tid}/response.json")
            env = record["envelope"]
            if (
                hashlib.sha256(rb).hexdigest() != record["response_member_sha256"]
                or journal.parse_json(rb) != env
                or env["request_sha256"] != task["request_sha256"]
                or journal.parse_json(z.read(f"tasks/{tid}/request.json"))
                != journal.read(out / "requests" / (tid + ".json"))
            ):
                raise ValueError("First envelope/request differs from its original archive")
            if task["status"] not in {"RETURNED", "PROCESSED"}:
                raise ValueError("Task status differs from its first receipt")
    finally:
        for z in archives.values():
            z.close()
