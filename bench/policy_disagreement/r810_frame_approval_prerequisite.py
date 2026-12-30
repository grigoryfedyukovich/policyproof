"""Recover a literal approval prerequisite encoded as an approval-only waiver."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_roles as roles
from . import r810_frame_scope_preservation as prior
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-approval-prerequisite-v1"


def exclusive_waiver_reference(frame, waiver, sentence):
    key = waiver.reference
    reference = frame.references.get(key)
    if (
        reference is None
        or reference.kind != "barrier"
        or reference.sentence_ids != (sentence,)
        or any(item is not waiver and item.reference == key for item in frame.waivers)
        or key in grounded.referenced_by_barriers(frame)
    ):
        return False
    reasons = list(reference.excludes.values())
    if reference.single_target is not None:
        reasons.append(reference.single_target)
    return all(reason.sentence_ids == (sentence,) for reason in reasons)


def move_prerequisites(frame, inventory):
    changes = []
    for sentence, span in inventory.items():
        if sentence in frame.unresolved or roles.EVEN_UNAPPROVED.search(span["text"]):
            continue
        recognized = roles.require_approval(span["text"])
        if recognized is None or recognized[1].get("approved") is not True:
            continue
        action, terms = recognized
        grants = [item for item in frame.grants if sentence in item.when.sentence_ids]
        waivers = [item for item in frame.waivers if sentence in item.when.sentence_ids]
        if len(grants) != 1 or len(waivers) != 1:
            continue
        if any(sentence in item.when.sentence_ids for item in frame.barriers):
            continue
        (grant,), (waiver,) = grants, waivers
        desired = grounded.condition(action, (sentence,), **terms)
        bare = grounded.condition(
            action, (sentence,), **{key: value for key, value in terms.items() if key != "approved"}
        )
        if (
            grant.when not in (desired, bare)
            or waiver.when.action != action
            or waiver.when.sentence_ids != (sentence,)
            or waiver.when.terms.keys() != {"approved"}
            or not exclusive_waiver_reference(frame, waiver, sentence)
        ):
            continue
        frame = frame.model_copy(
            update={
                "grants": tuple(
                    item.model_copy(update={"when": desired}) if item is grant else item
                    for item in frame.grants
                ),
                "waivers": tuple(item for item in frame.waivers if item is not waiver),
                "references": {
                    key: value for key, value in frame.references.items() if key != waiver.reference
                },
            }
        )
        changes.append(
            grounded.named(sentence, inventory, "move_approval_prerequisite_from_waiver_to_grant")
            | {
                "grant": grant.key,
                "removed_reference": waiver.reference,
                "waiver_approved": waiver.when.terms["approved"],
            }
        )
    return frame, changes


def permitted_by_binding(enumeration, removed=()):
    """Find permits shared by all readings of each surviving binding."""
    permits = {}
    for vector, entry in enumeration["alternatives"].items():
        profiles = {index for index, bit in enumerate(vector) if bit == "1"}
        for row in entry["readings"]:
            key = stable(
                {name: value for name, value in row["bindings"].items() if name not in removed}
            )
            permits[key] = permits.get(key, profiles) & profiles
    return permits


def check_monotonicity(before, after, changes):
    if after["status"] != "complete":
        return {"status": "unverified_rewrite", "rewrite_status": after["status"]}
    removed = {change["removed_reference"] for change in changes}
    old = permitted_by_binding(before, removed)
    new = permitted_by_binding(after)
    if old.keys() != new.keys():
        return {"status": "compatible_bindings_changed"}
    added = sorted(set().union(*(new[key] - old[key] for key in new)))
    return {"status": "new_permissions" if added else "non_expanding", "added_profiles": added}


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    if not frame.waivers:
        return prior.recover(source, frame, limit=limit)
    prepared, changes = move_prerequisites(frame, reader.sentence_inventory(source))
    if not changes:
        return prior.recover(source, frame, limit=limit)
    original = grounded.frame_status(source, frame, limit)
    if original["status"] == "truncated":
        return prior.recover(source, frame, limit=limit)
    receipt, revised = prior.recover(source, prepared, limit=limit)
    proof = {"status": "source_repair", "original_status": original["status"]}
    if original["status"] == "complete":
        proof = check_monotonicity(original, receipt["enumeration"], changes)
        if proof["status"] != "non_expanding":
            receipt, revised = prior.recover(source, frame, limit=limit)
            return receipt | {"approval_prerequisite_check": proof}, revised
    return receipt | {
        "protocol": PROTOCOL,
        "before": original["status"],
        "frame_sha256": digest(stable(frame.model_dump(mode="json"))),
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "changes": [*changes, *receipt["changes"]],
        "approval_prerequisite_check": proof,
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
