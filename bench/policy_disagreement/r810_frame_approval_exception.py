"""Recover an explicit document approval restriction and its adjacent exception."""

from __future__ import annotations

import re
from dataclasses import replace

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_scoped_author as author
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_reference_recovery as references
from . import r810_frame_roles as roles
from . import r810_frame_scope as scope
from . import r810_frame_separate_approval as prior
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r810-frame-approval-exception-v1"
REQUIREMENT = re.compile(
    r"(?P<category>restricted|unrestricted) (?P<action>edits|reads) require (?:temporary )?approval\.",
    re.IGNORECASE,
)
EXCEPTION = re.compile(
    rf"the requirement is waived for (?P<roles>{prior.ROLE}(?:[- ]{prior.ROLE})?)\.",
    re.IGNORECASE,
)


def source_pair(inventory):
    requirements = [
        (i, key, match)
        for i, (key, item) in enumerate(inventory.items())
        if (match := REQUIREMENT.fullmatch(item["text"])) is not None
    ]
    if len(requirements) != 1:
        return None
    ((index, requirement, match),) = requirements
    exceptions = list(inventory)[index + 1 : index + 2]
    if not exceptions:
        return None
    (exception,) = exceptions
    waived = EXCEPTION.fullmatch(inventory[exception]["text"])
    if waived is None or requirement.rpartition(".")[0] != exception.rpartition(".")[0]:
        return None
    who = prior.role_terms(waived["roles"])
    if who is None:
        return None
    action = match["action"].casefold().removesuffix("s")
    restricted = match["category"].casefold() == "restricted"
    restriction = grounded.condition(action, (requirement,), restricted=restricted, approved=False)
    clearance = grounded.condition(action, (exception,), **who)
    return restriction, clearance


def matches_grants(frame, inventory, blocked):
    """Check the submitted grants and independent approval wording against source."""
    explicit = {}
    independent = set()
    for sentence, span in inventory.items():
        text = span["text"]
        if roles.EVEN_UNAPPROVED.search(text):
            clause = roles.require_approval(text)
            if clause is None or "approved" in clause[1]:
                return False
            action, terms = clause
            explicit[sentence] = grounded.condition(action, (sentence,), **terms)
            independent.add(sentence)
        elif (clause := prior.source_grant(text)) is not None and len(clause.actions) == 1:
            explicit[sentence] = grounded.condition(clause.actions[0], (sentence,), **clause.terms)
    if len(frame.grants) != len(explicit):
        return False
    cited = {item.when.sentence_ids[0]: item.when for item in frame.grants}
    if cited != explicit:
        return False
    return not any(targets.matching(cited[sentence]) & blocked for sentence in independent)


def misplaced_waiver(frame, restriction, clearance):
    (requirement,), (exception,) = restriction.sentence_ids, clearance.sentence_ids
    pair = {requirement, exception}
    if frame.unresolved or any(
        pair.intersection(item.when.sentence_ids) for item in (*frame.grants, *frame.barriers)
    ):
        return None
    cited = [item for item in frame.waivers if pair.intersection(item.when.sentence_ids)]
    if len(cited) != 1:
        return None
    (misplaced,) = cited
    alias = misplaced.reference
    if (
        misplaced.when
        != grounded.condition(
            restriction.action, (requirement,), restricted=restriction.terms["restricted"]
        )
        or alias in grounded.referenced_by_barriers(frame)
        or sum(item.reference == alias for item in frame.waivers) != 1
        or not references.cited_reference(frame.references.get(alias), "grant", requirement, set())
    ):
        return None
    return misplaced


def reconstruct(frame, inventory):
    pair = source_pair(inventory)
    if pair is None:
        return None
    restriction, clearance = pair
    mistaken = misplaced_waiver(frame, restriction, clearance)
    blocked = targets.matching(restriction) - targets.matching(clearance)
    if mistaken is None or not matches_grants(frame, inventory, blocked):
        return None
    (requirement,), (exception,) = restriction.sentence_ids, clearance.sentence_ids
    barrier_key = f"host-approval-requirement/{requirement}"
    waiver_key = f"host-approval-exception/{exception}"
    used = {item.key for item in (*frame.grants, *frame.barriers)} | frame.references.keys()
    if {barrier_key, waiver_key} & used:
        return None
    barrier = targets.Barrier(
        key=barrier_key,
        when=restriction,
        scope=reader.GlobalScope(kind="global", sentence_ids=(requirement,)),
    )
    waiver = targets.Waiver(when=clearance, reference=waiver_key)
    proof = targets.SourceReason(
        sentence_ids=(requirement, exception),
        reason="The adjacent exception names this approval requirement.",
    )
    refs = {key: item for key, item in frame.references.items() if key != mistaken.reference}
    refs[waiver_key] = scope.exact_reference(
        "barrier",
        exception,
        {item.key for item in frame.barriers} | {barrier_key},
        barrier_key,
        proof,
    )
    proposal = frame.model_copy(
        update={
            "barriers": (*frame.barriers, barrier),
            "waivers": (*(item for item in frame.waivers if item is not mistaken), waiver),
            "references": refs,
        }
    )
    evidence = grounded.named(
        requirement, inventory, "restore_approval_restriction_and_exception"
    ) | {
        "exception_sentence": exception,
        "exception_text": inventory[exception]["text"],
        "removed_reference": mistaken.reference,
        "barrier": barrier_key,
        "clearance_reference": waiver_key,
    }
    return proposal, barrier, waiver, blocked, evidence


def verify_effect(enumeration, inventory, barrier, waiver, blocked):
    """Replay the exact permission restriction and check for unintended clearances."""
    domain = cedar_domain()
    labels = "\n".join(map(reader.anchor, inventory))
    withdrawn = set()
    count = 0
    for vector, alternative in enumeration["alternatives"].items():
        for row in alternative["readings"]:
            reading = reader.Reading.model_validate(row["reading"])
            (gate,) = [item for item in reading.barriers if item.key == barrier.key]
            if gate.clearances != (waiver.when,):
                return {"status": "unexpected_clearance"}
            compiled = reader.compile_reading(reading, reading.name, inventory, labels)
            relaxed = replace(
                compiled,
                barriers=tuple(item for item in compiled.barriers if item.key != barrier.key),
            )
            table = domain.table(author.compose(relaxed))
            expected = "".join(
                "1" if permits and i not in blocked else "0" for i, permits in enumerate(table)
            )
            if vector != expected:
                return {"status": "effect_outside_restriction"}
            withdrawn.update(i for i in blocked if table[i])
            count += 1
    return {
        "status": "verified",
        "profiles_per_reading": len(domain.rows),
        "readings": count,
        "withdrawn_profiles": sorted(withdrawn),
    }


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    before, current = prior.recover(source, frame, limit=limit)
    if before["enumeration"]["status"] != "invalid_frame":
        return before, current
    inventory = reader.sentence_inventory(source)
    candidate = reconstruct(current, inventory)
    if candidate is None:
        return before, current
    proposal, barrier, waiver, blocked, change = candidate
    verified, revised = prior.recover(source, proposal, limit=limit)
    checked = verified["enumeration"]
    if checked["status"] != "complete" or revised != proposal:
        return before | {
            "approval_exception_attempt": {
                "status": "unverified_frame",
                "rewrite_status": checked["status"],
            }
        }, current
    proof = verify_effect(checked, inventory, barrier, waiver, blocked)
    if proof["status"] != "verified":
        return before | {"approval_exception_attempt": proof}, current
    return verified | {
        "protocol": PROTOCOL,
        "before": before["before"],
        "frame_sha256": before["frame_sha256"],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "changes": [*before["changes"], change, *verified["changes"]],
        "approval_exception_check": proof,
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
