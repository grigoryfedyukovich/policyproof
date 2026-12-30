"""Replay surviving per-request decisions from sealed Cedar source reviews."""

from __future__ import annotations

from . import r88_context as context
from . import r88_reader_contract as reader
from .r88_replay import REVIEWERS

PROFILE_COUNT = len(context.PROFILES)
USABLE = frozenset({"accepted", "complete", "incomplete"})


def reading_vectors(source, evidence):
    """Evaluate validated readings, retaining unknowns and original source links."""
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    compiled, records = [], {}
    for slot in REVIEWERS:
        item = evidence[slot]
        if item["status"] not in USABLE:
            continue
        reply = reader.REPLY.validate_python(item["reply"])
        if not isinstance(reply, reader.Reviewed):
            raise ValueError("usable evidence must contain readings")
        for reading in reply.readings:
            name = f"{slot}/{reading.name}"
            if name in records:
                raise ValueError("duplicate validated reading name")
            compiled.append(reader.compile_reading(reading, name, inventory, labels))
            records[name] = reading.model_dump(mode="json") | {"reviewer": slot}

    if not compiled:
        return records
    profiles = context.PROFILES
    indices = {profile: index for index, profile in enumerate(profiles)}
    vectors = {name: ["?"] * PROFILE_COUNT for name in records}
    for assumed, symbol in ((False, "1"), (True, "0")):
        audit = context.audit(labels, tuple(compiled), dict.fromkeys(profiles, assumed))
        for witness in audit.contradictions:
            vectors[witness.reading][indices[witness.profile]] = symbol
    return {name: record | {"vector": "".join(vectors[name])} for name, record in records.items()}


def observed_disputes(candidate, readings):
    """Return every known contradiction, even when a reading is incomplete."""
    return [
        index
        for index, decision in enumerate(candidate)
        if any(reading["vector"][index] not in {"?", decision} for reading in readings.values())
    ]


def local_decisions(candidate, readings, *, incomplete=()):
    """Classify agreement relative to retained readings under a required evidence gate.

    Diagnostic witnesses remain visible under incomplete evidence. The source
    readings are supplied by the historical replay, and agreement does not
    imply that they contain all source-supported alternatives.
    """
    if len(candidate) != PROFILE_COUNT or set(candidate) - {"0", "1"}:
        raise ValueError("expected one candidate decision per profile")
    for reading in readings.values():
        vector = reading["vector"]
        if len(vector) != PROFILE_COUNT or set(vector) - {"0", "1", "?"}:
            raise ValueError("invalid source reading decision vector")
    if not readings:
        incomplete = (*incomplete, "no_readings")
    if any("?" in reading["vector"] or reading["unresolved"] for reading in readings.values()):
        incomplete = (*incomplete, "unresolved_reading")

    profiles = []
    for index, decision in enumerate(candidate):
        permits, denials = [], []
        for name, reading in readings.items():
            observed = reading["vector"][index]
            if observed == "1":
                permits.append(name)
            elif observed == "0":
                denials.append(name)
        opposing = denials if decision == "1" else permits
        disagreement = bool(permits and denials)
        if incomplete:
            disposition = "incomplete_evidence"
        elif disagreement:
            disposition = "reader_disagreement"
        elif opposing:
            disposition = "candidate_conflict"
        else:
            disposition = "agrees_with_retained_readings"
        profiles.append(
            {
                "index": index,
                "candidate": decision,
                "local": disposition,
                "reader_disagreement": disagreement,
                "permit_readings": permits,
                "deny_readings": denials,
                "contradicting_readings": opposing,
            }
        )
    return {"incomplete": sorted(set(incomplete)), "profiles": profiles}
