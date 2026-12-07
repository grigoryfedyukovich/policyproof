"""Opt-in, deterministic citation checks for an original PolicyProof source packet."""

import argparse
from pathlib import Path

from pydantic import ValidationError

from bench.portfolio_extension import ExtensionPacket
from bench.portfolio_occurrence_binding import PROTOCOL, BindingError, QuoteRef, SourceCatalogue
from bench.portfolio_question_interpreter import source_packet
from bench.roadmap_full_inputs import canonical, read, seal


def _catalogue(inputs):
    packet = ExtensionPacket.model_validate({key: val for key, val in inputs.items() if key != "primary_markup"})
    return SourceCatalogue(source_packet(packet, inputs.get("primary_markup")))


def list_occurrences(inputs):
    """Return source IDs and occurrence metadata without copying source text into the result."""
    visible = _catalogue(inputs).wire_packet()
    return {"schema": PROTOCOL, "primary_source_id": visible["primary_source_id"],
            "source_occurrences": visible["source_occurrences"]}


def check_citations(inputs, references):
    """Resolve supplied quotes independently. Results carry no answer-level judgment."""
    if not isinstance(references, list):
        raise ValueError("citations must be a list")
    catalogue = _catalogue(inputs)
    results = []
    for index, raw in enumerate(references):
        try:
            ref = QuoteRef.model_validate(raw)
            _, location = catalogue.bind(ref)
        except ValidationError:
            result = {"status": "rejected", "reason": "invalid_reference"}
        except BindingError as error:
            result = {"status": "rejected", "reason": error.reason}
        else:
            result = {"status": "bound", "location": location}
        results.append({"index": index} | result)
    return {"schema": PROTOCOL, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Use catalogue with an original packet to obtain source and occurrence IDs. "
        "For bind, use an object with inputs and citations. Offsets are zero-based, "
        "half-open character spans. Citation binding establishes the text location."
    ))
    parser.add_argument("action", choices=("catalogue", "bind"))
    parser.add_argument("--input", type=Path, required=True, help="JSON input")
    parser.add_argument("--out", type=Path, help="seal the JSON result in a local file")
    args = parser.parse_args()
    try:
        raw = read(args.input)
        result = (list_occurrences(raw) if args.action == "catalogue"
                  else check_citations(raw["inputs"], raw["citations"]))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    if args.out:
        seal(args.out, result)
    else:
        print(canonical(result).decode())


if __name__ == "__main__":
    main()
