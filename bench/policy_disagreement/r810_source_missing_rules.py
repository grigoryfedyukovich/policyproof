"""Recover explicitly stated rules missing from an otherwise grounded Cedar frame."""

from __future__ import annotations

import re

from . import r88_context as context
from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_reference_recovery as references
from . import r810_frame_separate_approval as roles
from . import r810_source_clause_roles as grants
from . import r810_source_quantified_groups as groups

CATEGORY = r"(?P<category>restricted|unrestricted)"
DOCUMENT = r"(?:an? |the )?" + CATEGORY + r" documents?"
RIGHT = re.compile(
    rf"(?:one|a (?:different|separate)|another) permission gives (?P<principal>[^,.]+?) "
    rf"the right to (?P<action>read|edit) "
    rf"(?:{DOCUMENT}|it when it is (?P<relative_category>restricted|unrestricted))"
    r"(?P<approval> (?:when they have|after receiving) (?:temporary )?approval)?\.",
    re.IGNORECASE,
)
ACTION_AVAILABLE = re.compile(
    rf"(?P<action>reading|editing) {DOCUMENT} is available "
    r"(?:whenever|when) the requester is (?P<principal>[^,.]+)\.",
    re.IGNORECASE,
)
QUALIFIED = re.compile(
    rf"for (?P<principal>[^,.]+), (?P<action>reading|editing) {DOCUMENT} is available "
    r"only (?:during suspension|while suspended) and only "
    r"(?:after the request receives (?:temporary )?approval|with (?:temporary )?approval)\.",
    re.IGNORECASE,
)
OWNER_OF_DOCUMENT = re.compile(r" who owns? (?:a|the) document$", re.IGNORECASE)
OTHER_ROLE = re.compile(rf" who (?:is|are) also (?:an? |the )?({roles.ROLE})$", re.IGNORECASE)
WITHOUT_ROLE = re.compile(r" without (ownership|membership)$", re.IGNORECASE)
NO_ROLES = re.compile(
    r"^separately, someone who is neither (?:an? |the )?(member|owner) nor "
    r"(?:an? |the )?(member|owner) (?=can |may )",
    re.IGNORECASE,
)
SIMPLE = re.compile(rf"{roles.ROLE}(?:[- ]{roles.ROLE})?")


def principal(value):
    value = re.sub(r"^(?:an? |the )", "", value.casefold())
    extra = {}
    if match := OWNER_OF_DOCUMENT.search(value):
        extra = {"owner": True}
    elif match := OTHER_ROLE.search(value):
        extra = roles.role_terms(match[1])
    elif match := WITHOUT_ROLE.search(value):
        extra = {"owner" if match[1] == "ownership" else "member": False}
    if match:
        value = value[: match.start()]
    existing = roles.role_terms(value) if SIMPLE.fullmatch(value) else None
    if existing is None or extra.keys() & existing.keys():
        return None
    return existing | extra


def grant_from_qualifier(sentence, match):
    who = principal(match["principal"])
    if who is None:
        return None
    action = "read" if match["action"].casefold().startswith("read") else "edit"
    category = match["category"] or match.groupdict().get("relative_category")
    flags = {"restricted": category.casefold() == "restricted"}
    if match.re is QUALIFIED:
        flags |= {"suspended": True, "approved": True}
    elif match.groupdict().get("approval"):
        flags["approved"] = True
    return grounded.condition(action, (sentence,), **who, **flags)


def affirmative(sentence, text):
    for pattern in (RIGHT, ACTION_AVAILABLE, QUALIFIED):
        if match := pattern.fullmatch(text):
            return grant_from_qualifier(sentence, match)
    if match := NO_ROLES.match(text):
        left, right = match[1].casefold(), match[2].casefold()
        if left == right:
            return None
        text = f"non{left} non{right} {text[match.end() :]}"
    literal = grants.affirmative(text)
    if literal is not None and len(literal.actions) == 1:
        return grounded.condition(literal.actions[0], (sentence,), **literal.terms)
    return None


def cited_grants(frame, inventory, excluded):
    """Independently parse every operative grant in this closed construction."""
    omitted = excluded | set(reader.host_notes(inventory))
    clauses = {
        key: affirmative(key, span["text"]) for key, span in inventory.items() if key not in omitted
    }
    if not clauses or None in clauses.values() or len(frame.grants) != len(clauses):
        return None
    if all(len(grant.when.sentence_ids) == 1 for grant in frame.grants):
        cited = {grant.when.sentence_ids[0]: grant for grant in frame.grants}
        if cited.keys() == clauses.keys():
            return clauses, cited
    return None


def vectors(sets):
    return sorted(
        {
            "".join("1" if i in allowed else "0" for i in range(len(context.PROFILES)))
            for allowed in sets
        }
    )


def profiles(conditions):
    return set().union(*(targets.matching(condition) for condition in conditions))


def supply_exclusive_barrier(frame, inventory):
    """Attach a missing restriction without choosing among the two grant identities."""
    if frame.unresolved or frame.barriers or frame.waivers or len(frame.references) != 1:
        return frame, []
    ((alias, submitted),) = frame.references.items()
    if len(submitted.sentence_ids) != 1:
        return frame, []
    (sentence,) = submitted.sentence_ids
    span = inventory.get(sentence)
    match = groups.EXCLUSIVE_SUSPENSION.fullmatch(span["text"]) if span else None
    known = cited_grants(frame, inventory, {sentence}) if match else None
    if known is None:
        return frame, []
    clauses, cited = known
    if any(cited[key].when != clause for key, clause in clauses.items()):
        return frame, []
    action = match["action"].casefold()
    restricted = match["category"].casefold() == "restricted"
    condition = grounded.condition(action, (sentence,), suspended=True, restricted=restricted)
    disabled = targets.matching(condition)
    affected = [grant for grant in frame.grants if targets.matching(grant.when) & disabled]
    if len(affected) != 2 or any(
        grant.when.action != action
        or grant.when.terms.get("restricted") is not restricted
        or inventory[grant.when.sentence_ids[0]]["end"] > span["start"]
        for grant in affected
    ):
        return frame, []
    universe = {grant.key for grant in frame.grants} | {targets.GLOBAL}
    selected = {grant.key for grant in affected}
    if (
        not references.cited_reference(submitted, "grant", sentence, universe)
        or submitted.excludes.keys() & selected
    ):
        return frame, []
    key = f"host-exclusive-suspension/{sentence}"
    if key in universe or key == alias:
        return frame, []
    proof = targets.SourceReason(
        sentence_ids=(sentence, *(grant.when.sentence_ids[0] for grant in affected)),
        reason="The clause disables exactly one of the two preceding grants for this action and category.",
    )
    scope = groups.singleton_reference(submitted, universe, selected, proof)
    repaired = frame.model_copy(
        update={
            "barriers": (
                targets.Barrier(
                    key=key,
                    when=condition,
                    scope=targets.LocalScope(kind="reference", reference=alias),
                ),
            ),
            "references": {alias: scope},
        }
    )
    expected = vectors(
        profiles(grant.when for grant in frame.grants if grant != restricted_grant)
        | (targets.matching(restricted_grant.when) - disabled)
        for restricted_grant in affected
    )
    return repaired, [
        grounded.named(sentence, inventory, "supply_cited_exclusive_restriction")
        | {
            "span": span,
            "scope": alias,
            "barrier": key,
            "supported_grants": {
                grant.key: inventory[grant.when.sentence_ids[0]] for grant in affected
            },
            "expected_classes": expected,
        }
    ]


def repair_inline_prerequisite(frame, inventory):
    """Move a cited approval condition onto its grant when the source makes it necessary."""
    if frame.unresolved or frame.barriers or len(frame.waivers) != 1 or len(frame.references) != 1:
        return frame, []
    (waiver,) = frame.waivers
    if len(waiver.when.sentence_ids) != 1:
        return frame, []
    (sentence,) = waiver.when.sentence_ids
    span = inventory.get(sentence)
    if not span or not QUALIFIED.fullmatch(span["text"]):
        return frame, []
    known = cited_grants(frame, inventory, set())
    if known is None:
        return frame, []
    clauses, cited = known
    expected = clauses[sentence]
    plain = {name: value for name, value in expected.terms.items() if name != "approved"}
    if (
        cited[sentence].when != expected.model_copy(update={"terms": plain})
        or any(cited[key].when != clause for key, clause in clauses.items() if key != sentence)
        or waiver.when != expected.model_copy(update={"terms": plain | {"approved": False}})
        or not references.cited_reference(
            frame.references.get(waiver.reference), "barrier", sentence, set()
        )
    ):
        return frame, []
    key = cited[sentence].key
    repaired = frame.model_copy(
        update={
            "grants": tuple(
                grant.model_copy(update={"when": expected}) if grant.key == key else grant
                for grant in frame.grants
            ),
            "references": {},
            "waivers": (),
        }
    )
    return repaired, [
        grounded.named(sentence, inventory, "restore_inline_approval_prerequisite")
        | {
            "span": span,
            "grant": key,
            "removed_reference": waiver.reference,
            "expected_classes": vectors((profiles(clauses.values()),)),
        }
    ]


def apply(frame, inventory):
    for repair in (supply_exclusive_barrier, repair_inline_prerequisite):
        candidate, changes = repair(frame, inventory)
        if changes:
            return candidate, changes
    return frame, []
