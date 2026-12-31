"""Migrate legacy source frames and verify semantic preservation under host identities."""

from __future__ import annotations

from collections import Counter

from . import r88_reader_contract as reader
from . import r89_source_alternatives as legacy
from . import r812_frame_inline as inline
from .study import stable


def _locators(rows):
    anchors = [row.when.sentence_ids[0] for row in rows]
    counts = Counter(anchors)
    occurrences = Counter()
    result = []
    for sentence_id in anchors:
        occurrences[sentence_id] += 1
        result.append(
            inline.RuleLocator(
                sentence_id=sentence_id,
                occurrence=occurrences[sentence_id] if counts[sentence_id] > 1 else None,
            )
        )
    return result


def _target(ref, use, locators):
    if use is not None:
        return inline.SharedTarget(
            kind="same_target",
            use=use,
            evidence=legacy.SourceReason(
                sentence_ids=ref.sentence_ids,
                reason="The archived uses cite one shared reference declaration.",
            ),
        )
    fields = {
        "kind": "target",
        "sentence_ids": ref.sentence_ids,
        "single_target": ref.single_target,
        "excludes": tuple(
            inline.Exclude(target=locators[key], evidence=reason)
            for key, reason in ref.excludes.items()
            if key != legacy.GLOBAL
        ),
    }
    if ref.kind == "barrier":
        return inline.BarrierTarget(**fields)
    excludes_global = ref.excludes.get(legacy.GLOBAL)
    global_alternative = (
        legacy.SourceReason(
            sentence_ids=ref.sentence_ids,
            reason="The archived target declaration allowed a global interpretation.",
        )
        if excludes_global is None
        else None
    )
    return inline.GrantTarget(
        **fields,
        excludes_global=excludes_global,
        global_alternative=global_alternative,
    )


def from_legacy(source: str, frame: legacy.SourceFrame) -> inline.InlineFrame:
    """Convert structurally valid archived evidence using sentence-linked use sites."""
    grants = legacy.indexed(frame.grants)
    barriers = legacy.indexed(frame.barriers)
    legacy.validate(frame, reader.sentence_inventory(source), grants, barriers)

    grant_locators = dict(zip(grants, _locators(frame.grants), strict=True))
    barrier_uses = _locators(frame.barriers)
    barrier_locators = dict(zip(barriers, barrier_uses, strict=True))
    declared = {}
    inline_barriers = []
    for row, location in zip(frame.barriers, barrier_uses, strict=True):
        scope = row.scope
        if isinstance(scope, legacy.LocalScope):
            alias = scope.reference
            ref = frame.references[alias]
            target = _target(ref, declared.get(alias), grant_locators)
            declared.setdefault(alias, location)
            scope = inline.LocalScope(kind="local", target=target)
        inline_barriers.append(inline.InlineBarrier(when=row.when, scope=scope))

    inline_waivers = []
    for row, location in zip(frame.waivers, _locators(frame.waivers), strict=True):
        alias = row.reference
        ref = frame.references[alias]
        target = _target(ref, declared.get(alias), barrier_locators)
        declared.setdefault(alias, location)
        inline_waivers.append(inline.InlineWaiver(when=row.when, target=target))

    return inline.InlineFrame(
        grants=tuple(inline.InlineGrant(when=row.when) for row in frame.grants),
        barriers=tuple(inline_barriers),
        waivers=tuple(inline_waivers),
        unresolved=tuple(
            inline.UnresolvedClause(sentence_id=key, reason=reason)
            for key, reason in frame.unresolved.items()
        ),
    )


def _reference_map(frame, compiled):
    scopes = (
        row.scope.reference if isinstance(row.scope, legacy.LocalScope) else None
        for row in frame.barriers
    )
    uses = (
        *zip(scopes, compiled.scope_references, strict=True),
        *zip(
            (row.reference for row in frame.waivers),
            compiled.waiver_references,
            strict=True,
        ),
    )
    mapped = {}
    for old, new in uses:
        if old is None and new is None:
            continue
        if old is None or new is None or mapped.setdefault(old, new) != new:
            raise ValueError("legacy reference sharing or scope changed during inline compilation")
    if mapped.keys() != frame.references.keys() or (
        len(set(mapped.values())) != len(mapped)
        or set(mapped.values()) != compiled.frame.references.keys()
    ):
        raise ValueError("inline compilation changed the reference identity partition")
    return mapped


def _renamed_frame(frame, rules, references):
    barriers = []
    for row in frame.barriers:
        scope = row.scope
        if isinstance(scope, legacy.LocalScope):
            scope = scope.model_copy(update={"reference": references[scope.reference]})
        barriers.append(row.model_copy(update={"key": rules[row.key], "scope": scope}))
    return frame.model_copy(
        update={
            "grants": tuple(row.model_copy(update={"key": rules[row.key]}) for row in frame.grants),
            "barriers": tuple(barriers),
            "waivers": tuple(
                row.model_copy(update={"reference": references[row.reference]})
                for row in frame.waivers
            ),
            "references": {
                references[key]: row.model_copy(
                    update={
                        "excludes": {
                            rules[target] if target != legacy.GLOBAL else target: proof
                            for target, proof in row.excludes.items()
                        }
                    }
                )
                for key, row in frame.references.items()
            },
        }
    )


def _bindings(bindings, rules, references):
    return {
        references[key]: sorted(rules[target] for target in value) if value is not None else None
        for key, value in bindings.items()
    }


def _materialized(row, rules, references):
    original = row["reading"]
    barriers = []
    for barrier in original["barriers"]:
        scope = barrier["scope"]
        if scope["kind"] == "grants":
            scope = scope | {"grant_keys": sorted(rules[key] for key in scope["grant_keys"])}
        barriers.append(barrier | {"key": rules[barrier["key"]], "scope": scope})
    reading = original | {
        "grants": [grant | {"key": rules[grant["key"]]} for grant in original["grants"]],
        "barriers": barriers,
    }
    return stable({"bindings": _bindings(row["bindings"], rules, references), "reading": reading})


def _incompatible(row, rules, references):
    reasons = [
        reason | {"reference": references[reason["reference"]], "target": rules[reason["target"]]}
        for reason in row["reasons"]
    ]
    return (
        stable(_bindings(row["bindings"], rules, references)),
        tuple(sorted(map(stable, reasons))),
    )


def verify_equivalence(source: str, frame: legacy.SourceFrame, compiled: inline.Compiled) -> dict:
    """Prove preservation across the finite profile domain and every complete binding."""
    rules = dict(
        (
            *zip((row.key for row in frame.grants), compiled.grant_ids, strict=True),
            *zip((row.key for row in frame.barriers), compiled.barrier_ids, strict=True),
        )
    )
    if len(set(rules.values())) != len(rules) or set(rules.values()) != {
        row.key for row in (*compiled.frame.grants, *compiled.frame.barriers)
    }:
        raise ValueError("inline compilation changed the rule identity partition")
    references = _reference_map(frame, compiled)
    if _renamed_frame(frame, rules, references) != compiled.frame:
        raise ValueError("inline compilation changed a legacy rule or its source evidence")

    archived = legacy.enumerate_readings(source, frame)
    revised = legacy.enumerate_readings(source, compiled.frame)
    if "truncated" in (archived["status"], revised["status"]):
        raise ValueError("cannot verify complete preservation over truncated bindings")
    for field in ("status", "searched", "missing_sentences", "unresolved"):
        if archived[field] != revised[field]:
            raise ValueError(f"inline compilation changed the legacy {field}")
    renamed_exclusions = {
        references[key]: {
            rules[target] if target != legacy.GLOBAL else target: reason
            for target, reason in exclusions.items()
        }
        for key, exclusions in archived["exclusions"].items()
    }
    if renamed_exclusions != revised["exclusions"]:
        raise ValueError("inline compilation changed the set of excluded targets")
    before, after = archived["alternatives"], revised["alternatives"]
    if before.keys() != after.keys():
        raise ValueError("inline compilation changed the complete decision-class set")
    host_rules = {key: key for key in rules.values()}
    host_references = {key: key for key in references.values()}
    for vector, alternative in before.items():
        original = Counter(_materialized(row, rules, references) for row in alternative["readings"])
        compiled_readings = Counter(
            _materialized(row, host_rules, host_references) for row in after[vector]["readings"]
        )
        if original != compiled_readings:
            raise ValueError("inline compilation changed materialized source-linked bindings")
    rejected_before = Counter(
        _incompatible(row, rules, references) for row in archived["incompatible_assignments"]
    )
    rejected_after = Counter(
        _incompatible(row, host_rules, host_references)
        for row in revised["incompatible_assignments"]
    )
    if rejected_before != rejected_after:
        raise ValueError("inline compilation changed the set of incompatible bindings")
    return {
        "status": "preserved",
        "enumeration_status": archived["status"],
        "decision_classes": len(before),
        "executable_bindings": sum(len(row["readings"]) for row in before.values()),
        "incompatible_bindings": len(archived["incompatible_assignments"]),
        "searched_bindings": archived["searched"],
        "rule_identity_map": rules,
        "reference_identity_map": references,
    }
