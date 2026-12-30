"""Restore a literal document qualifier on an independent Cedar grant."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_grant_qualifier_guard as qualifiers
from . import r89_scoped_source_guard as source_guard
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_roles as roles
from . import r810_frame_scope as scope
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r810-frame-document-v1"
INDEPENDENCE = re.compile(r"\b(?:independently|separately)\b", re.IGNORECASE)
MEDIAL_INDEPENDENCE = re.compile(
    r" (?:(?:independently|separately) (?=may |can )|(?P<modal>may |can )(?:independently|separately) )",
    re.IGNORECASE,
)


def literal_grant(text):
    if not INDEPENDENCE.search(text):
        return None
    normalized = MEDIAL_INDEPENDENCE.sub(lambda match: " " + (match["modal"] or ""), text)
    return source_guard.parse_grant(normalized)


def previous_plural_waiver(sentence, inventory, frame):
    """Identify a waiver whose exact antecedents precede a later independent grant."""
    order = list(inventory)
    if (
        order.index(sentence) < 4
        or not scope.BOTH.fullmatch(inventory[order[2]]["text"])
        or not scope.WAIVER.fullmatch(inventory[order[3]]["text"])
    ):
        return None
    first, second = (scope.grant_for(key, inventory, frame) for key in order[:2])
    if (
        first is not None
        and second is not None
        and {first.when.action, second.when.action} == {"edit", "read"}
    ):
        return order[3]
    return None


def bound_readings(enumeration):
    return {
        stable(item["bindings"]): reader.Reading.model_validate(item["reading"])
        for alternative in enumeration["alternatives"].values()
        for item in alternative["readings"]
    }


def applies(barrier, grant):
    return isinstance(barrier.scope, reader.GlobalScope) or grant.key in barrier.scope.grant_keys


def route_evidence(grant, desired, readings, inventory):
    """Find actual off-category permits and any encoded clearance for them."""
    outside = targets.matching(grant.when) - targets.matching(desired)
    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    witnesses, clearances = set(), set()
    for reading in readings.values():
        for barrier in reading.barriers:
            if applies(barrier, grant):
                blocked = outside & targets.matching(barrier.when)
                for clearance in barrier.clearances:
                    if blocked & targets.matching(clearance):
                        clearances.update(clearance.sentence_ids)
        compiled = reader.compile_reading(reading, reading.name, inventory, labels)
        route = next(item for item in compiled.grants if item.key == grant.key)
        permits = domain.table(qualifiers.effective_route(compiled, route))
        witnesses.update(index for index in outside if permits[index])
    return sorted(witnesses), clearances


def document_repairs(frame, inventory, enumeration):
    _, exceptions, _ = source_guard.source_clauses(inventory)
    readings = bound_readings(enumeration)
    replacements, changes, deferred = {}, [], []
    for grant in frame.grants:
        sentence, *extra = grant.when.sentence_ids
        literal = literal_grant(inventory[sentence]["text"])
        if extra or literal is None or "restricted" in grant.when.terms:
            continue
        action = grant.when.action
        required = literal.terms["restricted"]
        other_terms = {key: value for key, value in literal.terms.items() if key != "restricted"}
        if (
            (action == "any" and len(literal.actions) != 2)
            or (action != "any" and action not in literal.actions)
            or grant.when.terms != other_terms
        ):
            continue
        desired = grant.when.model_copy(
            update={"terms": grant.when.terms | {"restricted": required}}
        )
        witnesses, clearances = route_evidence(grant, desired, readings, inventory)
        if not witnesses:
            continue
        earlier = previous_plural_waiver(sentence, inventory, frame)
        actions = literal.actions if action == "any" else (action,)
        possible = clearances | {
            row["sentence"]
            for row in exceptions
            if row["sentence"] != earlier
            and row["grant_sentence"] in (None, sentence)
            and set(actions).intersection(row["actions"])
        }
        evidence = {
            "grant": grant.key,
            "required": {"restricted": required},
            "outside_category_profiles": witnesses,
            "witness": cedar_domain().rows[witnesses[0]],
        }
        if possible:
            deferred.append(
                grounded.named(sentence, inventory, "document_qualifier_possible_clearance")
                | evidence
                | {"clearance_sentences": sorted(possible)}
            )
            continue
        replacements[grant.key] = grant.model_copy(update={"when": desired})
        changes.append(
            grounded.named(sentence, inventory, "restore_grant_document_qualifier") | evidence
        )
    return replacements, changes, deferred, readings.keys()


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    receipt, revised = roles.recover(source, frame, limit=limit)
    prior = receipt["enumeration"]
    if prior["status"] != "complete":
        return receipt, revised
    inventory = reader.sentence_inventory(source)
    replacements, changes, deferred, bindings = document_repairs(revised, inventory, prior)
    result = receipt | {"protocol": PROTOCOL, "document_qualifier_deferrals": deferred}
    if not replacements:
        return result, revised
    corrected = revised.model_copy(
        update={"grants": tuple(replacements.get(item.key, item) for item in revised.grants)}
    )
    checked = targets.enumerate_readings(source, corrected, limit=limit)
    if checked["status"] != "complete" or bound_readings(checked).keys() != bindings:
        # A repair may change which bindings are feasible, which requires separate source evidence.
        result["source_issues"] = [
            item | {"operation": "document_qualifier_changes_compatible_bindings"}
            for item in changes
        ]
        result["enumeration"] = prior | {
            "status": "source_conflict",
            "provisional_status": "complete",
        }
        return result, revised
    return result | {
        "enumeration": checked,
        "changes": [*receipt["changes"], *changes],
        "recovered_sha256": digest(stable(corrected.model_dump(mode="json"))),
    }, corrected


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, frame = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
