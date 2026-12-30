"""Keep approval independence on the cited grant without clearing another rule."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_document as document
from . import r810_frame_grounding as grounded
from . import r810_frame_roles as roles
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-approval-v1"


def remove_unapproved_waivers(frame, inventory):
    """Remove the exact waiver encoding of an already complete independent grant."""
    changes = []
    for sentence, span in inventory.items():
        if sentence in frame.unresolved or not roles.EVEN_UNAPPROVED.search(span["text"]):
            continue
        literal = roles.require_approval(span["text"])
        if literal is None:
            continue
        action, terms = literal
        if "approved" in terms:
            continue
        desired = grounded.condition(action, (sentence,), **terms)
        grants = [item for item in frame.grants if sentence in item.when.sentence_ids]
        waivers = [item for item in frame.waivers if sentence in item.when.sentence_ids]
        if len(grants) != 1 or grants[0].when != desired or len(waivers) != 1:
            continue
        if any(sentence in item.when.sentence_ids for item in frame.barriers):
            continue
        (waiver,) = waivers
        key = waiver.reference
        reference = frame.references.get(key)
        if (
            waiver.when != grounded.condition(action, (sentence,), **terms, approved=False)
            or reference is None
            or reference.kind != "barrier"
            or reference.sentence_ids != (sentence,)
            or any(item.reference == key and item != waiver for item in frame.waivers)
            or key in grounded.referenced_by_barriers(frame)
        ):
            continue
        reasons = [*reference.excludes.values()]
        if reference.single_target is not None:
            reasons.append(reference.single_target)
        if any(reason.sentence_ids != (sentence,) for reason in reasons):
            continue
        eligible_without_approval = targets.matching(waiver.when)
        if any(
            "approved" in barrier.when.terms
            and eligible_without_approval & targets.matching(barrier.when)
            for barrier in frame.barriers
        ):
            # This wording could lift an independently stated approval requirement.
            continue
        frame = frame.model_copy(
            update={
                "waivers": tuple(item for item in frame.waivers if item is not waiver),
                "references": {
                    name: item for name, item in frame.references.items() if name != key
                },
            }
        )
        changes.append(
            grounded.named(sentence, inventory, "remove_waiver_from_approval_independent_grant")
            | {"grant": grants[0].key, "removed_reference": key}
        )
    return frame, changes


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    if not frame.waivers:
        return document.recover(source, frame, limit=limit)
    prepared, changes = remove_unapproved_waivers(frame, reader.sentence_inventory(source))
    if not changes:
        return document.recover(source, frame, limit=limit)
    original = grounded.frame_status(source, frame, limit)
    if original["status"] == "truncated":
        return document.recover(source, frame, limit=limit)
    result, revised = document.recover(source, prepared, limit=limit)
    return result | {
        "protocol": PROTOCOL,
        "before": original["status"],
        "frame_sha256": digest(stable(frame.model_dump(mode="json"))),
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "changes": [*changes, *result["changes"]],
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
