"""Recover source frames using explicit warrant clauses and typed references."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_scoped_source_guard as grants
from . import r89_source_alternatives as targets
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-grounding-v1"
SUSPENSION = re.compile(
    r"(?:the (?P<direct_category>unrestricted|restricted) (?P<direct_action>reading|editing) grant"
    r" is unavailable during suspension|the grant for (?P<action>reading|editing|changing) "
    r"(?P<category>unrestricted|restricted) documents cannot be used during suspension)\.",
    re.IGNORECASE,
)
APPROVAL_NOTE = re.compile(
    r"(?P<action>reading|editing) does not require (?:temporary )?approval\.", re.IGNORECASE
)
DOCUMENT_WAIVER = re.compile(
    r"(?:temporary )?approval clears the (?P<action>reading|editing) restriction "
    r"only if the member owns that document\.",
    re.IGNORECASE,
)
WAIVER_WORDING = re.compile(
    r"(?:temporary )?approval (?:clears|lifts|waives)\b[^.]*\b(?:restriction|barrier|denial|prohibition)\b",
    re.IGNORECASE,
)


def action_of(value):
    return "read" if value.casefold() == "reading" else "edit"


def condition(action, ids, **terms):
    return reader.Condition(action=action, terms=terms, sentence_ids=tuple(ids))


def referenced_by_barriers(frame):
    return {
        barrier.scope.reference
        for barrier in frame.barriers
        if isinstance(barrier.scope, targets.LocalScope)
    }


def unused_references(frame):
    return (
        frame.references.keys()
        - referenced_by_barriers(frame)
        - {waiver.reference for waiver in frame.waivers}
    )


def named(key, inventory, reason):
    return {"sentence": key, "text": inventory[key]["text"], "operation": reason}


def scope_reference(sentence, text):
    proof = targets.SourceReason(sentence_ids=(sentence,), reason=text)
    return targets.TargetReference(
        kind="grant",
        sentence_ids=(sentence,),
        single_target=proof,
        excludes={targets.GLOBAL: proof},
    )


def add_literal_suspension(frame, inventory):
    changes = []
    for key, span in inventory.items():
        phrase = SUSPENSION.fullmatch(span["text"])
        if not phrase:
            continue
        if any(key in item.when.sentence_ids for item in (*frame.barriers, *frame.waivers)):
            continue
        action = action_of(phrase["action"] or phrase["direct_action"])
        restricted = (phrase["category"] or phrase["direct_category"]).casefold() == "restricted"
        eligible = [
            grant
            for grant in frame.grants
            if grant.when.action in {action, "any"}
            and grant.when.terms.get("restricted", restricted) == restricted
        ]
        # The bounded construction is applicable when the matching routes already
        # identify the named category. Preserve every such grant target.
        if not eligible or any(
            grant.when.action != action or "restricted" not in grant.when.terms
            for grant in eligible
        ):
            continue
        ref = f"host-suspension/{key}"
        if ref in frame.references or ref in {
            item.key for item in (*frame.barriers, *frame.grants)
        }:
            continue
        orphaned = {
            alias
            for alias in unused_references(frame)
            if frame.references[alias].kind == "grant"
            and frame.references[alias].sentence_ids == (key,)
        }
        refs = {alias: item for alias, item in frame.references.items() if alias not in orphaned}
        refs[ref] = scope_reference(
            key, "The cited clause names one grant for the action and category."
        )
        barrier = targets.Barrier(
            key=ref,
            when=condition(action, (key,), suspended=True, restricted=restricted),
            scope=targets.LocalScope(kind="reference", reference=ref),
        )
        frame = frame.model_copy(
            update={
                "barriers": (*frame.barriers, barrier),
                "references": refs,
                "unresolved": {
                    sentence: reason
                    for sentence, reason in frame.unresolved.items()
                    if sentence != key
                },
            }
        )
        changes.append(named(key, inventory, "literal_grant_suspension"))
    return frame, changes


def remove_redundant_approval_waivers(frame, inventory):
    changes = []
    for waiver in frame.waivers:
        ids = waiver.when.sentence_ids
        if len(ids) != 1 or ids[0] not in inventory:
            continue
        (key,) = ids
        phrase = APPROVAL_NOTE.fullmatch(inventory[key]["text"])
        if not phrase or key in frame.unresolved:
            continue
        action = action_of(phrase["action"])
        if waiver.when.action != action or waiver.when.terms:
            continue
        active_grants = [grant for grant in frame.grants if grant.when.action in {action, "any"}]
        related = [
            *active_grants,
            *frame.barriers,
            *(item for item in frame.waivers if item != waiver),
        ]
        if not active_grants or any(
            item.when.action in {action, "any"} and "approved" in item.when.terms
            for item in related
        ):
            continue
        replacement = []
        for grant in frame.grants:
            if grant in active_grants:
                cited = tuple(dict.fromkeys((*grant.when.sentence_ids, key)))
                grant = grant.model_copy(
                    update={"when": grant.when.model_copy(update={"sentence_ids": cited})}
                )
            replacement.append(grant)
        frame = frame.model_copy(
            update={
                "grants": tuple(replacement),
                "waivers": tuple(item for item in frame.waivers if item != waiver),
            }
        )
        if waiver.reference in unused_references(frame) and frame.references[
            waiver.reference
        ].sentence_ids == (key,):
            frame = frame.model_copy(
                update={
                    "references": {
                        alias: row
                        for alias, row in frame.references.items()
                        if alias != waiver.reference
                    }
                }
            )
        changes.append(named(key, inventory, "approval_already_independent"))
    return frame, changes


def factor_document_waiver(frame, inventory):
    """Make one explicit owner-only clearance effective on its cited member grant."""
    changes, preceding = [], None
    for key, span in inventory.items():
        previous, preceding = preceding, key
        phrase = DOCUMENT_WAIVER.fullmatch(span["text"])
        if phrase is None or previous is None or key in frame.unresolved:
            continue
        old = grants.parse_grant(inventory[previous]["text"])
        action = action_of(phrase["action"])
        if (
            old is None
            or old.actions != (action,)
            or old.terms.get("member") is not True
            or old.terms.get("restricted") is not False
        ):
            continue
        candidates = [item for item in frame.grants if item.when.action in {action, "any"}]
        if len(candidates) != 1:
            continue
        (grant,) = candidates
        if grant.when != condition(action, (previous,), **old.terms):
            continue
        barriers = [item for item in frame.barriers if key in item.when.sentence_ids]
        waivers = [item for item in frame.waivers if key in item.when.sentence_ids]
        if len(barriers) != 1 or len(frame.barriers) != 1 or len(waivers) != 1:
            continue
        (barrier,), (waiver,) = barriers, waivers
        needed = {"approved": True, "owner": True}
        extras = {name: value for name, value in waiver.when.terms.items() if name not in needed}
        if (
            barrier.when != condition(action, (key,), restricted=True)
            or not isinstance(barrier.scope, reader.GlobalScope)
            or barrier.scope.sentence_ids != (key,)
            or waiver.when.action != action
            or waiver.when.sentence_ids != (key,)
            or not needed.items() <= waiver.when.terms.items()
            or not extras.items() <= old.terms.items()
            or any(item != waiver and item.reference == waiver.reference for item in frame.waivers)
            or waiver.reference in referenced_by_barriers(frame)
        ):
            continue
        old_ref = frame.references.get(waiver.reference)
        if (
            old_ref is not None
            and old_ref.kind == "barrier"
            and (old_ref.excludes or old_ref.sentence_ids != (key,))
        ):
            continue
        if old_ref is not None and (
            old_ref.sentence_ids != (key,) or grant.key in old_ref.excludes
        ):
            continue
        if not old_ref and waiver.reference != barrier.key:
            continue
        grant_ref, barrier_ref = f"host-document-grant/{key}", f"host-document-waiver/{key}"
        if {grant_ref, barrier_ref} & frame.references.keys():
            continue
        grant_frame = scope_reference(
            key, "The reading or editing restriction belongs to the preceding member grant."
        )
        proof = targets.SourceReason(
            sentence_ids=(key,), reason="Approval clears the cited document restriction alone."
        )
        barrier_frame = targets.TargetReference(
            kind="barrier",
            sentence_ids=(key,),
            single_target=proof,
            excludes={item.key: proof for item in frame.barriers if item.key != barrier.key},
        )
        frame = frame.model_copy(
            update={
                "grants": tuple(
                    item.model_copy(
                        update={
                            "when": condition(
                                action,
                                (previous,),
                                **{
                                    name: value
                                    for name, value in old.terms.items()
                                    if name != "restricted"
                                },
                            )
                        }
                    )
                    if item == grant
                    else item
                    for item in frame.grants
                ),
                "barriers": tuple(
                    item.model_copy(
                        update={"scope": targets.LocalScope(kind="reference", reference=grant_ref)}
                    )
                    if item == barrier
                    else item
                    for item in frame.barriers
                ),
                "waivers": tuple(
                    item.model_copy(update={"reference": barrier_ref}) if item == waiver else item
                    for item in frame.waivers
                ),
                "references": {
                    alias: row
                    for alias, row in frame.references.items()
                    if alias != waiver.reference
                }
                | {grant_ref: grant_frame, barrier_ref: barrier_frame},
            }
        )
        changes.append(named(key, inventory, "factor_cited_document_clearance"))
    return frame, changes


def bind_open_waivers(frame, inventory):
    """Recover a miswired reference by retaining all eligible barriers."""
    changes = []
    barrier_keys = {item.key for item in frame.barriers}
    grant_keys = {item.key for item in frame.grants}
    if not barrier_keys:
        return frame, changes
    refs = frame.references.copy()
    scopes = referenced_by_barriers(frame)
    for key in sorted({waiver.reference for waiver in frame.waivers}):
        ref = refs.get(key)
        conditions = [item.when for item in frame.waivers if item.reference == key]
        cites = tuple(
            dict.fromkeys(sentence for item in conditions for sentence in item.sentence_ids)
        )
        if (
            key in scopes
            or len(cites) != 1
            or cites[0] not in inventory
            or not WAIVER_WORDING.match(inventory[cites[0]]["text"])
            or not all(item.terms.get("approved") is True for item in conditions)
        ):
            continue
        reason = None
        if ref is None and key in barrier_keys:
            reason = "open_barrier_reference_for_named_barrier"
        elif ref is not None and ref.kind == "grant" and ref.sentence_ids == cites:
            reason = "open_barrier_reference_for_mistyped_waiver"
        elif ref is not None and ref.kind == "barrier" and ref.sentence_ids == cites:
            invalid = ref.excludes.keys() - barrier_keys
            if invalid and invalid <= grant_keys:
                refs[key] = ref.model_copy(
                    update={
                        "excludes": {
                            id_: item for id_, item in ref.excludes.items() if id_ in barrier_keys
                        }
                    }
                )
                changes.append(named(cites[0], inventory, "drop_cross_kind_barrier_exclusions"))
        if reason:
            refs[key] = targets.TargetReference(kind="barrier", sentence_ids=cites)
            changes.append(named(cites[0], inventory, reason))
    return frame.model_copy(update={"references": refs}), changes


def frame_status(source, frame, limit):
    try:
        verified = targets.SourceFrame.model_validate(frame.model_dump(mode="json"))
        return targets.enumerate_readings(source, verified, limit=limit)
    except (ValueError, KeyError, RecursionError) as error:
        return {"status": "invalid_frame", "error": str(error), "alternatives": {}}


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    """Recover unusable frames while retaining any already usable source readings."""
    before = frame_status(source, frame, limit)
    result = {
        "protocol": PROTOCOL,
        "frame_sha256": digest(stable(frame.model_dump(mode="json"))),
        "before": before["status"],
        "changes": [],
        "enumeration": before,
    }
    if before["status"] in {"complete", "truncated"}:
        return result, frame
    inventory = reader.sentence_inventory(source)
    prepared = frame
    for transform in (
        add_literal_suspension,
        remove_redundant_approval_waivers,
        factor_document_waiver,
        bind_open_waivers,
    ):
        prepared, changes = transform(prepared, inventory)
        result["changes"].extend(changes)
    if result["changes"]:
        result["recovered_sha256"] = digest(stable(prepared.model_dump(mode="json")))
        result["enumeration"] = frame_status(source, prepared, limit)
    return result, prepared


def reviews(root, source):
    """Read attested frame replies and preserve failed reconstructions per slot."""
    seal, evidence, frames = captured.reviews(root, source)
    usable = {}
    for key, raw in frames.items():
        result, prepared = recover(source, raw)
        enumeration = result["enumeration"]
        evidence[key]["grounding"] = result
        if enumeration["status"] == "complete":
            usable[key] = prepared
    return seal, evidence, usable
