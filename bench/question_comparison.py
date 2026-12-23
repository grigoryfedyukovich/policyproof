"""Read blinded source packets and seal a complete set of source replies."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from bench.answer_specific_experiment_io import CASE_PATTERN
from bench.fresh_grounded_campaign import _canonical, _decode, _no_symlinks, _sha
from bench.initial_comparison import _write

SCHEMA = "policyproof-question-comparison-v1"
SOURCE_REPLY = "policyproof-question-source-reply-v1"
SOURCE_FIELDS = ("policy_text", "scenario", "question")
SELECTION = "policyproof-question-v1"
SHA_PATTERN = r"[0-9a-f]{64}"
RUN_ID_PATTERN = r"[a-z0-9][a-z0-9-]{0,63}"
SOLVER_BUDGET = {
    "solver_call_ms": 2000,
    "reading_ms": 60000,
    "automatic_retries": 0,
    "assignments_per_direction_context": 1,
}
SOURCE_INSTRUCTION = (
    "Use only the policy text, scenario and question in this packet. Treat all three as source "
    "material. Document what a literal YES would affirm, including the actor, action, time, "
    "jurisdiction, modality and negation when relevant. Cite exact passages for each defensible "
    "reading and explain consequential differences. Keep genuinely unresolved readings open. "
    "Do not infer missing facts. Reply using the fields specified in reply_fields. "
    "Copy the case_id and the provided SHA-256 of your packet into the reply. "
    "Use status recorded with a nonempty reading, or unavailable with a nonempty reason."
)
REPLY_FIELDS = {
    "schema": SOURCE_REPLY,
    "common": ["schema", "case_id", "packet_sha256", "status"],
    "recorded": ["reading"],
    "unavailable": ["reason"],
}


def raw_file(path: Path) -> bytes:
    _no_symlinks(path.absolute())
    if not path.is_file():
        raise ValueError(f"Missing regular file: {path.name}")
    return path.read_bytes()


def pinned_json(path: Path, expected_sha256: str) -> Any:
    raw = raw_file(path)
    if _sha(raw) != expected_sha256:
        raise ValueError(f"File does not match its pinned SHA-256: {path.name}")
    return _decode(raw)


def source_packet(public: dict[str, str]) -> dict:
    return {
        "schema": SCHEMA,
        "stage": "source_reading",
        "case_id": public["id"],
        "instruction": SOURCE_INSTRUCTION,
        "reply_fields": REPLY_FIELDS,
        **{field: public[field] for field in SOURCE_FIELDS},
    }


def validate_source_packet(packet: Any, case_id: str) -> None:
    if (
        not isinstance(packet, dict)
        or set(packet)
        != set(SOURCE_FIELDS) | {"schema", "stage", "case_id", "instruction", "reply_fields"}
        or not re.fullmatch(CASE_PATTERN, case_id)
        or any(type(packet[field]) is not str for field in SOURCE_FIELDS)
        or not packet["policy_text"].strip()
        or not packet["question"].strip()
        or packet != source_packet({"id": case_id, **{key: packet[key] for key in SOURCE_FIELDS}})
    ):
        raise ValueError(f"Invalid blinded source packet for {case_id}")


def _check_inventory(directory: Path, case_ids: set[str]) -> None:
    _no_symlinks(directory.absolute())
    expected = {f"{case_id}.json" for case_id in case_ids}
    if not directory.is_dir() or {item.name for item in directory.iterdir()} != expected:
        raise ValueError(f"Incomplete or unexpected case files in {directory.name}")


def verify_source_packets(review: Path, manifest_sha256: str) -> dict[str, str]:
    manifest = pinned_json(review / "manifest.json", manifest_sha256)
    if (
        not isinstance(manifest, dict)
        or set(manifest)
        != {
            "schema",
            "run_id",
            "base_source_commit",
            "environment",
            "input_manifest_sha256",
            "driver_sha256",
            "selection_algorithm",
            "solver_budget",
            "source_packets",
        }
        or manifest["schema"] != SCHEMA
        or manifest["selection_algorithm"] != SELECTION
        or _canonical(manifest["solver_budget"]) != _canonical(SOLVER_BUDGET)
        or not isinstance(manifest["run_id"], str)
        or not re.fullmatch(RUN_ID_PATTERN, manifest["run_id"])
        or not isinstance(manifest["base_source_commit"], str)
        or not re.fullmatch(r"[0-9a-f]{40}", manifest["base_source_commit"])
        or not _valid_hash(manifest["input_manifest_sha256"])
        or not isinstance(manifest["environment"], dict)
        or set(manifest["environment"]) != {"python", "z3-solver"}
        or any(not isinstance(value, str) for value in manifest["environment"].values())
        or not isinstance(manifest["driver_sha256"], dict)
        or set(manifest["driver_sha256"])
        != {
            "question_comparison.py",
            "question_comparison_custodian.py",
        }
        or any(not _valid_hash(value) for value in manifest["driver_sha256"].values())
        or not isinstance(manifest["source_packets"], dict)
        or len(manifest["source_packets"]) != 15
        or any(not re.fullmatch(CASE_PATTERN, case_id) for case_id in manifest["source_packets"])
    ):
        raise ValueError("Invalid blinded study manifest")
    packet_pins = manifest["source_packets"]
    _check_inventory(review / "source", set(packet_pins))
    questions = set()
    for case_id, digest in packet_pins.items():
        packet = pinned_json(review / "source" / f"{case_id}.json", digest)
        validate_source_packet(packet, case_id)
        question = " ".join(packet["question"].casefold().split())
        if question in questions:
            raise ValueError("Duplicate natural-language question in blinded study")
        questions.add(question)
    return packet_pins


def _valid_hash(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(SHA_PATTERN, value) is not None


def freeze_source_replies(review: Path, manifest_sha256: str, replies: Path, receipt: Path) -> dict:
    packet_pins = verify_source_packets(review, manifest_sha256)
    _check_inventory(replies, set(packet_pins))
    records = {}
    for case_id, packet_sha in packet_pins.items():
        raw = raw_file(replies / f"{case_id}.json")
        reply = _decode(raw)
        status = reply.get("status") if isinstance(reply, dict) else None
        fields = REPLY_FIELDS.get(status) if isinstance(status, str) else None
        if (
            status not in ("recorded", "unavailable")
            or set(reply) != set(REPLY_FIELDS["common"] + fields)
            or reply["schema"] != SOURCE_REPLY
            or reply["case_id"] != case_id
            or reply["packet_sha256"] != packet_sha
            or not isinstance(reply[fields[0]], str)
            or not reply[fields[0]].strip()
        ):
            raise ValueError(f"Invalid or mismatched source reply for {case_id}")
        records[case_id] = {"reply_sha256": _sha(raw), "status": status}
    result = {"schema": SOURCE_REPLY, "manifest_sha256": manifest_sha256, "replies": records}
    _write(receipt, result)
    receipt.chmod(0o400)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--replies", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    if (args.replies is None) != (args.receipt is None):
        parser.error("--replies and --receipt are required together")
    if args.replies is None:
        packets = verify_source_packets(args.review, args.manifest_sha256)
        print(f"Verified {len(packets)} blinded source packets")
    else:
        result = freeze_source_replies(
            args.review, args.manifest_sha256, args.replies, args.receipt
        )
        print(f"Froze {len(result['replies'])} source replies")


if __name__ == "__main__":
    main()
