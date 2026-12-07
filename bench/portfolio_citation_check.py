"""Opt-in, deterministic citation checks for an original PolicyProof source packet."""

import argparse
from bisect import bisect_right
from pathlib import Path
from typing import Annotated

from pydantic import Field, ValidationError

from bench.portfolio_extension import ExtensionPacket
from bench.portfolio_occurrence_binding import PROTOCOL, BindingError, QuoteRef, SourceCatalogue, _key
from bench.portfolio_question_interpreter import source_packet
from bench.portfolio_runtime import Strict
from bench.roadmap_full_inputs import canonical, read, seal


class SourceSelection(Strict):
    source: str
    source_start: Annotated[int, Field(ge=0)]
    source_end: Annotated[int, Field(ge=0)]


def _catalogue(inputs):
    packet = ExtensionPacket.model_validate({key: val for key, val in inputs.items() if key != "primary_markup"})
    return SourceCatalogue(source_packet(packet, inputs.get("primary_markup")))


def list_occurrences(inputs):
    """Return source IDs and occurrence metadata without copying source text into the result."""
    visible = _catalogue(inputs).wire_packet()
    return {"schema": PROTOCOL, "primary_source_id": visible["primary_source_id"],
            "source_occurrences": visible["source_occurrences"]}


def _process(entries, resolve, invalid_reason):
    if not isinstance(entries, list):
        raise ValueError("citations or selections must be a list")
    results = []
    for index, raw in enumerate(entries):
        try:
            result = resolve(raw)
        except ValidationError:
            result = {"status": "rejected", "reason": invalid_reason}
        except BindingError as error:
            result = {"status": "rejected", "reason": error.reason}
        results.append({"index": index} | result)
    return {"schema": PROTOCOL, "results": results}


def check_citations(inputs, references):
    """Resolve supplied quotes independently. Results carry no answer-level judgment."""
    catalogue = _catalogue(inputs)

    def resolve(raw):
        _, location = catalogue.bind(QuoteRef.model_validate(raw))
        return {"status": "bound", "location": location}

    return _process(references, resolve, "invalid_reference")


def capture_citations(inputs, selections):
    """Record a portable quote reference from a caller's known source coordinates."""
    catalogue = _catalogue(inputs)
    base_offsets = {row["candidate_id"]: (row.get("start") or 0)
                    for row in catalogue.packet["supplemental_evidence"]}

    def resolve(raw):
        selection = SourceSelection.model_validate(raw)
        source = selection.source
        if source not in catalogue.texts:
            raise BindingError("unknown_source")
        text = catalogue.texts[source]
        origin = base_offsets.get(source, 0)
        start, stop = selection.source_start - origin, selection.source_end - origin
        if not 0 <= start < stop <= len(text):
            raise BindingError("selection_outside_source")
        occurrence = _key(bisect_right(catalogue.starts[source], start))
        reference = QuoteRef(source=source, quote=text[start:stop], occurrence=occurrence)
        _, location = catalogue.bind(reference)
        if (location["source_start"], location["source_end"]) != (selection.source_start, selection.source_end):
            raise BindingError("selection_does_not_round_trip")
        return {"status": "captured", "reference": reference.model_dump(), "location": location}

    return _process(selections, resolve, "invalid_selection")


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Use catalogue with an original packet to obtain source and occurrence IDs. "
        "For bind, use an object with inputs and citations. For capture, use inputs and selections "
        "with source, source_start, and source_end. Offsets are zero-based, half-open character spans "
        "in the original source, including any supplemental excerpt offset."
    ))
    parser.add_argument("action", choices=("catalogue", "bind", "capture"))
    parser.add_argument("--input", type=Path, required=True, help="JSON input")
    parser.add_argument("--out", type=Path, help="seal the JSON result in a local file")
    args = parser.parse_args()
    try:
        raw = read(args.input)
        if args.action == "catalogue":
            result = list_occurrences(raw)
        elif args.action == "bind":
            result = check_citations(raw["inputs"], raw["citations"])
        else:
            result = capture_citations(raw["inputs"], raw["selections"])
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    if args.out:
        seal(args.out, result)
    else:
        print(canonical(result).decode())


if __name__ == "__main__":
    main()
