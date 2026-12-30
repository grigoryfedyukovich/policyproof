"""Capture independent source-only Cedar frames in attested native sessions."""

from __future__ import annotations

import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import uuid4

from app.dsl.ast import FrozenModel
from pydantic import Field, TypeAdapter

from . import r88_reader_contract as reader
from . import r89_host_bound_review as host
from . import r89_source_alternatives as targets
from .authoring import parse_json, recover_json
from .r88c_run import keep
from .r89_structured_source_review_v2 import recover_reply
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r89-frame-review-v1"
RUNNER = host.runner
REVIEWERS = host.prior.REVIEWERS
INSTRUCTIONS = (
    "Translate the policy prose into the typed source frame. Use one grant key per independently "
    "sufficient permission route. Use a global barrier when the text explicitly overrides every "
    "grant. For a restriction referring to grants, use a grant reference without choosing a grant. "
    "Represent each approval waiver separately with a barrier reference without choosing a barrier. "
    "For each reference, cite the phrase supplying its target. The host enumerates compatible targets. "
    "Set single_target only if the text limits the reference to one target. A singular phrase may "
    "limit cardinality while leaving identity uncertain. Exclude a target only if a cited statement "
    "rules it out. Use @global to exclude global scope when the source restricts a reference to grants. "
    "A waiver cannot grant access and its applicability belongs in its own condition. Reuse a "
    "reference key across clauses only when they must refer to the same target. All rules and "
    "references need source sentence IDs. Preserve any unresolved substantive sentence explicitly. "
    "Read, edit, and any are typed actions. Deny by default. Return abstain when you cannot provide "
    "the source frame. Use no candidate or reference implementation."
)


class Reviewed(FrozenModel):
    status: Literal["reviewed"]
    frame: targets.SourceFrame


class Abstain(FrozenModel):
    status: Literal["abstain"]
    note: reader.Text


REPLY = TypeAdapter(Annotated[Reviewed | Abstain, Field(discriminator="status")])


def packet(source, slot, capture_id):
    if slot not in REVIEWERS or not host.CAPTURE_ID.fullmatch(capture_id):
        raise ValueError("invalid frame review binding")
    issued = reader.source_packet(source)
    del issued["packet_sha256"]
    return issued | {
        "protocol": PROTOCOL,
        "reviewer": slot,
        "capture_id": capture_id,
        "instructions": INSTRUCTIONS,
        "response_schema": REPLY.json_schema(),
    }


def implementation():
    return host.code_hashes() | {
        "frame_review": file_hash(Path(__file__)),
        "source_alternatives": file_hash(Path(targets.__file__)),
    }


def prepare(root, source):
    if root.exists():
        raise FileExistsError(root)
    binary, capture_id = RUNNER.launcher(), uuid4().hex
    with TemporaryDirectory(prefix=".frame-review-", dir=root.parent) as scratch:
        staged = Path(scratch) / "capture"
        staged.mkdir(mode=0o700)
        slots = {}
        for slot in REVIEWERS:
            folder = staged / slot
            folder.mkdir()
            body = stable(packet(source, slot, capture_id))
            prompt = RUNNER.HEADER + body
            (folder / "packet.json").write_bytes(body)
            (folder / "prompt.txt").write_bytes(prompt)
            slots[slot] = {
                "packet_sha256": digest(body),
                "prompt_sha256": digest(prompt),
                "attempts": list(RUNNER.ATTEMPTS),
            }
        write(
            staged / "registration.json",
            {
                "protocol": PROTOCOL,
                "capture_id": capture_id,
                "settings": RUNNER.SETTINGS,
                "options": RUNNER.OPTIONS,
                "source_sha256": digest(source.encode()),
                "binary_path": str(binary),
                "binary_sha256": file_hash(binary),
                "code": implementation(),
                "slots": slots,
            },
        )
        staged.rename(root)


def registered(root):
    record = read(root / "registration.json")
    if (
        record["protocol"] != PROTOCOL
        or record["code"] != implementation()
        or record["settings"] != RUNNER.SETTINGS
        or record["options"] != list(RUNNER.OPTIONS)
        or record["slots"].keys() != set(REVIEWERS)
    ):
        raise ValueError("frame registration differs from the frozen protocol")
    for slot, binding in record["slots"].items():
        folder = root / slot
        issued = read(folder / "packet.json")
        source = issued["source"]
        expected = stable(packet(source, slot, record["capture_id"]))
        prompt = RUNNER.HEADER + expected
        if (
            binding["attempts"] != list(RUNNER.ATTEMPTS)
            or digest(source.encode()) != record["source_sha256"]
            or digest(expected) != binding["packet_sha256"]
            or digest(prompt) != binding["prompt_sha256"]
            or (folder / "packet.json").read_bytes() != expected
            or (folder / "prompt.txt").read_bytes() != prompt
        ):
            raise ValueError(f"frame packet or prompt changed for {slot}")
    return record


def captured(root, registration, *, verify_native=False):
    seal, replies = host.verified_capture(root, registration, attest_native=verify_native)
    return seal | {"protocol": PROTOCOL}, replies


def launch(root):
    record = registered(root)
    path = root / "sealed.json"
    with (root / "dispatch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        new = not path.exists()
        if new:
            binary = RUNNER.launcher()
            if str(binary) != record["binary_path"] or file_hash(binary) != record["binary_sha256"]:
                raise ValueError("native launcher differs from frame registration")
            with ThreadPoolExecutor(max_workers=len(REVIEWERS)) as pool:
                jobs = [
                    pool.submit(RUNNER.run_slot, root / key, binary, binding)
                    for key, binding in record["slots"].items()
                ]
                for job in jobs:
                    job.result()
        seal, _ = captured(root, record, verify_native=new)
        keep(path, seal, save=True)
    return seal


def reviews(root, source):
    record = registered(root)
    if digest(source.encode()) != record["source_sha256"]:
        raise ValueError("frame capture belongs to a different source")
    seal, replies = captured(root, record)
    keep(root / "sealed.json", seal, save=False)
    outcomes, frames = {}, {}
    for slot in REVIEWERS:
        if slot not in replies:
            outcomes[slot] = {
                "status": "missing",
                "transport": seal["native"]["slots"][slot]["status"],
            }
            continue
        raw = replies[slot]
        rewritten, delimiters = recover_reply(raw)
        if delimiters is None:
            rewritten, operation = recover_json(rewritten)
        else:
            operation = "surplus_closing_delimiters"
        outcome = outcomes[slot] = {"binding": seal["bindings"][slot], "recovery": operation}
        try:
            reply = REPLY.validate_python(parse_json(rewritten))
            outcome["status"] = reply.status
            if isinstance(reply, Reviewed):
                frames[slot] = reply.frame
        except (ValueError, RecursionError) as error:
            outcome.update({"status": "invalid", "error": str(error)})
    return seal, outcomes, frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="phase", required=True)
    register = actions.add_parser("prepare")
    register.add_argument("source", type=Path)
    register.add_argument("capture", type=Path)
    run = actions.add_parser("launch")
    run.add_argument("capture", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.capture, args.source.read_bytes().decode())
    else:
        launch(args.capture)


if __name__ == "__main__":
    main()
