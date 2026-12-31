"""Bind a separately stated approval prerequisite to its uniquely named grant."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_scoped_source_guard as source_guard
from . import r89_source_alternatives as targets
from . import r810_frame_approval_prerequisite as approval
from . import r810_frame_grounding as grounded
from . import r810_frame_reference_recovery as prior
from . import r810_frame_scope as scope
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-separate-approval-v1"
ROLE = r"(?:non)?(?:members?|owners?)"
PREREQUISITE = re.compile(
    rf"the (?P<action>reading|editing) permission for (?P<roles>{ROLE}(?:[- ]{ROLE})?) "
    r"(?:starts only once (?:temporary )?approval is granted|requires (?:temporary )?approval)\.",
    re.IGNORECASE,
)
NEGATED_ROLE = re.compile(
    r"\b(?P<role>owners?|members?) who (?:is|are) not (?:an? )?"
    r"(?P<negative>owners?|members?)(?= (?:may|can) )",
    re.IGNORECASE,
)
ROLES = {"member", "owner"}


def role_terms(text):
    terms = {}
    for role in re.split(r"[- ]", text.casefold()):
        field = role.removeprefix("non").removesuffix("s")
        if field in terms:
            return None
        terms[field] = not role.startswith("non")
    return terms


def source_grant(text):
    normalized = NEGATED_ROLE.sub(r"non\g<negative> \g<role>", text)
    return source_guard.parse_grant(normalized)


def compatible(terms, who):
    return all(terms.get(field, value) == value for field, value in who.items())


def unique_grant(frame, inventory, clauses, sentence, action, who):
    possible = [
        (key, clause)
        for key, clause in clauses.items()
        if action in clause.actions and compatible(clause.terms, who)
    ]
    active = [
        grant
        for grant in frame.grants
        if grant.when.action in {action, "any"} and compatible(grant.when.terms, who)
    ]
    if len(possible) != 1 or len(active) != 1:
        return None
    ((anchor, literal),) = possible
    (grant,) = active
    if (
        inventory[anchor]["start"] >= inventory[sentence]["start"]
        or literal.actions != (action,)
        or {key: literal.terms[key] for key in literal.terms.keys() & ROLES} != who
        or literal.terms.get("approved") is False
        or any(
            item.when.action in {action, "any"} and item.when.sentence_ids[0] not in clauses
            for item in frame.grants
        )
    ):
        return None
    expected = grounded.condition(action, (anchor,), **literal.terms)
    qualified = grounded.condition(action, (anchor,), **(literal.terms | {"approved": True}))
    if grant.when not in (expected, qualified):
        return None
    return grant


def unresolved_aliases(frame, inventory, sentence):
    aliases = []
    for key, text in frame.unresolved.items():
        citations = scope.CITATION.findall(text)
        if key == sentence:
            if set(citations) - {sentence}:
                return None
            aliases.append(key)
        elif (
            key not in inventory
            and citations == [sentence]
            and text.rstrip().endswith(f"({sentence})")
        ):
            aliases.append(key)
    return aliases if len(aliases) < 2 else None


def removable_waiver(frame, waiver, sentence, action, who):
    alias = waiver.reference
    reference = frame.references.get(alias)
    return (
        waiver.when.sentence_ids == (sentence,)
        and waiver.when.action == action
        and waiver.when.terms.get("approved") is True
        and waiver.when.terms.items() <= (who | {"approved": True}).items()
        and reference is not None
        and reference.sentence_ids == (sentence,)
        and not reference.excludes
        and (reference.single_target is None or reference.single_target.sentence_ids == (sentence,))
        and alias not in grounded.referenced_by_barriers(frame)
        and sum(item.reference == alias for item in frame.waivers) == 1
    )


def bind_requirements(frame, inventory):
    clauses = {
        key: clause
        for key, span in inventory.items()
        if (clause := source_grant(span["text"])) is not None
    }
    changes = []
    for sentence, span in inventory.items():
        match = PREREQUISITE.fullmatch(span["text"])
        if match is None or (who := role_terms(match["roles"])) is None:
            continue
        action = grounded.action_of(match["action"])
        grant = unique_grant(frame, inventory, clauses, sentence, action, who)
        if grant is None or any(
            sentence in item.when.sentence_ids for item in (*frame.grants, *frame.barriers)
        ):
            continue
        aliases = unresolved_aliases(frame, inventory, sentence)
        if aliases is None:
            continue
        cited = [item for item in frame.waivers if sentence in item.when.sentence_ids]
        if len(cited) > 1 or (
            cited and not removable_waiver(frame, cited[0], sentence, action, who)
        ):
            continue
        alternative = cited[0] if cited else None
        removed = alternative.reference if alternative is not None else None
        desired = grant.when.model_copy(
            update={
                "terms": grant.when.terms | {"approved": True},
                "sentence_ids": (*grant.when.sentence_ids, sentence),
            }
        )
        frame = frame.model_copy(
            update={
                "grants": tuple(
                    item.model_copy(update={"when": desired}) if item is grant else item
                    for item in frame.grants
                ),
                "waivers": tuple(item for item in frame.waivers if item is not alternative),
                "references": {
                    key: value for key, value in frame.references.items() if key != removed
                },
                "unresolved": {
                    key: value for key, value in frame.unresolved.items() if key not in aliases
                },
            }
        )
        changes.append(
            grounded.named(sentence, inventory, "bind_separate_approval_prerequisite")
            | {
                "grant": grant.key,
                "grant_sentence": grant.when.sentence_ids[0],
                "removed_reference": removed,
                "resolved_aliases": aliases,
            }
        )
    return frame, changes


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    before, current = prior.recover(source, frame, limit=limit)
    original = before["enumeration"]
    if original["status"] in {"truncated", "source_conflict"}:
        return before, current
    candidate, changes = bind_requirements(current, reader.sentence_inventory(source))
    if not changes:
        return before, current
    verified, revised = prior.recover(source, candidate, limit=limit)
    checked = verified["enumeration"]
    if checked["status"] != "complete":
        return before | {
            "separate_approval_attempt": {"status": checked["status"], "changes": changes}
        }, current
    check = {"status": "source_repair", "original_status": original["status"]}
    if original["status"] == "complete":
        check = approval.check_monotonicity(original, checked, changes)
        if check["status"] != "non_expanding":
            return before | {"separate_approval_attempt": check}, current
    return verified | {
        "protocol": PROTOCOL,
        "before": before["before"],
        "frame_sha256": before["frame_sha256"],
        "changes": [*before["changes"], *changes, *verified["changes"]],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
        "separate_approval_check": check,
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
