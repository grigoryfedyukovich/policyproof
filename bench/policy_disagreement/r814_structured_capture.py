"""Capture structured Cedar replies with the native schema and journal pinned."""

import argparse
from functools import partial
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory

from . import authoring, study
from . import r89_frame_review as frames
from . import r89_host_bound_review as host
from . import r89_source_alternatives as alternatives
from . import r812_frame_inline as inline
from . import r812_frame_inline_targets as targets
from . import r812_frame_target_domains as domains
from . import r814_structured_review as review
from .r88c_run import keep
from .study import digest, file_hash, read, stable, write

PROTOCOL = "policyproof-r814-structured-review-capture-v1"
SCHEMA_FILE = "response-schema.json"


def attested_capture(capture, root, registration, *, attest_native=False):
    """Seal an integrity failure on its own slot and preserve its sibling's result."""
    native = capture.runner.receipt(root, registration)
    selected = {
        slot: attempt
        for slot, row in native["slots"].items()
        if (attempt := row["selected_attempt"]) is not None
    }
    seal_file = root / "sealed.json"
    errors = read(seal_file)["integrity_errors"] if seal_file.exists() else {}
    if errors.keys() - selected.keys():
        raise ValueError("integrity failure has no selected attempt")
    responses, bindings = {}, {}
    for slot, name in selected.items():
        if slot in errors:
            continue
        attempt = native["slots"][slot]["attempts"][name]
        try:
            responses[slot], bindings[slot] = capture.selected_binding(
                root, registration, slot, name, attempt, attest_native=attest_native
            )
        except (OSError, ValueError, TypeError, KeyError) as error:
            if not attest_native:
                raise
            errors[slot] = {"type": type(error).__name__, "message": str(error)}
    return {
        "protocol": PROTOCOL,
        "native": native,
        "bindings": bindings,
        "integrity_errors": errors,
    }, responses


def private_instance(module):
    """Load versioned transport code without modifying the historical module or its globals."""
    spec = spec_from_file_location(module.__name__ + "_r814", module.__file__)
    instance = module_from_spec(spec)
    spec.loader.exec_module(instance)
    return instance


def native_capture(schema_path):
    runner = private_instance(host.runner)
    runner.OPTIONS += ("--output-schema", str(schema_path))
    capture = private_instance(host)
    capture.runner = runner
    capture.PROTOCOL = PROTOCOL
    capture.source_packet = review.packet
    capture.verified_capture = partial(attested_capture, capture)
    original_pins = capture.code_hashes

    def code_hashes():
        return original_pins() | {
            "authoring": file_hash(Path(authoring.__file__)),
            "frame_review": file_hash(Path(frames.__file__)),
            "inline_frame": file_hash(Path(inline.__file__)),
            "inline_targets": file_hash(Path(targets.__file__)),
            "source_alternatives": file_hash(Path(alternatives.__file__)),
            "study": file_hash(Path(study.__file__)),
            "target_domains": file_hash(Path(domains.__file__)),
            "structured_review": file_hash(Path(review.__file__)),
            "structured_capture": file_hash(Path(__file__)),
        }

    capture.code_hashes = code_hashes
    return capture


def prepare(root, source):
    """Publish both reviewer packets and the exact CLI schema before any dispatch."""
    root = root.resolve()
    if root.exists():
        raise FileExistsError(root)
    capture = native_capture(root / SCHEMA_FILE)
    with TemporaryDirectory(prefix=".structured-review-", dir=root.parent) as scratch:
        staged = Path(scratch) / "capture"
        capture.prepare(staged, source)
        write(staged / SCHEMA_FILE, review.response_schema())
        staged.rename(root)


def registered(root, *, dispatch=False):
    """Verify the schema sidecar and attested CLI argument, including after archive relocation."""
    schema = stable(review.response_schema())
    if (root / SCHEMA_FILE).read_bytes() != schema:
        raise ValueError("structured review schema changed")
    options = read(root / "registration.json")["options"]
    prefix = [*host.runner.OPTIONS, "--output-schema"]
    if not isinstance(options, list) or options[:-1] != prefix or type(options[-1]) is not str:
        raise ValueError("structured review launch options changed")
    schema_path = Path(options[-1])
    if not schema_path.is_absolute() or schema_path.name != SCHEMA_FILE:
        raise ValueError("invalid structured review schema path")
    if dispatch and schema_path != root.resolve() / SCHEMA_FILE:
        raise ValueError("dispatch requires the originally registered schema path")
    capture = native_capture(schema_path)
    return capture, capture.registered(root)


def launch(root):
    capture, _ = registered(root, dispatch=True)
    result = capture.launch(root)
    registered(root, dispatch=True)
    return result


def reviews(root):
    """Re-attest archived bytes and keep every registered reviewer in the returned results."""
    capture, registration = registered(root)
    seal, responses = capture.verified_capture(root, registration)
    keep(root / "sealed.json", seal, save=False)
    results = {}
    for slot, attempt in seal["native"]["slots"].items():
        issued = read(root / slot / "packet.json")
        error = seal["integrity_errors"].get(slot)
        result = {
            "packet_sha256": registration["slots"][slot]["packet_sha256"],
            "schema_sha256": digest(stable(issued["response_schema"])),
            "transport_status": "integrity_failure" if error else attempt["status"],
            "status": "missing" if error is None else "unattested",
        }
        if error is not None:
            result["integrity_error"] = error
        if slot in responses:
            admitted, _ = review.admit(responses[slot], issued)
            result.update(admitted, binding=seal["bindings"][slot])
        results[slot] = result
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    issue = modes.add_parser("prepare")
    issue.add_argument("source", type=Path)
    issue.add_argument("capture", type=Path)
    for name in ("launch", "reviews"):
        mode = modes.add_parser(name)
        mode.add_argument("capture", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.capture, args.source.read_text(encoding="utf-8"))
    else:
        command = launch if args.action == "launch" else reviews
        print(stable(command(args.capture)).decode(), end="")


if __name__ == "__main__":
    main()
