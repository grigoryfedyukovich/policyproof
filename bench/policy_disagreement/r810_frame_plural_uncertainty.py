"""Resolve source-grounded doubts about an explicit plural Cedar construction."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_approval_exception as prior
from . import r810_frame_document as document
from . import r810_frame_grounding as grounded
from . import r810_frame_reference_recovery as references
from . import r810_frame_scope as scope
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r810-frame-plural-uncertainty-v1"
GRANT_DOUBT = re.compile(
    r"but does not (?:specify|make clear) whether (?:this|it) (?:creates|states) a grant, "
    r"overrides the restriction, or both\."
)
APPROVAL_DOUBT = re.compile(
    r"but does not state who is approved(?: or otherwise define the applicability of approval)?\."
)


def normalize(text):
    return " ".join(text.casefold().split())


def resolve_note(frame, inventory, clearance, independent):
    if len(frame.unresolved) != 1:
        return None
    ((key, wording),) = frame.unresolved.items()
    note = normalize(wording)
    clearance_text = normalize(inventory[clearance]["text"]).removesuffix(".")
    independent_text = normalize(inventory[independent]["text"]).removesuffix(".")
    prefix = f"the sentence specifies that {clearance_text}, "
    if (
        key == clearance
        and note.startswith(prefix)
        and APPROVAL_DOUBT.fullmatch(note[len(prefix) :])
    ):
        return grounded.named(clearance, inventory, "resolve_clearance_request_approval") | {
            "original_key": key,
            "approved_meaning": reader.CEDAR_VOCABULARY["approved"],
        }
    prefix = f"the source says {independent_text} "
    if (
        (key == independent or key not in inventory)
        and note.startswith(prefix)
        and GRANT_DOUBT.fullmatch(note.removeprefix(prefix))
    ):
        return grounded.named(independent, inventory, "resolve_later_independent_grant_role") | {
            "original_key": key
        }
    return None


def independent_grant(frame, inventory, sentence):
    literal = document.literal_grant(inventory[sentence]["text"])
    late = [item for item in frame.grants if item.when.sentence_ids == (sentence,)]
    if literal is None or len(literal.actions) != 1 or len(late) != 1:
        return None
    (grant,) = late
    (action,) = literal.actions
    expected = grounded.condition(action, (sentence,), **literal.terms)
    bare = grounded.condition(
        action,
        (sentence,),
        **{key: value for key, value in literal.terms.items() if key != "restricted"},
    )
    if grant.when not in (expected, bare):
        return None
    return grant, expected


def wire_references(frame, inventory, barrier, waiver, restriction, clearance):
    refs = frame.references.copy()
    changes = []
    if isinstance(barrier.scope, reader.GlobalScope):
        alias = references.unique_unused_reference(frame, "grant", restriction)
        if alias is None or barrier.scope.sentence_ids != (restriction,):
            return None
        barrier = barrier.model_copy(
            update={"scope": targets.LocalScope(kind="reference", reference=alias)}
        )
        changes.append(
            grounded.named(restriction, inventory, "attach_cited_plural_scope_reference")
            | {"reference": alias}
        )
    else:
        alias = barrier.scope.reference
    if alias == waiver.reference or refs.keys() != {alias, waiver.reference}:
        return None
    ref = refs[waiver.reference]
    if not references.cited_reference(ref, "barrier", clearance, {alias, barrier.key}):
        return None
    if alias in ref.excludes and alias != barrier.key:
        # The grant-scope alias is outside the waiver's barrier namespace.
        refs[waiver.reference] = ref.model_copy(
            update={
                "excludes": {key: proof for key, proof in ref.excludes.items() if key != alias},
            }
        )
        changes.append(
            grounded.named(clearance, inventory, "remove_scope_alias_from_clearance_exclusions")
            | {"excluded_alias": alias}
        )
    if not references.cited_reference(
        refs[alias], "grant", restriction, {item.key for item in frame.grants} | {targets.GLOBAL}
    ):
        return None
    return barrier, refs, changes


def repair(frame, inventory):
    order = list(inventory)
    if (
        len(order) < 5
        or set(order[5:]) - set(reader.host_notes(inventory))
        or len(frame.grants) != 3
        or len(frame.barriers) != 1
        or len(frame.waivers) != 1
    ):
        return None
    first, second, restriction, clearance, independent = order[:5]
    phrase = scope.WAIVER.fullmatch(inventory[clearance]["text"])
    if not scope.BOTH.fullmatch(inventory[restriction]["text"]) or phrase is None:
        return None
    left = scope.grant_for(first, inventory, frame)
    right = scope.grant_for(second, inventory, frame)
    late = independent_grant(frame, inventory, independent)
    if (
        left is None
        or right is None
        or late is None
        or {left.when.action, right.when.action} != {"edit", "read"}
    ):
        return None
    (barrier,), (waiver,) = frame.barriers, frame.waivers
    action = grounded.action_of(phrase["action"])
    if barrier.when != grounded.condition(
        "any", (restriction,), restricted=True
    ) or waiver.when != grounded.condition(action, (clearance,), approved=True):
        return None
    resolution = resolve_note(frame, inventory, clearance, independent)
    if resolution is None:
        return None
    wired = wire_references(frame, inventory, barrier, waiver, restriction, clearance)
    if wired is None:
        return None
    local, refs, changes = wired
    grant, expected = late
    if grant.when != expected:
        changes.append(
            grounded.named(independent, inventory, "restore_independent_grant_document_category")
            | {
                "grant": grant.key,
                "restricted": expected.terms["restricted"],
            }
        )
    prepared = frame.model_copy(
        update={
            "grants": tuple(
                item.model_copy(update={"when": expected}) if item is grant else item
                for item in frame.grants
            ),
            "barriers": (local,),
            "references": refs,
            "unresolved": {},
        }
    )
    revised, bound = scope.bind_both_grants(prepared, inventory)
    if not bound:
        return None
    preceding = targets.matching(left.when) | targets.matching(right.when)
    independent_profiles = targets.matching(expected)
    blocked = targets.matching(barrier.when) - targets.matching(waiver.when)
    expected_profiles = (preceding - blocked) | independent_profiles
    global_profiles = (preceding | independent_profiles) - blocked
    expected_vector = "".join(
        "1" if i in expected_profiles else "0" for i in range(len(cedar_domain().rows))
    )
    return (
        revised,
        [resolution, *changes, *bound],
        expected_vector,
        sorted(expected_profiles - global_profiles),
    )


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    before, current = prior.recover(source, frame, limit=limit)
    if before["enumeration"]["status"] != "invalid_frame" or not frame.unresolved:
        return before, current
    proposal = repair(frame, reader.sentence_inventory(source))
    if proposal is None:
        return before, current
    localized, changes, expected, preserved = proposal
    verified, revised = prior.recover(source, localized, limit=limit)
    checked = verified["enumeration"]
    if (
        checked["status"] != "complete"
        or set(checked["alternatives"]) != {expected}
        or revised != localized
    ):
        return before | {
            "plural_uncertainty_attempt": {"status": checked["status"], "changes": changes}
        }, current
    return verified | {
        "protocol": PROTOCOL,
        "before": before["before"],
        "frame_sha256": before["frame_sha256"],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "changes": [*changes, *verified["changes"]],
        "plural_uncertainty_check": {
            "status": "verified",
            "profiles": len(expected),
            "independent_permissions_lost_if_global": preserved,
        },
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
