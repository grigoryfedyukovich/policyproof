"""Constrain quantified Cedar grant references using their source text."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded

PERMISSIONS = r"(?:permissions|grants|routes)"
CATEGORY = r"(?P<category>restricted|unrestricted)"
PRECEDING = re.compile(
    rf"(?:the two|both(?: of the)?) preceding {PERMISSIONS}(?: each)? "
    rf"(?:exclude|do not cover|do not extend to) {CATEGORY} documents?\.",
    re.IGNORECASE,
)
SUSPENDED = r"(?:once|when|while|if) (?:a|the) requester is suspended"
ALL_GRANTS = (
    rf"(?P<quantifier>both|all)(?: of the)? (?P<action>reading|editing) {PERMISSIONS} "
    r"(?:stop working|(?:are|become) unavailable|cannot be used)"
)
UNIVERSAL_SUSPENSION = (
    re.compile(
        rf"{SUSPENDED}, {ALL_GRANTS}"
        r"(?:, (?:while|but) the (?P<other>reading|editing) "
        r"(?:permission|grant|route) is unaffected)?\.",
        re.IGNORECASE,
    ),
    re.compile(rf"{ALL_GRANTS} {SUSPENDED}\.", re.IGNORECASE),
)
EXCLUSIVE_SUSPENSION = re.compile(
    r"suspension (?:disables|blocks|prevents use of) "
    rf"(?:exactly one|one,? and only one,?) of (?:those|the) two {PERMISSIONS} "
    rf"to (?P<action>read|edit) (?:an? )?{CATEGORY} documents?\.",
    re.IGNORECASE,
)


def live_grants(frame, sentence, action, **terms):
    profiles = targets.matching(grounded.condition(action, (sentence,), **terms))
    return tuple(grant for grant in frame.grants if targets.matching(grant.when) & profiles)


def singleton_reference(ref, universe, selected, proof):
    exclusions = ref.excludes | {
        key: proof for key in sorted(universe - selected - ref.excludes.keys())
    }
    return ref.model_copy(
        update={"single_target": ref.single_target or proof, "excludes": exclusions}
    )


def set_scope(frame, barrier, sentence, grants, *, exclusive):
    """Narrow one source reference, or encode a group as required singleton scopes."""
    selected = {grant.key for grant in grants}
    affected = targets.matching(barrier.when)
    if not all(targets.matching(grant.when) & affected for grant in grants):
        return None
    if sentence in frame.unresolved:
        return None
    proof = targets.SourceReason(
        sentence_ids=tuple(
            dict.fromkeys((sentence, *(key for grant in grants for key in grant.when.sentence_ids)))
        ),
        reason=(
            "The clause refers to exactly one member of the named group."
            if exclusive
            else "The clause applies to every member of the named group."
        ),
    )
    refs = frame.references.copy()
    universe = {grant.key for grant in frame.grants} | {targets.GLOBAL}
    occupied = set(refs) | universe | {rule.key for rule in frame.barriers}
    if isinstance(barrier.scope, targets.LocalScope):
        alias = barrier.scope.reference
        if any(rule != barrier and rule.scope == barrier.scope for rule in frame.barriers):
            return None
        ref = refs.get(alias)
        if ref is None or selected & ref.excludes.keys():
            return None
        if len(grants) > 1 and not exclusive and ref.single_target:
            if ref.single_target.sentence_ids != (sentence,):
                return None
    else:
        if barrier.scope.sentence_ids != (sentence,):
            return None
        alias = f"host-quantified-scope/{barrier.key}"
        if alias in occupied:
            return None
        ref = targets.TargetReference(kind="grant", sentence_ids=(sentence,))

    if exclusive or len(grants) == 1:
        narrowed = singleton_reference(ref, universe, selected, proof)
        if (
            barrier.scope.kind == "reference"
            and narrowed.excludes == ref.excludes
            and ref.single_target
        ):
            return frame
        refs[alias] = narrowed
        if len(refs) > 12:
            return None
        revised = barrier.model_copy(
            update={"scope": targets.LocalScope(kind="reference", reference=alias)}
        )
        return frame.model_copy(
            update={
                "barriers": tuple(revised if rule == barrier else rule for rule in frame.barriers),
                "references": refs,
            }
        )

    # A waiver of the whole group cannot be converted to a choice among its members.
    # Only split if any waiver eligible to clear the barrier already excludes it.
    eligible = affected & set().union(*(targets.matching(grant.when) for grant in grants))
    for waiver in frame.waivers:
        if (
            barrier.key not in refs[waiver.reference].excludes
            and targets.matching(waiver.when) & eligible
        ):
            return None
    refs.pop(alias, None)
    revisions = []
    for index, grant in enumerate(grants):
        key = barrier.key if index == 0 else f"host-quantified-barrier/{barrier.key}/{index}"
        label = alias if index == 0 else f"host-quantified-scope/{barrier.key}/{index}"
        if index and (key in occupied or label in occupied):
            return None
        refs[label] = singleton_reference(
            ref.model_copy(update={"single_target": proof}), universe, {grant.key}, proof
        )
        revisions.append(
            barrier.model_copy(
                update={"key": key, "scope": targets.LocalScope(kind="reference", reference=label)}
            )
        )
        for waiver in frame.waivers:
            binding = refs[waiver.reference]
            if barrier.key in binding.excludes and key != barrier.key:
                refs[waiver.reference] = binding.model_copy(
                    update={"excludes": binding.excludes | {key: binding.excludes[barrier.key]}}
                )
    barriers = tuple(
        revised
        for rule in frame.barriers
        for revised in (revisions if rule == barrier else (rule,))
    )
    if len(barriers) > 12 or len(refs) > 12:
        return None
    return frame.model_copy(update={"barriers": barriers, "references": refs})


def preceding_group(frame, order, sentence):
    index = order.index(sentence)
    if index < 2:
        return ()
    anchors = order[index - 2 : index]
    if any(
        anchor in frame.unresolved or anchor.rpartition(".")[0] != sentence.rpartition(".")[0]
        for anchor in anchors
    ):
        return ()
    groups = [
        tuple(grant for grant in frame.grants if grant.when.sentence_ids == (anchor,))
        for anchor in anchors
    ]
    if any(len(group) != 1 for group in groups):
        return ()
    return tuple(group[0] for group in groups)


def bind_preceding(frame, order, sentence, barriers, match):
    group = preceding_group(frame, order, sentence)
    if not group:
        return frame, ()
    condition = {"restricted": match["category"].casefold() == "restricted"}
    if not barriers or any(barrier.when.terms != condition for barrier in barriers):
        return frame, ()
    narrowed = frame
    covered = set()
    for barrier in barriers:
        affected = targets.matching(barrier.when)
        grants = tuple(grant for grant in group if targets.matching(grant.when) & affected)
        if not grants:
            return frame, ()
        covered.update(grant.key for grant in grants)
        narrowed = set_scope(narrowed, barrier, sentence, grants, exclusive=False)
        if narrowed is None:
            return frame, ()
    if covered != {grant.key for grant in group}:
        return frame, ()
    return narrowed, group


def bind_suspension(frame, inventory, sentence, barriers, match, *, exclusive):
    if len(barriers) != 1:
        return frame, ()
    (barrier,) = barriers
    conditions = {}
    action = match["action"].casefold()
    if exclusive:
        conditions["restricted"] = match["category"].casefold() == "restricted"
    else:
        if (other := match.groupdict().get("other")) and other.casefold() == action:
            return frame, ()
        action = grounded.action_of(action)
    group = live_grants(frame, sentence, action, **conditions)
    requires_two = exclusive or match["quantifier"].casefold() == "both"
    if len(group) < 2 or (requires_two and len(group) != 2):
        return frame, ()
    if any(
        inventory[key]["end"] > inventory[sentence]["start"]
        for grant in group
        for key in grant.when.sentence_ids
    ):
        return frame, ()
    if barrier.when != grounded.condition(action, (sentence,), suspended=True, **conditions):
        return frame, ()
    if not exclusive and isinstance(barrier.scope, reader.GlobalScope):
        # The condition already limits this barrier to every grant for the named action.
        return frame, ()
    revised = set_scope(frame, barrier, sentence, group, exclusive=exclusive)
    return (revised, group) if revised is not None else (frame, ())


def universal_qualifier(text):
    for pattern in UNIVERSAL_SUSPENSION:
        if match := pattern.fullmatch(text):
            return match
    return None


def apply(frame, inventory):
    """Apply source-backed cardinality only when the cited conditions and targets agree."""
    order = tuple(inventory)
    changes = []
    for sentence, span in inventory.items():
        text = span["text"]
        barriers = tuple(rule for rule in frame.barriers if sentence in rule.when.sentence_ids)
        if any(rule.when.sentence_ids != (sentence,) for rule in barriers):
            continue
        if match := PRECEDING.fullmatch(text):
            revised, grants = bind_preceding(frame, order, sentence, barriers, match)
            operation = "bind_preceding_grant_group"
        elif match := EXCLUSIVE_SUSPENSION.fullmatch(text):
            revised, grants = bind_suspension(
                frame, inventory, sentence, barriers, match, exclusive=True
            )
            operation = "bind_exactly_one_named_grant"
        elif match := universal_qualifier(text):
            revised, grants = bind_suspension(
                frame, inventory, sentence, barriers, match, exclusive=False
            )
            operation = "bind_all_named_grants"
        else:
            continue
        if revised != frame:
            changes.append(
                grounded.named(sentence, inventory, operation)
                | {
                    "scope_span": span,
                    "grant_keys": sorted(grant.key for grant in grants),
                    "grant_spans": {
                        grant.key: [
                            {"sentence": key, **inventory[key]} for key in grant.when.sentence_ids
                        ]
                        for grant in grants
                    },
                }
            )
            frame = revised
    return frame, changes
