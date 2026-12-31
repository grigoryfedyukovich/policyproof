"""Replay independent Cedar source constraints on the same typed review."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_plural_uncertainty as prior
from . import r810_source_clause_roles as roles
from . import r810_source_quantified_groups as groups
from . import r810_source_waiver_targets as waivers
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-source-constraints-v1"
STAGES = {
    "roles": roles.apply,
    "waivers": waivers.apply,
    "groups": groups.apply,
}


def verify_narrowing(before, after, old_frame, new_frame):
    """Require each remaining decision and its existing bindings to be previously possible."""
    unchanged = {
        key for key, ref in old_frame.references.items() if new_frame.references.get(key) == ref
    }
    for vector, alternative in after["alternatives"].items():
        previous = before["alternatives"].get(vector)
        if previous is None:
            return {"status": "new_decision_class"}
        if any(
            not any(
                all(old["bindings"][key] == row["bindings"][key] for key in unchanged)
                for old in previous["readings"]
            )
            for row in alternative["readings"]
        ):
            return {"status": "new_binding_for_decision_class"}
    return {
        "status": "verified",
        "prior_decision_classes": len(before["alternatives"]),
        "remaining_decision_classes": len(after["alternatives"]),
    }


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS, stages=tuple(STAGES)):
    """Preserve unavailable slots and retain evidence for verified or held proposals."""
    selected = set(stages)
    if selected - STAGES.keys():
        raise ValueError("unknown Cedar source constraint")
    result, current = prior.recover(source, frame, limit=limit)
    if not selected or result["enumeration"]["status"] != "complete":
        return result, current
    inventory = reader.sentence_inventory(source)
    for stage, apply in STAGES.items():
        if stage not in selected:
            continue
        candidate, changes = apply(current, inventory)
        if not changes:
            continue
        result = result | {"protocol": PROTOCOL}
        if candidate == current:
            proof = {"status": "withheld"}
        else:
            tested = grounded.frame_status(source, candidate, limit)
            before = result["enumeration"]
            if tested["status"] != "complete":
                proof = {"status": tested["status"]}
            elif stage == "roles":
                proof = roles.verify_effect(before, tested, inventory, changes[0])
            else:
                proof = verify_narrowing(before, tested, current, candidate)
            if proof["status"] == "verified":
                result["enumeration"] = tested
                result["changes"] = [*result["changes"], *changes]
                result["recovered_sha256"] = digest(stable(candidate.model_dump(mode="json")))
                current = candidate
        result.setdefault("source_constraints", {})[stage] = {"changes": changes, "check": proof}
        if stage == "roles" and proof["status"] != "verified":
            provisional = result["enumeration"]
            result["source_constraints"][stage]["provisional"] = provisional
            result["enumeration"] = provisional | {"status": "source_conflict", "alternatives": {}}
            break
    return result, current


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, frame = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
