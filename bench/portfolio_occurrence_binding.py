"""Bind exact source quotations without asking readers to count occurrences."""

from __future__ import annotations

from bisect import bisect_right
from typing import Annotated

from pydantic import Field, ValidationError

from bench.portfolio_interpretation_trial import ASSESS, Grade, _grade
from bench.portfolio_question_interpreter import (
    MAX_FACTS, MAX_RULES, PROMPT, Comparison, Identifier, Inventory, Proposal, Reported, Rule, SourceSpan,
    Text, Unknown, _locations, build_packet, select,
)
from bench.portfolio_runtime import Strict

PROTOCOL = "policyproof-exact-quote-occurrence-v2"
QUOTE_INSTRUCTION = """For each policy citation, copy an exact quote from one named source.
Python will resolve it to original source offsets. Omit occurrence, or set it to null, when
the quote uniquely identifies a span in that source. For repeated text prefer a longer exact
quote that distinguishes the intended location. Otherwise cite the occurrence ID of the
starting unit, using the supplied catalogue for that source. Do not count lines or calculate offsets.
Catalogue rows contain [occurrence ID, start, end, heading IDs, list start ID or null].
An occurrence ID belongs only to its named source. A quote may span several units.
Question and scenario spans retain their original schema."""


class BindingError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason.replace("_", " "))


class QuoteRef(Strict):
    source: str
    quote: Text
    occurrence: Annotated[str, Field(pattern=r"^u[0-9]{4,8}$")] | None = None


class LocatedComparison(Comparison):
    threshold: QuoteRef


LocatedFact = Annotated[Reported | LocatedComparison | Unknown, Field(discriminator="kind")]


class LocatedRule(Rule):
    source: Annotated[list[QuoteRef], Field(min_length=1, max_length=6)]


class LocatedInventory(Inventory):
    source: Annotated[list[QuoteRef], Field(min_length=1, max_length=6)]


class LocatedProposal(Proposal):
    facts: Annotated[dict[Identifier, LocatedFact], Field(max_length=MAX_FACTS)]
    rules: Annotated[list[LocatedRule], Field(max_length=MAX_RULES)]
    exhaustive: LocatedInventory | None


class LocatedGrade(Grade):
    evidence: list[QuoteRef] = Field(max_length=4)


def _key(number):
    return f"u{number:04d}"


class SourceCatalogue:
    """Resolve citations against one pinned packet's immutable texts and units."""

    def __init__(self, packet):
        self.packet = packet
        self.texts = {packet["primary_source_id"]: packet["policy"]} | {
            row["candidate_id"]: row["text"] for row in packet["supplemental_evidence"]
        }
        self.units = packet["source_catalogue"]
        self.starts = {source: tuple(row[0] for row in units) for source, units in self.units.items()}

    def wire_packet(self):
        catalogue = {
            source: [[_key(number), start, end, [_key(heading) for heading in headings],
                      _key(list_start) if list_start is not None else None]
                     for number, (start, end, headings, list_start) in enumerate(units, 1)]
            for source, units in self.units.items()
        }
        visible = {key: value for key, value in self.packet.items() if key != "source_catalogue"}
        return visible | {"source_occurrences": catalogue}

    def span(self, ref):
        if ref.source not in self.texts or ref.source not in self.units:
            raise BindingError("unknown_source")
        text = self.texts[ref.source]
        starts = self.starts[ref.source]
        first, last = 0, len(text)
        if ref.occurrence is not None:
            number = int(ref.occurrence[1:])
            if not 1 <= number <= len(starts) or ref.occurrence != _key(number):
                raise BindingError("unknown_occurrence")
            first, last, *_ = self.units[ref.source][number - 1]

        start = text.find(ref.quote, first)
        if not first <= start < last:
            raise BindingError("quote_absent_from_occurrence" if ref.occurrence else "quote_absent_from_source")
        following = text.find(ref.quote, start + 1)
        if first <= following < last:
            raise BindingError("ambiguous_quote_in_occurrence" if ref.occurrence else "ambiguous_quote_in_source")
        first_unit = bisect_right(starts, start)
        last_unit = bisect_right(starts, start + len(ref.quote) - 1)
        return SourceSpan(source=ref.source, quote=ref.quote, first=first_unit, last=last_unit)

    def bind(self, ref):
        """Produce the exact source coordinates consumed by the original executor."""
        span = self.span(ref)
        try:
            return span, _locations(self.packet, span)
        except ValueError as error:
            # This is reachable only for a multi-unit citation whose exact text
            # appears again inside the same range. A longer quote can distinguish it.
            raise BindingError("ambiguous_quote_in_spanned_range") from error


def proposal_request(inputs, baseline):
    packet = SourceCatalogue(build_packet(inputs, baseline))
    prompt = PROMPT.replace("Use source IDs and occurrence numbers\nfrom the catalogue, with exact quotes.",
                            "Cite policy with the exact quotation contract below.")
    return {"instruction": prompt + "\n\n" + QUOTE_INSTRUCTION,
            "schema": LocatedProposal.model_json_schema(), "inputs": packet.wire_packet()}


def _proposal_payload(catalogue, proposal):
    payload = proposal.model_dump()

    def span(ref):
        return catalogue.bind(ref)[0].model_dump()

    for key, fact in proposal.facts.items():
        if isinstance(fact, LocatedComparison):
            payload["facts"][key]["threshold"] = span(fact.threshold)
    for row, rule in zip(payload["rules"], proposal.rules, strict=True):
        row["source"] = [span(ref) for ref in rule.source]
    if proposal.exhaustive is not None:
        payload["exhaustive"]["source"] = [span(ref) for ref in proposal.exhaustive.source]
    return payload


def select_proposal(inputs, baseline, raw, *, capture_status="present"):
    """Use recovered span coordinates with the original semantic validation and fallback."""
    if capture_status != "present":
        return select(inputs, baseline, raw, capture_status=capture_status)
    try:
        proposal = LocatedProposal.model_validate(raw)
        payload = _proposal_payload(SourceCatalogue(build_packet(inputs, baseline)), proposal)
    except (ValidationError, BindingError) as error:
        reason = error.reason if isinstance(error, BindingError) else "proposal_schema"
        return select(inputs, baseline, None, capture_status="invalid") | {"binding_failure": reason}
    return select(inputs, baseline, payload)


def assessment_request(packet, reference, variants):
    grade = LocatedGrade.model_json_schema()
    definitions = grade.pop("$defs")
    prompt = ASSESS.replace("Cite exact source IDs and occurrence numbers.", "Use the exact quotation contract below.")
    return {
        "instruction": prompt + "\n\n" + QUOTE_INSTRUCTION,
        "schema": {"type": "object", "additionalProperties": False, "$defs": definitions,
                   "properties": {key: grade for key in variants}, "required": list(variants)},
        "inputs": SourceCatalogue(packet).wire_packet() | {"reference": reference, "variants": variants},
    }


def validate_grade(packet, raw):
    """Validate a v2 assessment with the original grading and evidence constraints."""
    try:
        grade = LocatedGrade.model_validate(raw)
        catalogue = SourceCatalogue(packet)
        payload = grade.model_dump()
        payload["evidence"] = [catalogue.bind(ref)[0].model_dump() for ref in grade.evidence]
    except (ValidationError, BindingError):
        return None
    return _grade(payload, packet)
