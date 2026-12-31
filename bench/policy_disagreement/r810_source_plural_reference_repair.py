"""Recover locally scoped plural restrictions with an action-specific clearance."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_scoped_source_guard as grant_text
from . import r89_scoped_source_guard_v2 as category_grants
from . import r89_source_alternatives as targets
from . import r810_frame_document as document
from . import r810_frame_grounding as grounded
from . import r810_frame_literal_grant as literal
from . import r810_frame_scope as scope
from . import r810_frame_separate_approval as roles
from . import r810_source_quantified_groups as groups
from .witness import cedar_domain

NAMED_CLEARANCE = re.compile(
    r"(?:temporary )?approval (?:removes|clears|lifts) (?:that|the) "
    r"(?:document |category )?(?:limit|restriction) (?:from|for|on) the preceding "
    r"(?P<action>reading|editing) (?:permission|grant|route) (?:alone|only)\.",
    re.IGNORECASE,
)
MEMBERSHIP_GRANT = re.compile(
    r"^membership (?:allows|permits) a (?:person|requester) who is not (?:an?|the) owner to ",
    re.IGNORECASE,
)
JOINT_ROLE_GRANT = re.compile(
    r"^(?P<prefix>(?:(?:an?|the) )?(?:(?:active|unsuspended|suspended) )?)"
    rf"(?:requester|person) who is both (?:an?|the) (?P<first>{roles.ROLE}) "
    rf"and (?:an?|the) (?P<second>{roles.ROLE}) (?P<modal>may|can)(?: also)? ",
    re.IGNORECASE,
)


def supported_grant(frame, grant, inventory):
    (sentence,) = grant.when.sentence_ids
    if scope.grant_for(sentence, inventory, frame) == grant:
        return True
    text = inventory[sentence]["text"]
    text = MEMBERSHIP_GRANT.sub("Nonowner members may ", text)
    text = JOINT_ROLE_GRANT.sub(r"\g<prefix>\g<first> \g<second> \g<modal> ", text)
    text = roles.NEGATED_ROLE.sub(r"non\g<negative> \g<role>", text)
    text = literal.POSTPOSED_EITHER.sub(r"either category of \1", text)
    parsed = (
        category_grants.either_category_grant(text)
        or document.literal_grant(text)
        or grant_text.parse_grant(category_grants.SEPARATE_GRANT.sub("", text.removesuffix(".")))
    )
    return (
        parsed is not None
        and parsed.actions == (grant.when.action,)
        and parsed.terms == grant.when.terms
    )


def exact_grant_coverage(frame, inventory, restriction, clearance):
    unaccounted = set(inventory) - {restriction, clearance} - set(reader.host_notes(inventory))
    for grant in frame.grants:
        if len(grant.when.sentence_ids) != 1:
            return False
        (sentence,) = grant.when.sentence_ids
        if sentence not in unaccounted or not supported_grant(frame, grant, inventory):
            return False
        unaccounted.remove(sentence)
    return not unaccounted


def scope_evidence(reference, origins, universe, required):
    """Keep any separate source evidence that might limit the proposed repair."""
    if reference is None or reference.kind != "grant":
        return False
    if set(reference.sentence_ids) != origins or reference.excludes.keys() - universe:
        return False
    if reference.excludes.keys() & required:
        return False
    return (
        reference.single_target is None or set(reference.single_target.sentence_ids) <= origins
    ) and all(set(reason.sentence_ids) <= origins for reason in reference.excludes.values())


def recoverable_roles(frame, restriction, clearance, pair, waiver, barrier):
    if not isinstance(barrier.scope, targets.LocalScope):
        return None
    alias = barrier.scope.reference
    shared = waiver.reference == alias
    universe = {grant.key for grant in frame.grants} | {targets.GLOBAL}
    required = {grant.key for grant in pair}
    cited = {restriction, clearance} if shared else {restriction}
    if not scope_evidence(frame.references.get(alias), cited, universe, required):
        return None
    if shared and len(frame.barriers) == 1 and frame.references.keys() == {alias}:
        return "split_shared_alias"
    if shared or waiver.reference != barrier.key or waiver.reference in frame.references:
        return None
    duplicates = [item for item in frame.barriers if item != barrier]
    if len(duplicates) != 1:
        return None
    (duplicate,) = duplicates
    (cleared,) = [grant for grant in pair if grant.when.action == waiver.when.action]
    if (
        duplicate.when != waiver.when
        or not isinstance(duplicate.scope, targets.LocalScope)
        or duplicate.scope.reference == alias
        or frame.references.keys() != {alias, duplicate.scope.reference}
        or not scope_evidence(
            frame.references.get(duplicate.scope.reference), {clearance}, universe, {cleared.key}
        )
    ):
        return None
    return "separate_waiver_from_duplicate_denial"


def split_restriction(frame, inventory, restriction, clearance, pair, waiver, barrier, defect):
    action = waiver.when.action
    universe = {grant.key for grant in frame.grants} | {targets.GLOBAL}
    scopes = {
        grant.key: f"host-plural-reference-scope/{restriction}/{grant.when.action}"
        for grant in pair
    }
    barriers = {
        grant.when.action: f"host-plural-reference-denial/{restriction}/{grant.when.action}"
        for grant in pair
    }
    clearance_key = f"host-plural-reference-clearance/{clearance}"
    occupied = universe | frame.references.keys() | {item.key for item in frame.barriers}
    if (set(scopes.values()) | set(barriers.values()) | {clearance_key}) & occupied:
        return frame, []
    refs = {}
    rules = []
    for grant in pair:
        (sentence,) = grant.when.sentence_ids
        clause_action = grant.when.action
        proof = targets.SourceReason(
            sentence_ids=(restriction, sentence),
            reason="The restriction names both preceding grants.",
        )
        alias = scopes[grant.key]
        refs[alias] = scope.exact_reference("grant", restriction, universe, grant.key, proof)
        rules.append(
            targets.Barrier(
                key=barriers[clause_action],
                when=grounded.condition(clause_action, (restriction,), **barrier.when.terms),
                scope=targets.LocalScope(kind="reference", reference=alias),
            )
        )
    (cleared,) = [grant for grant in pair if grant.when.action == action]
    proof = targets.SourceReason(
        sentence_ids=(clearance, restriction, *cleared.when.sentence_ids),
        reason="Approval lifts the cited category restriction only on the named action.",
    )
    refs[clearance_key] = scope.exact_reference(
        "barrier", clearance, set(barriers.values()), barriers[action], proof
    )
    adjusted = frame.model_copy(
        update={
            "barriers": tuple(rules),
            "waivers": (waiver.model_copy(update={"reference": clearance_key}),),
            "references": refs,
        }
    )
    blocked = targets.matching(barrier.when)
    clearance_profiles = targets.matching(waiver.when)
    if not (targets.matching(cleared.when) & blocked & clearance_profiles):
        return frame, []
    expected = set()
    for grant in frame.grants:
        profiles = targets.matching(grant.when)
        if grant in pair:
            profiles -= blocked if grant != cleared else blocked - clearance_profiles
        expected |= profiles
    vector = "".join("1" if i in expected else "0" for i, _ in enumerate(cedar_domain().rows))
    return adjusted, [
        grounded.named(clearance, inventory, "repair_plural_scope_and_clearance_namespaces")
        | {
            "defect": defect,
            "restriction": {"sentence": restriction, **inventory[restriction]},
            "clearance": {"sentence": clearance, **inventory[clearance]},
            "grant_spans": [
                {"key": grant.key, "sentence": sentence, **inventory[sentence]}
                for grant in pair
                for sentence in grant.when.sentence_ids
            ],
            "old_references": sorted(frame.references),
            "removed_barriers": sorted(item.key for item in frame.barriers),
            "clearance_reference": clearance_key,
            "expected_classes": [vector],
        }
    ]


def apply(frame, inventory):
    """Rebuild identities only for source-proved plural scope and a unique local waiver."""
    if frame.unresolved or len(frame.waivers) != 1:
        return frame, []
    (waiver,) = frame.waivers
    if len(waiver.when.sentence_ids) != 1:
        return frame, []
    (clearance,) = waiver.when.sentence_ids
    order = tuple(inventory)
    if clearance not in inventory or order.index(clearance) < 3:
        return frame, []
    index = order.index(clearance)
    restriction = order[index - 1]
    phrase = NAMED_CLEARANCE.fullmatch(inventory[clearance]["text"]) or scope.WAIVER.fullmatch(
        inventory[clearance]["text"]
    )
    category = groups.PRECEDING.fullmatch(inventory[restriction]["text"])
    if (
        phrase is None
        or not (
            category is not None
            or (index == 3 and scope.BOTH.fullmatch(inventory[restriction]["text"]))
        )
        or restriction.rpartition(".")[0] != clearance.rpartition(".")[0]
    ):
        return frame, []
    restricted = category is None or category["category"].casefold() == "restricted"
    action = grounded.action_of(phrase["action"])
    if waiver.when != grounded.condition(action, (clearance,), approved=True):
        return frame, []
    pair = groups.preceding_group(frame, order, restriction)
    if {grant.when.action for grant in pair} != {"read", "edit"} or not exact_grant_coverage(
        frame, inventory, restriction, clearance
    ):
        return frame, []
    cited = [item for item in frame.barriers if restriction in item.when.sentence_ids]
    if len(cited) != 1:
        return frame, []
    (barrier,) = cited
    if barrier.when != grounded.condition("any", (restriction,), restricted=restricted):
        return frame, []
    defect = recoverable_roles(frame, restriction, clearance, pair, waiver, barrier)
    if defect is None:
        return frame, []
    return split_restriction(
        frame, inventory, restriction, clearance, pair, waiver, barrier, defect
    )
