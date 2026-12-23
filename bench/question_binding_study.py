"""Freeze source readings, publish blinded targets, and seal the paired bindings."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Literal

from app.translation.decision import PublicInput, refs
from app.translation.formula_models import FormulaReply, FormulaSymbol, Record

from bench.fresh_grounded_campaign import _canonical, _decode, _path, _sha
from bench.initial_comparison import _put, _write
from bench.question_bindings import (
    Evidence,
    Mapping,
    SavedTarget,
    SourceReview,
    Unbound,
    bind_saved_target,
    reviewed_program,
)
from bench.question_comparison import (
    SOURCE_FIELDS,
    freeze_source_replies,
    pinned_json,
    raw_file,
)

SCHEMA = "policyproof-question-bindings-v1"
TARGET_PACKET = "policyproof-question-mapping-packet-v1"
MAPPING_REPLY = "policyproof-question-mapping-reply-v1"
TARGET_INSTRUCTION = (
    "Interpret the literal signed submitted query from its referenced symbol descriptions. "
    "For each independent source reading, map each saved query symbol to a same-sort expression "
    "using only that reading's existing symbols. Preserve the saved operators and signs. "
    "Document the correspondence and its exact source passages. Do not add policy rules, "
    "scenario facts, or an equivalence between different decision targets. When the reviewed "
    "vocabulary lacks a supported counterpart, return unbound with a specific reason."
)
ROOT = Path(__file__).resolve().parents[1]
STUDY_CODE = ("question_binding_study.py", "question_bindings.py")


class MapperVocabulary(Record):
    reading_id: str
    symbols: tuple[FormulaSymbol, ...]
    symbol_evidence: dict[str, Evidence]


class MapperPacket(Record):
    schema_version: Literal["policyproof-question-mapping-packet-v1"]
    case_id: str
    instruction: str
    public: PublicInput
    vocabularies: tuple[MapperVocabulary, ...]
    submitted_target: SavedTarget


class MapperReply(Record):
    schema_version: Literal["policyproof-question-mapping-reply-v1"]
    case_id: str
    packet_sha256: str
    mappings: dict[str, Mapping]


def _vocabularies(review: SourceReview) -> tuple[MapperVocabulary, ...]:
    return tuple(
        MapperVocabulary(
            reading_id=reading.reading_id,
            symbols=reading.contract.symbols,
            symbol_evidence=reading.symbol_evidence,
        )
        for reading in review.readings
    )


def _seal(path: Path, entry: dict) -> str:
    _write(path, entry)
    path.chmod(0o400)
    return _sha(_canonical(entry))


def _code_pins() -> dict[str, str]:
    return {name: _sha(raw_file(Path(__file__).with_name(name))) for name in STUDY_CODE}


def freeze_readings(review: Path, review_sha: str, replies: Path, output: Path) -> str:
    receipt = freeze_source_replies(review, review_sha, replies, output / "source-receipt.json")
    manifest = pinned_json(review / "manifest.json", review_sha)
    cases = {}
    for case_id, record in receipt["replies"].items():
        reply = pinned_json(replies / f"{case_id}.json", record["reply_sha256"])
        packet = pinned_json(
            review / "source" / f"{case_id}.json", manifest["source_packets"][case_id]
        )
        public = PublicInput.model_validate({field: packet[field] for field in SOURCE_FIELDS})
        entry = {
            "public": public.model_dump(mode="json"),
            "text_sha256": {field: _sha(packet[field].encode()) for field in SOURCE_FIELDS},
            "source_reply_sha256": record["reply_sha256"],
            "status": record["status"],
        }
        if record["status"] == "unavailable":
            entry["reason"] = reply["reason"]
        else:
            source_review = SourceReview.model_validate(_decode(reply["reading"].encode()))
            reading_ids = {reading.reading_id for reading in source_review.readings}
            if len(reading_ids) != len(source_review.readings):
                raise ValueError(f"Duplicate source reading ID for {case_id}")
            for reading in source_review.readings:
                reviewed_program(public, reading)
            entry["readings"] = source_review.model_dump(mode="json", exclude_none=True)
        cases[case_id] = entry
    return _seal(
        output / "source-freeze.json",
        {
            "schema": SCHEMA,
            "review_manifest_sha256": review_sha,
            "source_receipt_sha256": _sha(_canonical(receipt)),
            "code_sha256": _code_pins(),
            "cases": cases,
        },
    )


def _saved_target(root: Path, inputs: dict, case: str, author: str) -> SavedTarget:
    link = inputs["proofs"][case][author]
    reply = pinned_json(_path(root, f"{link['slot']}/response.json"), link["response_sha256"])
    submitted = FormulaReply.model_validate(reply["response"])
    references = refs(submitted.query)
    used = tuple(symbol for symbol in submitted.declarations if symbol.symbol_id in references)
    if len(used) != len(references) or {symbol.symbol_id for symbol in used} != references:
        raise ValueError("Saved target has missing or duplicated declaration")
    return SavedTarget(query=submitted.query, symbols=used)


def prepare_mapper(
    source_path: Path,
    source_sha: str,
    selection_path: Path,
    selection_sha: str,
    inputs_path: Path,
    output: Path,
    *,
    root: Path = ROOT,
) -> str:
    source = pinned_json(source_path, source_sha)
    if source["schema"] != SCHEMA or len(source["cases"]) != 15:
        raise ValueError("Mapper packets require the complete frozen source study")
    pinned_json(source_path.with_name("source-receipt.json"), source["source_receipt_sha256"])
    selection = pinned_json(selection_path, selection_sha)
    if source["review_manifest_sha256"] != selection["review_manifest_sha256"]:
        raise ValueError("Frozen readings and custodian selection belong to different runs")
    inputs = pinned_json(inputs_path, selection["input_manifest_sha256"])
    positions = [
        row for primary in selection["primary_positions"] for row in (primary, *primary["controls"])
    ]
    by_alias = {row["alias"]: row for row in positions}
    if len(positions) != 15 or by_alias.keys() != source["cases"].keys():
        raise ValueError("Selection must cover every blinded question exactly once")
    packets = {}
    for case_id, source_case in sorted(source["cases"].items()):
        position = by_alias[case_id]
        case, author = position["case"], position["author"]
        if source_case["text_sha256"] != inputs["public_cases"][case]["text_sha256"]:
            raise ValueError("Selected target is paired with different public source text")
        if source_case["status"] == "unavailable":
            continue
        packet = MapperPacket(
            schema_version=TARGET_PACKET,
            case_id=case_id,
            instruction=TARGET_INSTRUCTION,
            public=PublicInput.model_validate(source_case["public"]),
            vocabularies=_vocabularies(SourceReview.model_validate(source_case["readings"])),
            submitted_target=_saved_target(root, inputs, case, author),
        )
        packets[case_id] = _seal(
            output / "packets" / f"{case_id}.json",
            packet.model_dump(mode="json", exclude_none=True),
        )
    return _seal(
        output / "manifest.json",
        {"schema": TARGET_PACKET, "source_freeze_sha256": source_sha, "packets": packets},
    )


def freeze_mappings(
    source_path: Path,
    source_sha: str,
    mapper: Path,
    mapper_sha: str,
    replies: Path,
    output: Path,
) -> dict:
    source = pinned_json(source_path, source_sha)
    manifest = pinned_json(mapper / "manifest.json", mapper_sha)
    cases = source["cases"]
    expected = {case_id for case_id, row in cases.items() if row["status"] == "recorded"}
    if (
        manifest["schema"] != TARGET_PACKET
        or manifest["source_freeze_sha256"] != source_sha
        or set(manifest["packets"]) != expected
        or {path.name for path in replies.iterdir()} != {f"{case_id}.json" for case_id in expected}
    ):
        raise ValueError("Mapper requests and replies must cover all recorded source readings")
    results = []
    for case_id, case in sorted(cases.items()):
        record = {"case_id": case_id, **case}
        if case_id in expected:
            packet_sha = manifest["packets"][case_id]
            packet = MapperPacket.model_validate(
                pinned_json(mapper / "packets" / f"{case_id}.json", packet_sha)
            )
            raw = raw_file(replies / f"{case_id}.json")
            reply = MapperReply.model_validate(_decode(raw))
            review = SourceReview.model_validate(case["readings"])
            reading_ids = {reading.reading_id for reading in review.readings}
            if (
                packet.case_id != case_id
                or packet.instruction != TARGET_INSTRUCTION
                or reply.case_id != case_id
                or reply.packet_sha256 != packet_sha
                or reading_ids != reply.mappings.keys()
                or packet.public.model_dump() != case["public"]
                or packet.vocabularies != _vocabularies(review)
            ):
                raise ValueError(
                    f"Mapper response does not bind the exact frozen request for {case_id}"
                )
            record.update(
                submitted_target=packet.submitted_target.model_dump(mode="json", exclude_none=True),
                mapper_packet_sha256=packet_sha,
                mapper_reply_sha256=_sha(raw),
                mappings={},
            )
            for reading in review.readings:
                proposal = reply.mappings[reading.reading_id]
                mapped = bind_saved_target(
                    packet.public, reading, packet.submitted_target, proposal
                )
                record["mappings"][reading.reading_id] = {
                    "proposal": proposal.model_dump(mode="json", exclude_none=True),
                    "result": mapped.model_dump(mode="json", exclude_none=True),
                    "status": "unbound" if isinstance(mapped, Unbound) else "bound",
                }
        results.append(record)
    raw = b"".join(_canonical(row) + b"\n" for row in results)
    path = output / "readings.jsonl"
    _put(path, raw)
    path.chmod(0o400)
    summary = {
        "schema": SCHEMA,
        "source_freeze_sha256": source_sha,
        "mapper_manifest_sha256": mapper_sha,
        "readings_sha256": _sha(raw),
        "code_sha256": _code_pins(),
        "cases": len(results),
        "bound": sum(
            cell["status"] == "bound"
            for row in results
            for cell in row.get("mappings", {}).values()
        ),
        "unbound": sum(
            cell["status"] == "unbound"
            for row in results
            for cell in row.get("mappings", {}).values()
        ),
        "unavailable_source": len(results) - len(expected),
    }
    _seal(output / "binding-freeze.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    freeze = commands.add_parser("freeze-source")
    freeze.add_argument("--review", type=Path, required=True)
    freeze.add_argument("--review-sha256", required=True)
    freeze.add_argument("--replies", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)
    prepare = commands.add_parser("prepare-mapper")
    prepare.add_argument("--source", type=Path, required=True)
    prepare.add_argument("--source-sha256", required=True)
    prepare.add_argument("--selection", type=Path, required=True)
    prepare.add_argument("--selection-sha256", required=True)
    prepare.add_argument("--inputs", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    finish = commands.add_parser("freeze-mappings")
    finish.add_argument("--source", type=Path, required=True)
    finish.add_argument("--source-sha256", required=True)
    finish.add_argument("--mapper", type=Path, required=True)
    finish.add_argument("--mapper-sha256", required=True)
    finish.add_argument("--replies", type=Path, required=True)
    finish.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "freeze-source":
        print(freeze_readings(args.review, args.review_sha256, args.replies, args.output))
    elif args.command == "prepare-mapper":
        print(
            prepare_mapper(
                args.source,
                args.source_sha256,
                args.selection,
                args.selection_sha256,
                args.inputs,
                args.output,
            )
        )
    else:
        print(
            freeze_mappings(
                args.source,
                args.source_sha256,
                args.mapper,
                args.mapper_sha256,
                args.replies,
                args.output,
            )
        )


if __name__ == "__main__":
    main()
