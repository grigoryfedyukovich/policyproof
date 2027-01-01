"""Capture host-bound Cedar category readings with pinned declarations and schema."""

from __future__ import annotations

import argparse
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from . import r814_structured_capture as structured
from . import r814_structured_review as base_review
from . import r816_waiver_review as waiver_review
from . import r818_category_review as review
from .authoring import DECODER
from .r88_reader_contract import sentence_inventory
from .r88c_run import keep
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r818-category-capture-v1"
SCHEMA_FILE = "category-response-schema.json"
DECLARATIONS_FILE = "category-declarations.json"


def native_capture(schema_path, declarations):
    """Create a private R8.14 transport instance with category packets and version pins."""
    capture = structured.native_capture(schema_path)
    capture.PROTOCOL = PROTOCOL
    capture.source_packet = partial(review.packet, declarations=declarations)
    attested_capture = capture.verified_capture

    def category_attested_capture(*args, **kwargs):
        seal, responses = attested_capture(*args, **kwargs)
        seal["protocol"] = PROTOCOL
        return seal, responses

    capture.verified_capture = category_attested_capture
    original_pins = capture.code_hashes

    def code_hashes():
        return original_pins() | {
            "category_review": file_hash(Path(review.__file__)),
            "category_capture": file_hash(Path(__file__)),
            "waiver_review": file_hash(Path(waiver_review.__file__)),
        }

    capture.code_hashes = code_hashes
    return capture


def prepare(root, source, declarations):
    """Validate and pin source declarations, packets and the native schema atomically."""
    root = Path(root).resolve()
    if root.exists():
        raise FileExistsError(root)
    canonical = review.checked_declarations(source, declarations)
    with TemporaryDirectory(prefix=".category-review-", dir=root.parent) as scratch:
        staged = Path(scratch) / "capture"
        capture = native_capture(root / SCHEMA_FILE, canonical)
        capture.prepare(staged, source)
        write(staged / SCHEMA_FILE, base_review.response_schema())
        write(staged / DECLARATIONS_FILE, canonical)
        record = read(staged / "registration.json")
        record["category_declarations_sha256"] = file_hash(staged / DECLARATIONS_FILE)
        record["category_schema_sha256"] = file_hash(staged / SCHEMA_FILE)
        (staged / "registration.json").write_bytes(stable(record))
        staged.rename(root)


def _registered_declarations(root):
    record = read(root / "registration.json")
    declaration_path = root / DECLARATIONS_FILE
    schema_bytes = (root / SCHEMA_FILE).read_bytes()
    declarations_bytes = declaration_path.read_bytes()
    if digest(declarations_bytes) != record.get("category_declarations_sha256") or digest(
        schema_bytes
    ) != record.get("category_schema_sha256"):
        raise ValueError("category declaration or schema sidecar changed")
    if schema_bytes != stable(base_review.response_schema()):
        raise ValueError("category response schema changed")
    first_slot = structured.frames.REVIEWERS[0]
    source = read(root / first_slot / "packet.json")["source"]
    declarations = review.checked_declarations(source, read(declaration_path))
    if (
        stable(declarations) != declarations_bytes
        or digest(source.encode()) != record["source_sha256"]
    ):
        raise ValueError("category declarations or source differ from registration")
    return record, declarations


def registered(root, *, dispatch=False):
    """Verify sidecars, each regenerated packet and native registration, allowing replay relocation."""
    root = Path(root)
    record, declarations = _registered_declarations(root)
    options = record.get("options")
    if (
        not isinstance(options, list)
        or len(options) < 2
        or options[-2] != "--output-schema"
        or not isinstance(options[-1], str)
    ):
        raise ValueError("category schema launch option changed")
    registered_schema = Path(options[-1])
    if not registered_schema.is_absolute() or registered_schema.name != SCHEMA_FILE:
        raise ValueError("invalid category schema path in registration")
    if dispatch and registered_schema != root.resolve() / SCHEMA_FILE:
        raise ValueError("dispatch requires the originally registered category schema path")
    capture = native_capture(registered_schema, declarations)
    live_record = capture.registered(root)
    if live_record != record:
        raise ValueError("category registration differs from native registration")
    return capture, live_record


def launch(root):
    root = Path(root)
    capture, _ = registered(root, dispatch=True)
    result = capture.launch(root)
    registered(root, dispatch=True)
    return result


def reviews(root):
    """Re-attest archived replies and retain a result row for every registered slot."""
    root = Path(root)
    capture, registration = registered(root)
    seal, responses = capture.verified_capture(root, registration)
    keep(root / "sealed.json", seal, save=False)
    results = {}
    for slot, attempt in seal["native"]["slots"].items():
        packet_bytes = (root / slot / "packet.json").read_bytes()
        packet_sha256 = registration["slots"][slot]["packet_sha256"]
        if digest(packet_bytes) != packet_sha256:
            raise ValueError(f"category packet changed during replay for {slot}")
        issued = DECODER.decode(packet_bytes.decode("utf-8"))
        error = seal["integrity_errors"].get(slot)
        row = {
            "packet_sha256": packet_sha256,
            "schema_sha256": digest(stable(issued["response_schema"])),
            "category_declarations_sha256": registration["category_declarations_sha256"],
            "transport_status": "integrity_failure" if error else attempt["status"],
            "status": "missing" if error is None else "unattested",
        }
        if error is not None:
            row["integrity_error"] = error
        if slot in responses:
            admitted, _ = review.admit(responses[slot], issued)
            row.update(admitted, binding=seal["bindings"][slot])
        results[slot] = row
    return results


def inventory(path):
    """Return a digest and stable sentence inventory for declaration authoring."""
    source = Path(path).read_bytes().decode("utf-8")
    return {
        "source_sha256": digest(source.encode("utf-8")),
        "sentences": {
            sentence_id: row["text"] for sentence_id, row in sentence_inventory(source).items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    inspect = modes.add_parser("inventory")
    inspect.add_argument("source", type=Path)
    issue = modes.add_parser("prepare")
    issue.add_argument("source", type=Path)
    issue.add_argument("declarations", type=Path)
    issue.add_argument("capture", type=Path)
    for name in ("launch", "reviews"):
        mode = modes.add_parser(name)
        mode.add_argument("capture", type=Path)
    args = parser.parse_args()
    if args.action == "inventory":
        print(stable(inventory(args.source)).decode(), end="")
    elif args.action == "prepare":
        source = args.source.read_bytes().decode("utf-8")
        prepare(args.capture, source, read(args.declarations))
    else:
        operation = launch if args.action == "launch" else reviews
        print(stable(operation(args.capture)).decode(), end="")


if __name__ == "__main__":
    main()
