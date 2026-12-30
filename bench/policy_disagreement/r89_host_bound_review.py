"""Bind structured reviews to their attested native capture."""

from __future__ import annotations

import argparse
import fcntl
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import uuid4

from app.dsl.ast import FrozenModel
from pydantic import Field, TypeAdapter

from bench import formal_model_ensemble, formal_model_transport

from . import r89_source_review_capture as runner
from . import r89_structured_source_review as prior
from . import r89_structured_source_review_v2 as syntax
from .authoring import parse_json, recover_json
from .r88c_run import keep
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r89-host-bound-review-v1"
CAPTURE_ID = re.compile(r"[0-9a-f]{32}")


class Reviewed(FrozenModel):
    status: Literal["reviewed"]
    note: prior.reader.Text
    readings: Annotated[tuple[prior.reader.Reading, ...], Field(min_length=1, max_length=3)]


class Abstention(FrozenModel):
    status: Literal["abstain"]
    note: prior.reader.Text


CONTENT = TypeAdapter(Annotated[Reviewed | Abstention, Field(discriminator="status")])


def source_packet(source, slot, capture_id):
    if not CAPTURE_ID.fullmatch(capture_id):
        raise ValueError("Invalid host capture ID")
    packet = prior.source_packet(source, slot)
    del packet["packet_sha256"]
    packet["protocol"] = PROTOCOL
    packet["capture_id"] = capture_id
    packet["response_schema"] = CONTENT.json_schema()
    packet["instructions"] = packet["instructions"].replace("Copy packet_sha256 exactly. ", "", 1)
    packet["instructions"] += " The host records packet and slot identity from the native session."
    return packet


def code_hashes():
    modules = (
        runner,
        prior,
        prior.reader,
        prior.author,
        prior.context,
        syntax,
        formal_model_transport,
        formal_model_ensemble,
    )
    return {module.__name__: file_hash(Path(module.__file__)) for module in modules} | {
        "r89_host_bound_review": file_hash(Path(__file__)),
    }


def prepare(root, source):
    """Register two source-only packets with a unique ID for this capture."""
    if root.exists():
        raise FileExistsError(root)
    binary = runner.launcher()
    capture_id = uuid4().hex
    with TemporaryDirectory(prefix=".host-bound-review-", dir=root.parent) as scratch:
        staged = Path(scratch) / "capture"
        staged.mkdir(mode=0o700)
        slots = {}
        for slot in prior.REVIEWERS:
            folder = staged / slot
            folder.mkdir()
            packet = stable(source_packet(source, slot, capture_id))
            prompt = runner.HEADER + packet
            (folder / "packet.json").write_bytes(packet)
            (folder / "prompt.txt").write_bytes(prompt)
            slots[slot] = {
                "packet_sha256": digest(packet),
                "prompt_sha256": digest(prompt),
                "attempts": list(runner.ATTEMPTS),
            }
        write(
            staged / "registration.json",
            {
                "protocol": PROTOCOL,
                "capture_id": capture_id,
                "settings": runner.SETTINGS,
                "options": runner.OPTIONS,
                "source_sha256": digest(source.encode()),
                "binary_path": str(binary),
                "binary_sha256": file_hash(binary),
                "code": code_hashes(),
                "slots": slots,
            },
        )
        staged.rename(root)


def registered(root):
    record = read(root / "registration.json")
    if (
        record["protocol"] != PROTOCOL
        or record["settings"] != runner.SETTINGS
        or record["options"] != list(runner.OPTIONS)
        or record["code"] != code_hashes()
        or record["slots"].keys() != set(prior.REVIEWERS)
    ):
        raise ValueError("Host review registration differs from the frozen protocol")
    for slot, pins in record["slots"].items():
        folder = root / slot
        packet = read(folder / "packet.json")
        expected = stable(source_packet(packet["source"], slot, record["capture_id"]))
        prompt = runner.HEADER + expected
        if (
            digest(packet["source"].encode()) != record["source_sha256"]
            or pins["attempts"] != list(runner.ATTEMPTS)
            or pins["packet_sha256"] != digest(expected)
            or pins["prompt_sha256"] != digest(prompt)
            or (folder / "packet.json").read_bytes() != expected
            or (folder / "prompt.txt").read_bytes() != prompt
        ):
            raise ValueError(f"Host review packet or prompt changed for {slot}")
    return record


def checked_bytes(folder, name, pins):
    raw = (folder / name).read_bytes()
    if digest(raw) != pins.get(name):
        raise ValueError(f"Host review artifact changed: {folder / name}")
    return raw


def journal_messages(rows, role):
    return [
        "".join(part.get("text", "") for part in item.get("content", ())).encode()
        for row in rows
        if row.get("type") == "response_item"
        and (item := row["payload"]).get("type") == "message"
        and item.get("role") == role
    ]


def check_identity(journal, session, prompt, reply, scratch):
    context = formal_model_ensemble.observed_author(journal, session, runner.MODEL, runner.EFFORT)
    users = journal_messages(journal, "user")
    if (
        not users
        or users[-1] != prompt
        or journal_messages(journal, "assistant") != [reply]
        or not isinstance(context.get("cwd"), str)
        or Path(context["cwd"]).resolve() != Path(scratch).resolve()
        or any(
            row["payload"].get("type") in {"function_call", "custom_tool_call", "web_search_call"}
            for row in journal
            if row.get("type") == "response_item"
        )
    ):
        raise ValueError(
            "Native journal differs from the issued review prompt, reply, or isolation"
        )


def selected_binding(root, registration, slot, name, attempt, *, attest_native):
    """Check the selected bytes against both the event stream and the native journal."""
    folder = root / slot / name
    pins = attempt["artifacts"]
    raw = checked_bytes(folder, "first-message.bin", pins)
    claim = parse_json(checked_bytes(folder, "claim.json", pins))
    events = runner.events(checked_bytes(folder, "events.jsonl", pins))
    journal = runner.events(checked_bytes(folder, "journal.jsonl", pins))
    prompt = (root / slot / "prompt.txt").read_bytes()
    binding = registration["slots"][slot]
    command = claim["command"]
    prefix = [registration["binary_path"], *runner.OPTIONS]
    if (
        claim["prompt_sha256"] != binding["prompt_sha256"]
        or claim["attempt"] != name
        or digest(prompt) != binding["prompt_sha256"]
        or not isinstance(command, list)
        or command[:-3] != prefix
        or command[-3] != "-C"
        or command[-1] != "-"
    ):
        raise ValueError(f"Native launch claim does not bind to {slot}/{name}")
    (session,) = attempt["sessions"]
    observed_sessions = [
        row.get("thread_id") for row in events if row.get("type") == "thread.started"
    ]
    turns = [row for row in events if row.get("type") == "turn.completed"]
    replies = [
        item["text"].encode()
        for row in events
        if row.get("type") == "item.completed"
        and (item := row["item"]).get("type") == "agent_message"
    ]
    if observed_sessions != [session] or len(turns) != 1 or replies != [raw]:
        raise ValueError(f"Native events do not bind to {slot}/{name}")
    check_identity(journal, session, prompt, raw, command[-2])
    if attest_native:
        authoritative = runner.events(formal_model_transport.native_journal(session))
        check_identity(authoritative, session, prompt, raw, command[-2])
    return raw, {
        "slot": slot,
        "attempt": name,
        "session": session,
        "capture_id": registration["capture_id"],
        "source_sha256": registration["source_sha256"],
        "packet_sha256": binding["packet_sha256"],
        "prompt_sha256": binding["prompt_sha256"],
        "response_sha256": digest(raw),
        "journal_sha256": pins["journal.jsonl"],
        "events_sha256": pins["events.jsonl"],
    }


def verified_capture(root, registration, *, attest_native=False):
    native = runner.receipt(root, registration)
    responses, bindings = {}, {}
    for slot, row in native["slots"].items():
        if (name := row["selected_attempt"]) is not None:
            responses[slot], bindings[slot] = selected_binding(
                root,
                registration,
                slot,
                name,
                row["attempts"][name],
                attest_native=attest_native,
            )
    return {
        "protocol": PROTOCOL,
        "native": native,
        "bindings": bindings,
    }, responses


def launch(root):
    registration = registered(root)
    with (root / "dispatch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = root / "sealed.json"
        if not path.exists():
            binary = runner.launcher()
            if (
                str(binary) != registration["binary_path"]
                or file_hash(binary) != registration["binary_sha256"]
            ):
                raise ValueError("Native launcher differs from host review registration")
            with ThreadPoolExecutor(max_workers=len(prior.REVIEWERS)) as pool:
                tasks = [
                    pool.submit(runner.run_slot, root / slot, binary, binding)
                    for slot, binding in registration["slots"].items()
                ]
                for task in tasks:
                    task.result()
        seal, _ = verified_capture(root, registration, attest_native=not path.exists())
        keep(path, seal, save=True)
        return seal


def bound_content(raw, packet, origin, inventory, labels):
    """Compile a content-only reply under its verified host-assigned packet identity."""
    metadata = None
    try:
        candidate, suffix = syntax.recover_reply(raw)
        if suffix is not None:
            recovery = "surplus_closing_delimiters"
        else:
            candidate, recovery = recover_json(candidate)
        if recovery is not None:
            metadata = {
                "operation": recovery,
                "original_sha256": digest(raw),
                "recovered_sha256": digest(candidate),
            }
            if suffix is not None:
                metadata["removed_delimiters"] = suffix
        content = CONTENT.validate_python(parse_json(candidate))
        attested_packet = packet | {"packet_sha256": origin["packet_sha256"]}
        prepared = stable(
            content.model_dump(mode="json") | {"packet_sha256": origin["packet_sha256"]}
        )
        evidence, readings = prior.bind_review(prepared, attested_packet, inventory, labels)
    except (ValueError, RecursionError) as error:
        evidence, readings = {"status": "invalid", "error": str(error)}, ()
    evidence.update(
        {
            "reply_sha256": origin["response_sha256"],
            "packet_sha256": origin["packet_sha256"],
            "host_binding": origin,
        }
    )
    if metadata is not None:
        evidence["json_recovery"] = metadata["operation"]
        evidence["syntax_recovery"] = metadata
    return evidence, readings


def admit(raw, author_packet, root):
    """Require a verified host capture before constructing bound reviewer evidence."""
    base = prior.author.admit(raw, author_packet)
    source = author_packet["source"]
    registration = registered(root)
    if digest(source.encode()) != registration["source_sha256"]:
        raise ValueError("Host review capture belongs to a different policy source")
    seal, replies = verified_capture(root, registration)
    keep(root / "sealed.json", seal, save=False)
    inventory = prior.reader.sentence_inventory(source)
    labels = "\n".join(map(prior.reader.anchor, inventory))
    evidence, readings = {}, []
    for identity in prior.REVIEWERS:
        packet = source_packet(source, identity, registration["capture_id"])
        if identity in replies:
            evidence[identity], bound = bound_content(
                replies[identity], packet, seal["bindings"][identity], inventory, labels
            )
            readings.extend(bound)
        else:
            evidence[identity] = {
                "status": "missing",
                "transport_status": seal["native"]["slots"][identity]["status"],
                "packet_sha256": registration["slots"][identity]["packet_sha256"],
            }
    compiled = base if base["status"] == "accepted" else base.get("unchecked", {})
    unresolved = {
        identity: item["status"]
        for identity, item in evidence.items()
        if item["status"] != "complete"
    }
    if "formula" not in compiled:
        report = {"status": "no_candidate"}
    elif unresolved:
        report = {
            "status": "review_required",
            "reason": "incomplete_evidence",
            "reviewer_statuses": unresolved,
        }
    else:
        report = prior.compare(compiled["formula"], labels, readings)
    result = base | {
        "protocol": PROTOCOL,
        "author_status": base["status"],
        "reader_evidence": evidence,
        "source_review": report,
        "capture_sha256": file_hash(root / "sealed.json"),
    }
    if report["status"] in {"review_required", "disagreement"}:
        if base["status"] == "accepted":
            result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
        result["status"] = "review_required" if report["status"] == "review_required" else "flagged"
        result["findings"] = [*base["findings"], *report.get("findings", ())]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    issue = modes.add_parser("prepare")
    issue.add_argument("source", type=Path)
    issue.add_argument("capture", type=Path)
    dispatch = modes.add_parser("launch")
    dispatch.add_argument("capture", type=Path)
    replay = modes.add_parser("admit")
    replay.add_argument("author_packet", type=Path)
    replay.add_argument("author_reply", type=Path)
    replay.add_argument("capture", type=Path)
    replay.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.capture, args.source.read_text(encoding="utf-8"))
    elif args.action == "launch":
        seal = launch(args.capture)
        print({slot: row["status"] for slot, row in seal["native"]["slots"].items()})
    else:
        receipt = admit(args.author_reply.read_bytes(), read(args.author_packet), args.capture)
        write(args.output, receipt)


if __name__ == "__main__":
    main()
