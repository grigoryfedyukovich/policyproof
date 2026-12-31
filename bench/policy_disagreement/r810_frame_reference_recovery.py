"""Recover miswired plural Cedar references from exact source anchors."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_document as document
from . import r810_frame_grounding as grounded
from . import r810_frame_literal_grant as prior
from . import r810_frame_scope as scope
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-reference-recovery-v1"


def unique_unused_reference(frame, kind, sentence):
    candidates = [
        key
        for key in grounded.unused_references(frame)
        if frame.references[key].kind == kind and frame.references[key].sentence_ids == (sentence,)
    ]
    return candidates[0] if len(candidates) == 1 else None


def cited_reference(reference, kind, sentence, targets_):
    if (
        reference is None
        or reference.kind != kind
        or reference.sentence_ids != (sentence,)
        or reference.excludes.keys() - targets_
    ):
        return False
    reasons = list(reference.excludes.values())
    if reference.single_target is not None:
        reasons.append(reference.single_target)
    return all(reason.sentence_ids == (sentence,) for reason in reasons)


def exact_later_grants(frame, inventory, approval):
    order = list(inventory)
    following = order[order.index(approval) + 1 :]
    notes = set(reader.host_notes(inventory))
    declared = [item for item in frame.grants if item.when.sentence_ids[0] in following]
    if len(declared) != len(set(following) - notes):
        return False
    for sentence in following:
        if sentence in notes:
            continue
        clause = document.literal_grant(inventory[sentence]["text"])
        grants = [item for item in declared if sentence in item.when.sentence_ids]
        if clause is None or len(clause.actions) != 1 or len(grants) != 1:
            return False
        expected = grounded.condition(clause.actions[0], (sentence,), **clause.terms)
        if grants[0].when != expected:
            return False
    return True


def separate_shared_reference(frame, alias, restriction, approval):
    shared = frame.references.get(alias)
    waiver_alias = f"host-recovered-plural-clearance/{approval}"
    if (
        shared is None
        or len(shared.sentence_ids) != 2
        or set(shared.sentence_ids) != {restriction, approval}
        or shared.single_target is not None
        or shared.excludes
        or waiver_alias in frame.references
        or waiver_alias in {item.key for item in (*frame.grants, *frame.barriers)}
    ):
        return None, {}
    return waiver_alias, {
        alias: targets.TargetReference(kind="grant", sentence_ids=(restriction,)),
        waiver_alias: targets.TargetReference(kind="barrier", sentence_ids=(approval,)),
    }


def repair_plural_references(frame, inventory):
    if frame.unresolved or len(frame.barriers) != 1 or len(frame.waivers) != 1:
        return frame, []
    (barrier,), (waiver,) = frame.barriers, frame.waivers
    if len(barrier.when.sentence_ids) != 1 or len(waiver.when.sentence_ids) != 1:
        return frame, []
    (restriction,), (approval,) = barrier.when.sentence_ids, waiver.when.sentence_ids
    if (
        restriction not in inventory
        or approval not in inventory
        or not scope.BOTH.fullmatch(inventory[restriction]["text"])
        or not scope.WAIVER.fullmatch(inventory[approval]["text"])
        or not exact_later_grants(frame, inventory, approval)
    ):
        return frame, []
    refs = frame.references.copy()
    changes = []
    waiver_alias = waiver.reference
    if isinstance(barrier.scope, reader.GlobalScope):
        scope_alias = unique_unused_reference(frame, "grant", restriction)
        if scope_alias is None or barrier.scope.sentence_ids != (restriction,):
            return frame, []
        changes.append(
            grounded.named(restriction, inventory, "attach_cited_plural_scope_reference")
            | {"reference": scope_alias}
        )
    else:
        scope_alias = barrier.scope.reference
    if scope_alias == waiver_alias:
        waiver_alias, split = separate_shared_reference(frame, scope_alias, restriction, approval)
        if waiver_alias is None:
            return frame, []
        refs.update(split)
        changes.append(
            grounded.named(approval, inventory, "separate_plural_scope_and_clearance_references")
            | {
                "scope_reference": scope_alias,
                "clearance_reference": waiver_alias,
            }
        )
    elif waiver_alias not in refs:
        waiver_alias = unique_unused_reference(frame, "barrier", approval)
        if waiver_alias is None:
            return frame, []
        changes.append(
            grounded.named(approval, inventory, "attach_cited_plural_clearance_reference")
            | {
                "original_reference": waiver.reference,
                "reference": waiver_alias,
            }
        )
    if (
        not changes
        or not cited_reference(
            refs.get(scope_alias),
            "grant",
            restriction,
            {item.key for item in frame.grants} | {targets.GLOBAL},
        )
        or not cited_reference(refs.get(waiver_alias), "barrier", approval, {barrier.key})
    ):
        return frame, []
    wired = frame.model_copy(
        update={
            "barriers": (
                barrier.model_copy(
                    update={"scope": targets.LocalScope(kind="reference", reference=scope_alias)}
                ),
            ),
            "waivers": (waiver.model_copy(update={"reference": waiver_alias}),),
            "references": refs,
        }
    )
    checked, bound = scope.bind_both_grants(wired, inventory)
    return (checked, [*changes, *bound]) if bound else (frame, [])


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    before, current = prior.recover(source, frame, limit=limit)
    if before["enumeration"]["status"] != "invalid_frame":
        return before, current
    proposal, changes = repair_plural_references(current, reader.sentence_inventory(source))
    if not changes:
        return before, current
    verified, revised = prior.recover(source, proposal, limit=limit)
    if verified["enumeration"]["status"] != "complete":
        return before | {
            "reference_repair_attempt": {
                "status": verified["enumeration"]["status"],
                "changes": changes,
            }
        }, current
    return verified | {
        "protocol": PROTOCOL,
        "before": before["before"],
        "frame_sha256": before["frame_sha256"],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "changes": [*before["changes"], *changes, *verified["changes"]],
        "original_reference_error": before["enumeration"]["error"],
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
