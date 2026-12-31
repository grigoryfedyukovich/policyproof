"""Bind a literal Cedar suspension clause to all grants for its named action."""

from __future__ import annotations

import re
from collections import defaultdict

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_approval_prerequisite as prior
from . import r810_frame_grounding as grounded
from . import r810_frame_scope as scope
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-universal-scope-v1"
SUSPENDED = r"(?:when|while) (?:a|the) requester is suspended"
NONE_APPLIES = r"none of the (?P<action>reading|editing) grants appl(?:ies|y)"
UNIVERSAL_SUSPENSION = (
    re.compile(rf"{SUSPENDED}, {NONE_APPLIES}\.", re.IGNORECASE),
    re.compile(rf"{NONE_APPLIES} {SUSPENDED}\.", re.IGNORECASE),
)


def suspended_action(text):
    for pattern in UNIVERSAL_SUSPENSION:
        if match := pattern.fullmatch(text):
            return grounded.action_of(match["action"])
    return None


def decision_classes(enumeration, omit, *, require=None):
    """Group decision classes by the bindings for all unaffected references."""
    grouped = defaultdict(set)
    for vector, alternative in enumeration["alternatives"].items():
        for row in alternative["readings"]:
            bound = row["bindings"]
            if require is not None:
                reference, grants = require
                selected = bound[reference]
                if selected is not None and not grants.issubset(selected):
                    continue
            key = stable({name: value for name, value in bound.items() if name not in omit})
            grouped[key].add(vector)
    return grouped


def has_partial_scope(enumeration, reference, grants):
    return any(
        (selected := row["bindings"][reference]) is not None and not grants.issubset(selected)
        for alternative in enumeration["alternatives"].values()
        for row in alternative["readings"]
    )


def may_clear(enumeration, barrier):
    return any(
        item["key"] == barrier.key and item["clearances"]
        for alternative in enumeration["alternatives"].values()
        for row in alternative["readings"]
        for item in row["reading"]["barriers"]
    )


def exact_scopes(frame, barrier, sentence, grants):
    """Use existing singleton references to encode the required union of routes."""
    reference = barrier.scope.reference
    known = set(frame.references) | {item.key for item in (*frame.grants, *frame.barriers)}
    universe = {item.key for item in frame.grants} | {targets.GLOBAL}
    refs = {key: value for key, value in frame.references.items() if key != reference}
    split = []
    for index, key in enumerate(sorted(grants)):
        alias = f"host-all-suspension-scope/{sentence}/{index}"
        barrier_id = f"host-all-suspension-barrier/{sentence}/{index}" if index else barrier.key
        if alias in known or (index and barrier_id in known):
            return None, ()
        proof = targets.SourceReason(
            sentence_ids=(sentence,),
            reason="The universal suspension covers each grant for the named action.",
        )
        refs[alias] = scope.exact_reference("grant", sentence, universe, key, proof)
        split.append(
            barrier.model_copy(
                update={
                    "key": barrier_id,
                    "scope": targets.LocalScope(kind="reference", reference=alias),
                }
            )
        )
    barriers = tuple(item for item in frame.barriers if item != barrier) + tuple(split)
    return frame.model_copy(
        update={"barriers": barriers, "references": refs}
    ), refs.keys() - frame.references.keys()


def bind_clause(source, frame, enumeration, sentence, action, limit):
    cited = [barrier for barrier in frame.barriers if sentence in barrier.when.sentence_ids]
    local = [barrier for barrier in cited if isinstance(barrier.scope, targets.LocalScope)]
    if not local:
        return frame, enumeration, None
    expected = grounded.condition(action, (sentence,), suspended=True)
    affected = targets.matching(expected)
    grants = {item.key for item in frame.grants if targets.matching(item.when) & affected}
    if not any(has_partial_scope(enumeration, item.scope.reference, grants) for item in local):
        return frame, enumeration, None
    if len(cited) != 1 or local[0].when != expected:
        return frame, enumeration, {"status": "unverified_barrier"}
    (barrier,) = local
    reference = barrier.scope.reference
    ref = frame.references[reference]
    reasons = list(ref.excludes.values()) + ([ref.single_target] if ref.single_target else [])
    if (
        ref.sentence_ids != (sentence,)
        or any(reason.sentence_ids != (sentence,) for reason in reasons)
        or any(item != barrier and item.scope == barrier.scope for item in frame.barriers)
        or may_clear(enumeration, barrier)
    ):
        return frame, enumeration, {"status": "unresolved_scope_or_clearance"}
    whole = decision_classes(enumeration, {reference}, require=(reference, grants))
    if whole.keys() != decision_classes(enumeration, {reference}).keys():
        return frame, enumeration, {"status": "missing_universal_binding"}
    revised, created = exact_scopes(frame, barrier, sentence, grants)
    if revised is None:
        return frame, enumeration, {"status": "reserved_key_collision"}
    checked = grounded.frame_status(source, revised, limit)
    if checked["status"] != "complete" or decision_classes(checked, created) != whole:
        return (
            frame,
            enumeration,
            {"status": "unverified_bindings", "rewrite_status": checked["status"]},
        )
    return (
        revised,
        checked,
        {"status": "bound_all_grants", "action": action, "grants": sorted(grants)},
    )


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    receipt, revised = prior.recover(source, frame, limit=limit)
    checked = receipt["enumeration"]
    if checked["status"] != "complete":
        return receipt, revised
    inventory = reader.sentence_inventory(source)
    changes, issues = [], []
    for sentence, span in inventory.items():
        action = suspended_action(span["text"])
        if action is None:
            continue
        revised, checked, proof = bind_clause(source, revised, checked, sentence, action, limit)
        if proof is None:
            continue
        if proof["status"] == "bound_all_grants":
            changes.append(
                grounded.named(sentence, inventory, "bind_all_suspended_action_grants") | proof
            )
        else:
            issues.append(
                grounded.named(sentence, inventory, "unverified_universal_suspension_scope") | proof
            )
    if not changes and not issues:
        return receipt, revised
    if issues:
        checked = checked | {"status": "source_conflict", "provisional_status": checked["status"]}
    return receipt | {
        "protocol": PROTOCOL,
        "enumeration": checked,
        "changes": [*receipt["changes"], *changes],
        "source_issues": [*receipt.get("source_issues", ()), *issues],
        "recovered_sha256": digest(stable(revised.model_dump(mode="json"))),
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
