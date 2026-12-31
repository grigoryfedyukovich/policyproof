"""Constrain waiver targets when the source independently identifies the barrier."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import r89_scoped_source_guard_v2 as broader
from . import r89_source_alternatives as targets
from . import r810_frame_approval_exception as approval
from . import r810_frame_grounding as grounded
from . import r810_frame_literal_grant as literal
from . import r810_frame_separate_approval as roles

DOCUMENT = r"(?P<category>restricted|unrestricted) documents?"
ACTION = r"(?P<action>reading|editing)"
PRINCIPAL = rf"(?P<principal>{roles.ROLE}(?:[- ]{roles.ROLE})?)"
APPROVAL = r"(?:temporary )?approval"
LIFT = r"(?:clears|lifts|waives)"
LOCAL_BLOCK = re.compile(
    rf"the {ACTION} grant for {PRINCIPAL} is (?:barred|blocked|unavailable) for {DOCUMENT}\.",
    re.IGNORECASE,
)
DOCUMENT_BLOCK = re.compile(
    rf"{DOCUMENT} (?:is|are) (?:barred|blocked|unavailable) for {ACTION}\.", re.IGNORECASE
)
LOCAL_CLEARANCE = re.compile(
    rf"{APPROVAL} {LIFT} that (?:restriction|barrier) for that grant\.", re.IGNORECASE
)
NAMED_CLEARANCE = re.compile(
    rf"{APPROVAL} {LIFT} the {ACTION} (?:restriction|barrier) (?:for|on) {DOCUMENT}\.",
    re.IGNORECASE,
)
NAMED_EXCEPTION = re.compile(
    rf"the {APPROVAL} requirement for {ACTION} {DOCUMENT} is waived for {PRINCIPAL}\.",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Restriction:
    sentence: str
    action: str
    restricted: bool
    principal: dict[str, bool] | None = None


def restrictions(inventory, *, requirement):
    for sentence, span in inventory.items():
        source = span["text"]
        if requirement:
            if match := approval.REQUIREMENT.fullmatch(source):
                yield Restriction(
                    sentence,
                    match["action"].casefold().removesuffix("s"),
                    match["category"].casefold() == "restricted",
                )
        elif match := LOCAL_BLOCK.fullmatch(source):
            if (principal := roles.role_terms(match["principal"])) is not None:
                yield Restriction(
                    sentence,
                    grounded.action_of(match["action"]),
                    match["category"].casefold() == "restricted",
                    principal,
                )
        elif match := DOCUMENT_BLOCK.fullmatch(source):
            yield Restriction(
                sentence,
                grounded.action_of(match["action"]),
                match["category"].casefold() == "restricted",
            )


def resolve_referent(sentence, inventory):
    source = inventory[sentence]["text"]
    explicit_exception = NAMED_EXCEPTION.fullmatch(source)
    role_exception = approval.EXCEPTION.fullmatch(source)
    named = explicit_exception or NAMED_CLEARANCE.fullmatch(source)
    requirement = explicit_exception is not None or role_exception is not None
    if named is None and role_exception is None and LOCAL_CLEARANCE.fullmatch(source) is None:
        return None
    if explicit_exception or role_exception:
        principal = (
            explicit_exception["principal"] if explicit_exception else role_exception["roles"]
        )
        expected = roles.role_terms(principal)
        if expected is None:
            return None
    else:
        expected = {"approved": True}

    if named:
        # The action and document category provide a referent in either direction.
        action = grounded.action_of(named["action"])
        restricted = named["category"].casefold() == "restricted"
        eligible = [
            item
            for item in restrictions(inventory, requirement=requirement)
            if (item.action, item.restricted) == (action, restricted)
        ]
    else:
        # Only a preceding role-matched declaration can license this anaphor.
        # The source must be locally explicit, with no competing declaration of that role.
        paragraph = sentence.rpartition(".")[0]
        preceding = [
            key
            for key, span in inventory.items()
            if key.rpartition(".")[0] == paragraph and span["end"] <= inventory[sentence]["start"]
        ]
        eligible = [
            item
            for item in restrictions(inventory, requirement=requirement)
            if item.sentence in preceding and (requirement or item.principal is not None)
        ]
        if not preceding or len(eligible) != 1 or eligible[0].sentence != preceding[-1]:
            return None
    if len(eligible) != 1:
        return None
    return eligible[0], expected, requirement


def supported_grants(frame, inventory, referent, active):
    grants = []
    for grant in frame.grants:
        if grant.when.action != referent.action or not (targets.matching(grant.when) & active):
            continue
        cited, *other = grant.when.sentence_ids
        if referent.principal is not None:
            principal = {
                key: value for key, value in grant.when.terms.items() if key in roles.ROLES
            }
            if principal != referent.principal:
                continue
        if other or cited not in inventory:
            return ()
        text = inventory[cited]["text"]
        normalized = literal.POSTPOSED_EITHER.sub(r"either category of \1", text)
        clause = roles.source_grant(text) or broader.either_category_grant(normalized)
        if (
            clause is None
            or clause.actions != (referent.action,)
            or clause.terms != grant.when.terms
        ):
            return ()
        grants.append({"key": grant.key, "sentence": cited, **inventory[cited]})
    if referent.principal is not None and len(grants) != 1:
        return ()
    return grants


def constrain(frame, inventory, waiver, references):
    (sentence, *other) = waiver.when.sentence_ids
    if other or sentence not in inventory:
        return None
    resolved = resolve_referent(sentence, inventory)
    if resolved is None:
        return None
    referent, terms, requirement = resolved
    if waiver.when.action not in {"any", referent.action} or waiver.when.terms != terms:
        return None
    expected = {"restricted": referent.restricted}
    if requirement:
        expected["approved"] = False
    candidates = [item for item in frame.barriers if referent.sentence in item.when.sentence_ids]
    if len(candidates) != 1:
        return None
    (barrier,) = candidates
    if barrier.when != grounded.condition(referent.action, (referent.sentence,), **expected):
        return None

    reference = references.get(waiver.reference)
    anchors = {sentence, referent.sentence}
    if (
        reference is None
        or reference.kind != "barrier"
        or sentence not in reference.sentence_ids
        or set(reference.sentence_ids) - anchors
        or (
            reference.single_target is not None
            and set(reference.single_target.sentence_ids) - anchors
        )
    ):
        return None
    possible = {item.key for item in frame.barriers} - reference.excludes.keys()
    if barrier.key not in possible or len(possible) == 1:
        return None
    active = targets.matching(barrier.when) & targets.matching(waiver.when)
    grants = supported_grants(frame, inventory, referent, active)
    if not grants:
        return None

    reason = (
        "The waiver refers to the stated approval requirement."
        if requirement
        else "Approval clears the stated document restriction on the affected grant."
    )
    proof = targets.SourceReason(sentence_ids=(sentence, referent.sentence), reason=reason)
    excludes = reference.excludes | {key: proof for key in sorted(possible - {barrier.key})}
    change = grounded.named(sentence, inventory, "bind_source_waiver_target") | {
        "reference": waiver.reference,
        "target": barrier.key,
        "target_sentence": referent.sentence,
        "target_proof": {
            **proof.model_dump(mode="json"),
            "barrier_span": inventory[referent.sentence],
            "waiver_span": inventory[sentence],
            "affected_grants": grants,
        },
    }
    return reference.model_copy(update={"single_target": proof, "excludes": excludes}), change


def apply(frame, inventory):
    """Narrow independently supported targets without altering grant or barrier scope."""
    references = dict(frame.references)
    changes = []
    for waiver in frame.waivers:
        if sum(item.reference == waiver.reference for item in frame.waivers) != 1:
            continue
        if proposal := constrain(frame, inventory, waiver, references):
            references[waiver.reference], change = proposal
            changes.append(change)
    if changes:
        frame = frame.model_copy(update={"references": references})
    return frame, changes
