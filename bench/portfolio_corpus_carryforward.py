"""Export terminal proposal failures without admitting their replies as captures."""

from __future__ import annotations

import json
from pathlib import Path

from bench.portfolio_corpus_journal import REPLY_FOOTER, DispatchBlocked, parse_batch, verify_receipt
from bench.portfolio_corpus_transport import JournalTransport, NativeWindow
from bench.roadmap_full_inputs import canonical, digest, read


def failed_proposals(predecessor: Path) -> dict:
    raw_registration = (predecessor / "run.json").read_bytes()
    registration = json.loads(raw_registration)
    fingerprint = digest(canonical(registration))
    attempts = predecessor / "attempts"
    if not (predecessor / "STOP.json").is_file() or (attempts / ".active-dispatch.lock").exists():
        raise DispatchBlocked("failure carryforward requires a stopped predecessor with no outstanding claim")
    transport = JournalTransport(attempts, lambda: {}, lambda *_: None)
    batches = []
    for marker in sorted(attempts.glob("*/attempt.marker")):
        stage = marker.parent
        key = stage.name
        if not (stage / "seal.json").is_file():
            raise DispatchBlocked("failure carryforward requires sealed attempts")
        batch = read(predecessor / "queue" / (key + ".json"))
        role, wire = batch["role"], batch["wire"].encode()
        if digest(canonical([fingerprint, batch])) != key or not role.startswith("proposal/"):
            raise DispatchBlocked("predecessor proposal does not match its registration")
        capture = transport._restore(stage, role, wire)
        try:
            envelope = json.loads(capture.response)
        except (ValueError, UnicodeError):
            envelope = None
        slots = list(batch["members"])
        parsed = parse_batch(slots, envelope)
        if (not slots or any(item["status"] != "invalid_batch" for item in parsed["cases"])
                or parsed != read(stage / "parse.json")):
            raise DispatchBlocked("carryforward accepts only recorded, wholly invalid proposal batches")
        usage = read(stage / "usage.bin")
        batches.append({"batch_id": key, "role": role, "session_id": capture.session_id,
                        "observed_tokens": usage["observed_tokens"],
                        "seal_sha256": digest((stage / "seal.json").read_bytes()),
                        "request_sha256": [batch["request_sha256"][slot] for slot in slots]})
    if not batches:
        raise DispatchBlocked("predecessor has no sealed proposal failures")
    return {"schema": "policyproof-proposal-failures-v1", "predecessor_sha256": digest(raw_registration),
            "baseline_sha256": registration["baseline_sha256"],
            "evaluator_labels_sha256": registration["evaluator_labels_sha256"], "batches": batches}


def resume_batches(predecessor: Path) -> dict:
    """Carry sealed results and retire one completed, rejected delivery."""
    predecessor = predecessor.resolve()
    raw_registration = (predecessor / "run.json").read_bytes()
    config = json.loads(raw_registration)
    prior_sha = digest(raw_registration)
    fingerprint = digest(canonical(config))
    attempts = predecessor / "attempts"
    stop = read(predecessor / "STOP.json")
    active = Path((attempts / ".active-dispatch.lock").read_text())
    if (stop["state"] != "dispatch_stopped" or config["delivery_mode"] != "paired_chunks"
            or active.parent != attempts or (active / "seal.json").exists()):
        raise DispatchBlocked("resume export requires an unsealed, stopped paired delivery")
    records = []
    prior = config.get("resume_results")
    if prior is not None:
        records.extend(load_resume(predecessor, config))
    transport = JournalTransport(attempts, lambda: {}, lambda *_: None)
    for marker in sorted(attempts.glob("*/attempt.marker")):
        stage = marker.parent
        batch = read(predecessor / "queue" / (stage.name + ".json"))
        role = batch["role"]
        if digest(canonical([fingerprint, batch])) != stage.name:
            raise DispatchBlocked("resume export requires a pinned batch")
        wire = batch["wire"].encode()
        result = {"predecessor_sha256": prior_sha, "batch_id": stage.name, "role": role}
        if stage == active:
            result.update(_retire_delivery(predecessor, stage, wire, stop["reason"]))
            responses = {slot: None for slot in batch["members"]}
        else:
            capture = transport._restore(stage, role, wire)
            try:
                envelope = json.loads(capture.response)
            except ValueError:
                envelope = None
            parsed = parse_batch(list(batch["members"]), envelope)
            if parsed != read(stage / "parse.json"):
                raise DispatchBlocked("sealed predecessor parse no longer reproduces")
            responses = {row["id"]: (row.get("row") or {}).get("response") for row in parsed["cases"]}
            result.update(status="verified_reply", session_id=capture.session_id,
                          observed_tokens=read(stage / "usage.bin")["observed_tokens"],
                          evidence_sha256=digest((stage / "seal.json").read_bytes()))
        result["responses"] = {batch["request_sha256"][slot]: response if isinstance(response, dict) else None
                               for slot, response in responses.items()}
        records.append(result)
    if sum(row["batch_id"] == active.name for row in records) != 1:
        raise DispatchBlocked("stopped delivery was not exported")
    return {"schema": "policyproof-resume-batches-v1", "predecessor_sha256": prior_sha,
            "model": config["model"], "delivery_mode": config["delivery_mode"],
            "baseline_sha256": config["baseline_sha256"], "evaluator_labels_sha256": config["evaluator_labels_sha256"],
            "batches": records}


def _retire_delivery(root: Path, stage: Path, wire: bytes, reason: str) -> dict:
    workers = read(root / "usage-config.json")["workers"]
    candidates = [row for row in workers if row["name"].endswith("/r" + stage.name[:15])]
    if len(candidates) != 1 or read(stage / "claim.json")["request_sha256"] != digest(wire):
        raise DispatchBlocked("stopped delivery has no exact claim and isolated worker")
    worker = candidates[0]
    journal_path = Path(worker["journal"])
    journal = journal_path.read_bytes()
    rows = [json.loads(line) for line in journal.splitlines()]
    finals = [row["payload"]["content"][0]["text"].removesuffix(REPLY_FOOTER).encode() for row in rows
              if row["type"] == "response_item" and row["payload"].get("phase") == "final_answer"]
    raw = (root / "raw-replies" / (stage.name + ".json")).read_bytes()
    manifest = (root / "deliveries" / stage.name / "manifest.json").read_bytes()
    contexts = [row["payload"].get("model") for row in rows if row["type"] == "turn_context"]
    if (contexts != ["gpt-6-luna"] or finals != [raw]
            or not any(row["type"] == "event_msg" and row["payload"].get("type") == "task_complete" for row in rows)
            or digest(manifest) != read(stage / "pre-dispatch-usage.json")["delivery_manifest_sha256"]):
        raise DispatchBlocked("stopped worker is not a completed, recorded native delivery")
    try:
        verify_receipt(journal, worker["session"], wire, raw, manifest, chunks_per_call=2)
    except DispatchBlocked as error:
        if str(error) != reason:
            raise DispatchBlocked("native receipt rejection no longer reproduces") from error
    else:
        raise DispatchBlocked("stopped reply unexpectedly passed delivery verification")
    meter = NativeWindow(**(worker | {"journal": journal_path})).observed()["observed_tokens"]
    return {"status": "retired_delivery_failure", "session_id": worker["session"], "observed_tokens": meter,
            "evidence_sha256": digest(journal), "raw_reply_sha256": digest(raw), "rejection": reason}


def load_resume(root: Path, config: dict) -> list[dict]:
    pin = config.get("resume_results")
    if pin is None:
        return []
    raw = (root / "resume-results.json").read_bytes()
    data = json.loads(raw)
    fields = ("model", "delivery_mode", "baseline_sha256", "evaluator_labels_sha256")
    if (digest(raw) != pin["sha256"] or data["schema"] not in {"policyproof-resume-proposals-v1", "policyproof-resume-batches-v1"}
            or data["predecessor_sha256"] != pin["predecessor_sha256"]
            or any(data[key] != config[key] for key in fields)):
        raise DispatchBlocked("resume results differ from their frozen predecessor or inputs")
    batches = data["batches"]
    if any(row["status"] not in {"verified_reply", "retired_delivery_failure"}
           or (row["status"] == "retired_delivery_failure" and any(v is not None for v in row["responses"].values()))
           for row in batches):
        raise DispatchBlocked("resume results contain a response from an unverified delivery")
    return batches
