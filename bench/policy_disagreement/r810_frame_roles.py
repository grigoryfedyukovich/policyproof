"""Check source roles and scope cardinality even on complete Cedar frames."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_scoped_source_guard as grant_parser
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_scope as prior
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-roles-v1"
PRE_APPROVAL = re.compile(
    r"(?P<actor>[^.,]+?) with (?:temporary )?approval may (?P<activity>[^.,]+)\.", re.IGNORECASE
)
POST_APPROVAL = re.compile(r" (?:only )?with (?:temporary )?approval\.$", re.IGNORECASE)
EVEN_UNAPPROVED = re.compile(r" even without (?:temporary )?approval\.$", re.IGNORECASE)
NEITHER_PERMISSION = re.compile(
    r"neither of those permissions survives a restricted document\.", re.IGNORECASE
)


def require_approval(text):
    if match := PRE_APPROVAL.fullmatch(text):
        text = f"{match['actor']} may {match['activity']} with approval."
    if POST_APPROVAL.search(text):
        literal = grant_parser.parse_grant(text)
    elif EVEN_UNAPPROVED.search(text):
        literal = grant_parser.parse_grant(EVEN_UNAPPROVED.sub(".", text))
    else:
        return None
    if literal is None or len(literal.actions) != 1:
        return None
    return literal.actions[0], literal.terms


def clear_unresolved(frame, sentence):
    return {key: note for key, note in frame.unresolved.items() if key != sentence}


def fix_grant_approval(frame, inventory):
    """Keep a literal grant's approval condition on the eligibility predicate."""
    changes, issues = [], []
    for key, span in inventory.items():
        recognized = require_approval(span["text"])
        if recognized is None:
            continue
        action, terms = recognized
        desired = grounded.condition(action, (key,), **terms)
        waivers = [item for item in frame.waivers if key in item.when.sentence_ids]
        anchored = [item for item in frame.grants if key in item.when.sentence_ids]
        if not waivers and not anchored:
            continue
        if not waivers and any(item.when.sentence_ids != (key,) for item in anchored):
            continue  # A multi-sentence grant can include separately sourced qualifications.
        if not waivers and any(key in item.when.sentence_ids for item in frame.barriers):
            continue  # A reader can soundly factor a prerequisite into a local barrier.
        matches = [item for item in anchored if item.when == desired]
        if not waivers and matches == anchored:
            continue
        plain = grounded.condition(
            action, (key,), **{k: v for k, v in terms.items() if k != "approved"}
        )
        bad = grounded.named(key, inventory, "approval_grant_role_conflict")
        if (
            len(anchored) != 1
            or len(waivers) > 1
            or any(key in item.when.sentence_ids for item in frame.barriers)
            or (anchored and anchored[0].when not in (desired, plain))
        ):
            issues.append(bad)
            continue
        refs = frame.references.copy()
        if waivers:
            (waiver,) = waivers
            ref = refs.get(waiver.reference)
            if (
                waiver.when != desired
                or ref is None
                or ref.sentence_ids != (key,)
                or waiver.reference in grounded.referenced_by_barriers(frame)
                or sum(item.reference == waiver.reference for item in frame.waivers) != 1
            ):
                issues.append(bad)
                continue
            del refs[waiver.reference]
        (grant,) = anchored
        frame = frame.model_copy(
            update={
                "grants": tuple(
                    item.model_copy(update={"when": desired}) if item == grant else item
                    for item in frame.grants
                ),
                "waivers": tuple(item for item in frame.waivers if item not in waivers),
                "references": refs,
                "unresolved": clear_unresolved(frame, key),
            }
        )
        changes.append(grounded.named(key, inventory, "approval_is_grant_eligibility"))
    return frame, changes, issues


def finish_approval_notes(frame, inventory):
    frame, changes = grounded.remove_redundant_approval_waivers(frame, inventory)
    issues = []
    for key, span in inventory.items():
        phrase = grounded.APPROVAL_NOTE.fullmatch(span["text"])
        if not phrase:
            continue
        action = grounded.action_of(phrase["action"])
        if any(key in item.when.sentence_ids for item in (*frame.barriers, *frame.waivers)):
            issues.append(
                grounded.named(key, inventory, "approval_note_is_not_a_barrier_or_waiver")
            )
            continue
        if key not in frame.unresolved:
            continue
        applicable = tuple(item for item in frame.grants if item.when.action in {action, "any"})
        rules = (*applicable, *frame.barriers, *frame.waivers)
        if not applicable or any(
            item.when.action in {action, "any"} and "approved" in item.when.terms for item in rules
        ):
            continue
        linked = []
        for item in frame.grants:
            if item in applicable and key not in item.when.sentence_ids:
                item = item.model_copy(
                    update={
                        "when": item.when.model_copy(
                            update={
                                "sentence_ids": (*item.when.sentence_ids, key),
                            }
                        )
                    }
                )
            linked.append(item)
        frame = frame.model_copy(
            update={"grants": tuple(linked), "unresolved": clear_unresolved(frame, key)}
        )
        changes.append(
            grounded.named(key, inventory, "approval_note_confirms_existing_eligibility")
        )
    return frame, changes, issues


def complete_document_clearance(frame, inventory):
    """Supply one missing barrier when the explicit clause proves its role."""
    if frame.barriers or len(frame.waivers) != 1:
        return frame, []
    (waiver,) = frame.waivers
    ids = waiver.when.sentence_ids
    if len(ids) != 1 or ids[0] not in inventory:
        return frame, []
    (key,) = ids
    phrase = grounded.DOCUMENT_WAIVER.fullmatch(inventory[key]["text"])
    if phrase is None:
        return frame, []
    reference = frame.references.get(waiver.reference)
    if reference is None or reference.sentence_ids != ids or reference.excludes:
        return frame, []
    name = f"host-document-block/{key}"
    if name in {item.key for item in frame.grants} or name in frame.references:
        return frame, []
    barrier = targets.Barrier(
        key=name,
        when=grounded.condition(grounded.action_of(phrase["action"]), ids, restricted=True),
        scope=reader.GlobalScope(kind="global", sentence_ids=ids),
    )
    revised, changes = grounded.factor_document_waiver(
        frame.model_copy(update={"barriers": (barrier,)}), inventory
    )
    if not changes:
        return frame, []
    return revised, [grounded.named(key, inventory, "construct_cited_document_barrier"), *changes]


def bind_singular_suspension(frame, inventory):
    """A named local grant scope preserves each compatible target separately."""
    changes, issues = [], []
    for key, span in inventory.items():
        phrase = grounded.SUSPENSION.fullmatch(span["text"])
        if phrase is None:
            continue
        barriers = [item for item in frame.barriers if key in item.when.sentence_ids]
        if not barriers:
            continue
        action = grounded.action_of(phrase["action"] or phrase["direct_action"])
        restricted = (phrase["category"] or phrase["direct_category"]).casefold() == "restricted"
        allowed = grounded.condition(action, (key,), suspended=True, restricted=restricted)
        bare = grounded.condition(action, (key,), suspended=True)
        routes = [
            item
            for item in frame.grants
            if item.when.action in {action, "any"}
            and item.when.terms.get("restricted", restricted) == restricted
        ]
        hold = grounded.named(key, inventory, "unresolved_singular_suspension_scope")
        if (
            len(barriers) != 1
            or barriers[0].when not in (allowed, bare)
            or not routes
            or any(
                item.when.action != action or "restricted" not in item.when.terms for item in routes
            )
            or any(item.when.action in {action, "any"} for item in frame.waivers)
            or key in frame.unresolved
        ):
            issues.append(hold)
            continue
        (barrier,) = barriers
        refs = frame.references.copy()
        if isinstance(barrier.scope, targets.LocalScope):
            alias = barrier.scope.reference
            old = refs.get(alias)
            if (
                old is None
                or old.kind != "grant"
                or old.sentence_ids != (key,)
                or any(set(item.sentence_ids) - {key} for item in old.excludes.values())
                or any(item != barrier and item.scope == barrier.scope for item in frame.barriers)
                or any(item.reference == alias for item in frame.waivers)
            ):
                issues.append(hold)
                continue
        else:
            alias = f"host-singular-suspension/{key}"
            if barrier.scope.sentence_ids != (key,) or alias in refs:
                issues.append(hold)
                continue
        refs[alias] = grounded.scope_reference(
            key, "The cited suspension applies to one compatible local grant."
        )
        new = barrier.model_copy(
            update={
                "when": allowed,
                "scope": targets.LocalScope(kind="reference", reference=alias),
            }
        )
        revised = frame.model_copy(
            update={
                "barriers": tuple(new if item == barrier else item for item in frame.barriers),
                "references": refs,
            }
        )
        if revised != frame:
            changes.append(
                grounded.named(key, inventory, "enumerate_single_local_suspension_targets")
            )
            frame = revised
    return frame, changes, issues


def plural_issues(frame, inventory, enumeration):
    """Require the registered plural construction to cover both local routes."""
    if enumeration["status"] != "complete":
        return []
    order = list(inventory)
    issues = []
    for index, sentence in enumerate(order):
        text = inventory[sentence]["text"]
        if not (prior.BOTH.fullmatch(text) or NEITHER_PERMISSION.fullmatch(text)):
            continue
        preceding = set(order[:index])
        expected = {item.key for item in frame.grants if item.when.sentence_ids[0] in preceding}
        if index != 2 or len(expected) != 2:
            issues.append(grounded.named(sentence, inventory, "plural_antecedents_unresolved"))
            continue
        for alternative in enumeration["alternatives"].values():
            for item in alternative["readings"]:
                rules = [
                    rule
                    for rule in item["reading"]["barriers"]
                    if sentence in rule["when"]["sentence_ids"]
                ]
                selected = {key for rule in rules for key in rule["scope"].get("grant_keys", ())}
                if selected != expected or any(rule["scope"]["kind"] == "global" for rule in rules):
                    issues.append(grounded.named(sentence, inventory, "plural_scope_conflict"))
                    break
            else:
                continue
            break
    return issues


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    original = grounded.frame_status(source, frame, limit)
    inventory = reader.sentence_inventory(source)
    if original["status"] == "truncated":
        return prior.recover(source, frame, limit=limit)
    prepared, roles, issues = fix_grant_approval(frame, inventory)
    prepared, notes, conflicts = finish_approval_notes(prepared, inventory)
    prepared, documents = complete_document_clearance(prepared, inventory)
    prepared, singular, suspension_issues = bind_singular_suspension(prepared, inventory)
    prepared, groups = prior.bind_both_grants(prepared, inventory)
    receipt, revised = prior.recover(source, prepared, limit=limit)
    checked = receipt["enumeration"]
    issues += conflicts + suspension_issues + plural_issues(revised, inventory, checked)
    changes = [*roles, *notes, *documents, *singular, *groups, *receipt["changes"]]
    result = receipt | {
        "protocol": PROTOCOL,
        "frame_sha256": digest(stable(frame.model_dump(mode="json"))),
        "before": original["status"],
        "changes": changes,
        "source_issues": issues,
    }
    if changes:
        result["recovered_sha256"] = digest(stable(revised.model_dump(mode="json")))
    if issues:
        result["enumeration"] = checked | {
            "status": "source_conflict",
            "provisional_status": checked["status"],
        }
    return result, revised


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, checked = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = checked
    return seal, evidence, usable
