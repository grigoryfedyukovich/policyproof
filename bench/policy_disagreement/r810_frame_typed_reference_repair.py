"""Recover unusable Cedar frames only from independent typed source evidence."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_source_constraints as prior
from . import r810_source_approval_reference_repair as approval
from . import r810_source_missing_rules as rules
from . import r810_source_plural_reference_repair as plural
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-typed-reference-repair-v1"
REPAIRABLE = {"invalid_frame", "source_conflict", "empty"}


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    if type(limit) is not int or not 1 <= limit <= targets.MAX_ASSIGNMENTS:
        raise ValueError("invalid target enumeration limit")
    baseline, current = prior.recover(source, frame, limit=limit)
    original = baseline["enumeration"]
    if original["status"] not in REPAIRABLE:
        return baseline, current
    inventory = reader.sentence_inventory(source)
    incoming = (
        (("prepared", current),)
        if frame == current
        else (("prepared", current), ("submitted", frame))
    )
    attempts, verified = [], []
    for origin, old in incoming:
        for check in (rules.apply, approval.apply, plural.apply):
            candidate, changes = check(old, inventory)
            if not changes or candidate == old:
                continue
            proof = {"input": origin, "changes": changes}
            checked, final = prior.recover(source, candidate, limit=limit)
            enum = checked["enumeration"]
            if enum["status"] != "complete":
                proof["status"] = enum["status"]
            elif final != candidate or set(enum["alternatives"]) != set(
                changes[0]["expected_classes"]
            ):
                proof["status"] = "source_replay_disagrees"
            else:
                proof["status"] = "verified"
                verified.append((origin, candidate, changes, enum))
            attempts.append(proof)
    if not attempts:
        return baseline, current
    receipt = baseline | {
        "typed_reference_repair": {"prior_enumeration": original, "attempts": attempts}
    }
    if not verified or any(item[1] != verified[0][1] for item in verified[1:]):
        receipt["typed_reference_repair"]["status"] = "withheld"
        return receipt, current
    origin, revised, changes, enumeration = verified[0]
    receipt["typed_reference_repair"]["status"] = "verified"
    return receipt | {
        "protocol": PROTOCOL,
        "enumeration": enumeration,
        "changes": [*(baseline["changes"] if origin == "prepared" else []), *changes],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
    }, revised


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, frame = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
