"""Resolve explicitly plural document scope in previously unusable Cedar frames."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-scope-v1"
BOTH = re.compile(r"(?:document )?restriction blocks both (?:grants|routes)\.", re.IGNORECASE)
WAIVER = re.compile(
    r"(?:temporary )?approval (?:clears|lifts|waives) the restriction for (?P<action>reading|editing) only\.",
    re.IGNORECASE,
)
EXPLICIT_GRANT = re.compile(
    r"(?:(?:a|an|the) )?(?:(?P<state>active|unsuspended|suspended) )?"
    r"(?P<roles>(?:non)?(?:owner|member)s?(?: (?:non)?(?:owner|member)s?)?) "
    r"(?:has|have) (?:a|an) (?P<action>reading|editing) grant\.",
    re.IGNORECASE,
)
CITATION = re.compile(r"source:p[0-9]+\.s[0-9]+")


def relabel_unresolved(frame, inventory):
    unresolved = frame.unresolved.copy()
    changes = []
    for name, reason in frame.unresolved.items():
        if name in inventory:
            continue
        ids = CITATION.findall(reason)
        if len(ids) != 1:
            continue
        (key,) = ids
        if (
            key not in inventory
            or key in unresolved
            or not reason.rstrip().endswith(f"({key})")
            or not grounded.SUSPENSION.fullmatch(inventory[key]["text"])
        ):
            continue
        unresolved[key] = unresolved.pop(name)
        changes.append(
            grounded.named(key, inventory, "bind_unresolved_to_literal_citation")
            | {"original_key": name}
        )
    return frame.model_copy(update={"unresolved": unresolved}), changes


def grant_for(sentence, inventory, frame):
    match = EXPLICIT_GRANT.fullmatch(inventory[sentence]["text"])
    if match is None:
        return None
    action = grounded.action_of(match["action"])
    terms = {}
    for role in match["roles"].casefold().split():
        field, value = role.removeprefix("non").removesuffix("s"), not role.startswith("non")
        if field in terms:
            return None
        terms[field] = value
    if match["state"]:
        terms["suspended"] = match["state"].casefold() == "suspended"
    rows = [item for item in frame.grants if item.when.sentence_ids == (sentence,)]
    if len(rows) != 1:
        return None
    (grant,) = rows
    if grant.when != grounded.condition(action, (sentence,), **terms):
        return None
    return grant


def exact_reference(kind, sentence, universe, selected, proof):
    return targets.TargetReference(
        kind=kind,
        sentence_ids=(sentence,),
        single_target=proof,
        excludes={target: proof for target in sorted(universe - {selected})},
    )


def bind_both_grants(frame, inventory):
    if len(frame.barriers) != 1 or len(frame.waivers) != 1:
        return frame, []
    (barrier,), (waiver,) = frame.barriers, frame.waivers
    if not isinstance(barrier.scope, targets.LocalScope):
        return frame, []
    when_ids, waiver_ids = barrier.when.sentence_ids, waiver.when.sentence_ids
    if len(when_ids) != 1 or len(waiver_ids) != 1:
        return frame, []
    (restriction,), (approval,) = when_ids, waiver_ids
    if any(key not in inventory or key in frame.unresolved for key in (restriction, approval)):
        return frame, []
    order = list(inventory)
    index = order.index(restriction)
    restriction_text, waiver_text = (inventory[key]["text"] for key in (restriction, approval))
    phrase = WAIVER.fullmatch(waiver_text)
    if (
        index != 2
        or order[index + 1 : index + 2] != [approval]
        or not BOTH.fullmatch(restriction_text)
        or phrase is None
        or barrier.when != grounded.condition("any", (restriction,), restricted=True)
    ):
        return frame, []
    action = grounded.action_of(phrase["action"])
    if waiver.when != grounded.condition(action, (approval,), approved=True):
        return frame, []
    scope_ref = frame.references.get(barrier.scope.reference)
    waiver_ref = frame.references.get(waiver.reference)
    if (
        scope_ref is None
        or scope_ref.kind != "grant"
        or scope_ref.sentence_ids != (restriction,)
        or waiver.reference == barrier.scope.reference
        or (
            waiver_ref is not None
            and (waiver_ref.kind != "barrier" or waiver_ref.sentence_ids != (approval,))
        )
        or (waiver_ref is None and waiver.reference != barrier.key)
    ):
        return frame, []
    first, second = (grant_for(key, inventory, frame) for key in order[:index])
    if (
        first is None
        or second is None
        or {first.when.action, second.when.action} != {"read", "edit"}
    ):
        return frame, []
    if {first.key, second.key} & scope_ref.excludes.keys() or (
        waiver_ref and barrier.key in waiver_ref.excludes
    ):
        return frame, []
    later = set(order[index + 2 :])
    if any(
        grant.when.sentence_ids[0] not in later
        for grant in frame.grants
        if grant not in (first, second)
    ):
        return frame, []
    keep = frame.references.keys() - {barrier.scope.reference, waiver.reference}
    keys = {grant.key for grant in frame.grants} | {barrier.key, targets.GLOBAL}
    splits = {
        grant.when.action: f"host-both-scope/{restriction}/{grant.when.action}"
        for grant in (first, second)
    }
    barrier_ids = {label: f"host-both-denial/{restriction}/{label}" for label in splits}
    clearance = f"host-both-waiver/{approval}"
    if (set(splits.values()) | set(barrier_ids.values()) | {clearance}) & (
        keys | frame.references.keys()
    ):
        return frame, []

    refs = {key: frame.references[key] for key in keep}
    rules = []
    for grant in (first, second):
        grant_action = grant.when.action
        proof = targets.SourceReason(
            sentence_ids=(restriction, grant.when.sentence_ids[0]),
            reason="Both immediately preceding grants are restricted. Later grants are separate.",
        )
        ref = splits[grant_action]
        refs[ref] = exact_reference(
            "grant",
            restriction,
            {row.key for row in frame.grants} | {targets.GLOBAL},
            grant.key,
            proof,
        )
        rules.append(
            targets.Barrier(
                key=barrier_ids[grant_action],
                when=grounded.condition(grant_action, (restriction,), restricted=True),
                scope=targets.LocalScope(kind="reference", reference=ref),
            )
        )
    proof = targets.SourceReason(
        sentence_ids=(approval,), reason="The waiver applies only to the named action."
    )
    refs[clearance] = exact_reference(
        "barrier", approval, set(barrier_ids.values()), barrier_ids[action], proof
    )
    return frame.model_copy(
        update={
            "barriers": tuple(rules),
            "waivers": (waiver.model_copy(update={"reference": clearance}),),
            "references": refs,
        }
    ), [
        grounded.named(restriction, inventory, "bind_both_preceding_grants")
        | {
            "grants": [first.key, second.key],
            "waived_action": action,
        }
    ]


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    original = grounded.frame_status(source, frame, limit)
    if original["status"] in {"complete", "truncated"}:
        return grounded.recover(source, frame, limit=limit)
    inventory = reader.sentence_inventory(source)
    relabeled, citations = relabel_unresolved(frame, inventory)
    expanded, groups = bind_both_grants(relabeled, inventory)
    receipt, revised = grounded.recover(source, expanded, limit=limit)
    if citations or groups:
        receipt.update(
            {
                "protocol": PROTOCOL,
                "frame_sha256": digest(stable(frame.model_dump(mode="json"))),
                "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
                "before": original["status"],
                "changes": [*citations, *groups, *receipt["changes"]],
            }
        )
    return receipt, revised


def reviews(root, source):
    seal, evidence, frames = captured.reviews(root, source)
    usable = {}
    for slot, original in frames.items():
        result, frame = recover(source, original)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
