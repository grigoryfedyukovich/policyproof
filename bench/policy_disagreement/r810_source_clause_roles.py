"""Distinguish a Cedar approval gate and its exception from affirmative grants."""

from __future__ import annotations

import re
from dataclasses import replace

from . import r88_reader_contract as reader
from . import r89_scoped_author as author
from . import r89_source_alternatives as targets
from . import r810_frame_grounding as grounded
from . import r810_frame_scope as scope
from . import r810_frame_separate_approval as grants
from .study import stable
from .witness import cedar_domain

ACTION = r"edit(?:ing)?|read(?:ing)?"
DOCUMENT = r"(?:documents?|items?|records?|files?)"
ROLE = rf"{grants.ROLE}(?:[- ]{grants.ROLE})?"
GATE = re.compile(
    rf"(?:an? )?(?P<action>{ACTION}) (?:of )?(?:an? |the )?"
    rf"(?P<category>unrestricted|restricted) {DOCUMENT} "
    r"(?:normally )?(?:needs?|requires?) (?:temporary )?approval"
    rf"(?:,? with the sole exception of (?:an? )?(?P<repeat>{ACTION}) requested by "
    rf"(?:an?|the) (?P<role>{ROLE})"
    rf"| unless (?:the requester is|requested by) (?:an?|the) (?P<unless_role>{ROLE}))\.",
    re.IGNORECASE,
)
INDEPENDENT_APPROVAL = re.compile(
    r"\b(?:without regard to|regardless of|with or without|even without) "
    r"(?:temporary )?approval\b",
    re.IGNORECASE,
)


def action_of(word):
    return "read" if word.casefold().startswith("read") else "edit"


def clause(text):
    match = GATE.fullmatch(text)
    if match is None:
        return None
    action = action_of(match["action"])
    if match["repeat"] and action_of(match["repeat"]) != action:
        return None
    role = grants.role_terms(match["role"] or match["unless_role"])
    if not role:
        return None
    return action, match["category"].casefold() == "restricted", role


def affirmative(text):
    text = re.sub(r"^any ", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bwithout regard to\b", "regardless of", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\beven without (?:temporary )?approval\b",
        "regardless of approval",
        text,
        flags=re.IGNORECASE,
    )
    return grants.source_grant(text)


def grounds_grants(retained, inventory, blocked):
    """Require complete affirmative warrant and respect explicit independent approval."""
    expected = {}
    for sentence, span in inventory.items():
        literal = affirmative(span["text"])
        if literal is None:
            continue
        conditions = [
            grounded.condition(action, (sentence,), **literal.terms) for action in literal.actions
        ]
        if INDEPENDENT_APPROVAL.search(span["text"]) and any(
            targets.matching(item) & blocked for item in conditions
        ):
            return False
        expected[sentence] = conditions
    actual = {}
    for grant in retained:
        if len(grant.when.sentence_ids) != 1:
            return False
        (sentence,) = grant.when.sentence_ids
        actual.setdefault(sentence, []).append(grant.when)
    return actual.keys() == expected.keys() and all(
        len(items) == len(actual[sentence]) and all(item in actual[sentence] for item in items)
        for sentence, items in expected.items()
    )


def apply(frame, inventory):
    """Replace source-contradicted grant claims with the explicitly scoped gate."""
    gates = [
        (key, parsed)
        for key, span in inventory.items()
        if (parsed := clause(span["text"])) is not None
    ]
    if len(gates) != 1:
        return frame, []
    ((sentence, (action, restricted, who)),) = gates
    misplaced = [item for item in frame.grants if item.when.sentence_ids == (sentence,)]
    if not misplaced:
        return frame, []
    finding = grounded.named(sentence, inventory, "separate_approval_gate_and_exception") | {
        "span": [inventory[sentence]["start"], inventory[sentence]["end"]],
        "action": action,
        "restricted": restricted,
        "exception_terms": who,
        "unsupported_grants": sorted(item.key for item in misplaced),
        "clause_roles": ["prerequisite", "exception"],
    }
    removed = {item.key for item in misplaced}
    retained = tuple(item for item in frame.grants if item.key not in removed)
    gate = grounded.condition(action, (sentence,), restricted=restricted, approved=False)
    clearance = grounded.condition(action, (sentence,), **who)
    blocked = targets.matching(gate) - targets.matching(clearance)
    if (
        not retained
        or any(sentence in item.when.sentence_ids for item in retained)
        or any(sentence in item.when.sentence_ids for item in (*frame.barriers, *frame.waivers))
        or any(
            ref.kind == "grant" and removed & ref.excludes.keys()
            for ref in frame.references.values()
        )
        or not grounds_grants(retained, inventory, blocked)
        or not any(targets.matching(item.when) & blocked for item in retained)
    ):
        return frame, [finding | {"status": "withheld", "reason": "unverified_grant_or_gate_scope"}]
    barrier_key = f"host-source-approval/{sentence}"
    alias = f"host-source-approval-exception/{sentence}"
    keys = {item.key for item in (*frame.grants, *frame.barriers)} | frame.references.keys()
    if {barrier_key, alias} & keys:
        return frame, [finding | {"status": "withheld", "reason": "conflicting_rule_identity"}]
    barrier = targets.Barrier(
        key=barrier_key,
        when=gate,
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )
    proof = targets.SourceReason(
        sentence_ids=(sentence,),
        reason="The sole exception lifts the approval gate stated in the same clause.",
    )
    existing = targets.SourceReason(
        sentence_ids=(sentence,),
        reason="The source assigns this new requirement its own sole exception.",
    )
    references = {
        key: (
            ref.model_copy(update={"excludes": ref.excludes | {barrier_key: existing}})
            if ref.kind == "barrier"
            else ref
        )
        for key, ref in frame.references.items()
    }
    references[alias] = scope.exact_reference(
        "barrier",
        sentence,
        {item.key for item in frame.barriers} | {barrier_key},
        barrier_key,
        proof,
    )
    revised = frame.model_copy(
        update={
            "grants": retained,
            "barriers": (*frame.barriers, barrier),
            "waivers": (*frame.waivers, targets.Waiver(reference=alias, when=clearance)),
            "references": references,
        }
    )
    return revised, [finding | {"barrier": barrier_key, "clearance_reference": alias}]


def readings(enumeration):
    for vector, alternative in enumeration["alternatives"].items():
        for row in alternative["readings"]:
            yield vector, row["bindings"], reader.Reading.model_validate(row["reading"])


def verify_effect(before, after, inventory, change):
    """Independently replay each reading with grant removal and a Boolean approval mask."""
    alias, barrier_key = change["clearance_reference"], change["barrier"]
    sentence, action = change["sentence"], change["action"]
    removed = set(change["unsupported_grants"])
    gate = grounded.condition(action, (sentence,), restricted=change["restricted"], approved=False)
    clearance = grounded.condition(action, (sentence,), **change["exception_terms"])
    blocked = targets.matching(gate) - targets.matching(clearance)
    domain = cedar_domain()
    labels = "\n".join(map(reader.anchor, inventory))
    expected = {}
    for vector, bindings, reading in readings(before):
        compiled = reader.compile_reading(reading, reading.name, inventory, labels)
        if any(rule.scope and removed.intersection(rule.scope) for rule in compiled.barriers):
            return {"status": "removed_grant_has_dependent_restriction"}
        stripped = replace(
            compiled, grants=tuple(item for item in compiled.grants if item.key not in removed)
        )
        table = domain.table(author.compose(stripped))
        revised = "".join("1" if bit and i not in blocked else "0" for i, bit in enumerate(table))
        if any(old == "0" and new == "1" for old, new in zip(vector, revised, strict=True)):
            return {"status": "unintended_permission"}
        rows = [
            {
                "profile": i,
                "inputs": domain.rows[i],
                "reason": "approval_required" if table[i] else "unsupported_grant",
            }
            for i, (old, new) in enumerate(zip(vector, revised, strict=True))
            if old == "1" and new == "0"
        ]
        expected[stable(bindings)] = (revised, rows)
    witnesses = []
    for vector, bindings, reading in readings(after):
        if bindings.get(alias) != (barrier_key,):
            return {"status": "incorrect_clearance_binding"}
        (added,) = [item for item in reading.barriers if item.key == barrier_key]
        if (
            not isinstance(added.scope, reader.GlobalScope)
            or added.when != gate
            or added.clearances != (clearance,)
        ):
            return {"status": "incorrect_gate_or_clearance"}
        unchanged = {key: value for key, value in bindings.items() if key != alias}
        expected_row = expected.pop(stable(unchanged), None)
        if expected_row is None or vector != expected_row[0]:
            return {"status": "effect_outside_supported_roles"}
        witnesses.append({"bindings": unchanged, "withdrawn": expected_row[1]})
    if expected:
        return {"status": "missing_readings"}
    return {
        "status": "verified",
        "profiles_per_reading": len(domain.rows),
        "readings": witnesses,
    }
