"""Enumerate source-linked Cedar targets before comparing an author candidate."""

from __future__ import annotations

import argparse
from itertools import combinations
from pathlib import Path
from typing import Annotated, Literal

from app.dsl.ast import FrozenModel
from pydantic import Field

from . import r88_context as context
from . import r88_reader_contract as reader
from . import r89_scoped_author as scoped
from .mutations import expr_data
from .study import digest, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-source-alternatives-v1"
GLOBAL = "@global"
MAX_ASSIGNMENTS = 4096


class SourceReason(FrozenModel):
    sentence_ids: reader.Keys
    reason: reader.Text


class TargetReference(FrozenModel):
    kind: Literal["grant", "barrier"]
    sentence_ids: reader.Keys
    single_target: SourceReason | None = None
    excludes: dict[reader.Text, SourceReason] = Field(default_factory=dict)


class LocalScope(FrozenModel):
    kind: Literal["reference"]
    reference: reader.Text


class Barrier(FrozenModel):
    key: reader.Text
    when: reader.Condition
    scope: Annotated[reader.GlobalScope | LocalScope, Field(discriminator="kind")]


class Waiver(FrozenModel):
    when: reader.Condition
    reference: reader.Text


class SourceFrame(FrozenModel):
    grants: Annotated[tuple[reader.Grant, ...], Field(max_length=12)]
    barriers: Annotated[tuple[Barrier, ...], Field(max_length=12)]
    waivers: Annotated[tuple[Waiver, ...], Field(max_length=12)]
    references: Annotated[dict[reader.Text, TargetReference], Field(max_length=12)]
    unresolved: dict[reader.Text, reader.Text] = Field(default_factory=dict)


def indexed(rows):
    result = {row.key: row for row in rows}
    if len(result) != len(rows) or GLOBAL in result:
        raise ValueError("source rules require distinct unreserved keys")
    return result


def matching(condition):
    terms = condition.terms
    return {
        index
        for index, profile in enumerate(context.PROFILES)
        if (
            condition.action == "any"
            or profile[context.FIELDS.index("edit")] == (condition.action == "edit")
        )
        and all(profile[context.FIELDS.index(key)] == value for key, value in terms.items())
    }


def validate(frame, inventory, grants, barriers):
    def cite(ids):
        if len(set(ids)) != len(ids) or set(ids) - inventory.keys():
            raise ValueError("target evidence must cite distinct source sentences")

    if grants.keys() & barriers.keys():
        raise ValueError("grant and barrier IDs must be distinct")
    usage = {key: set() for key in frame.references}
    for barrier in barriers.values():
        if isinstance(barrier.scope, LocalScope):
            if barrier.scope.reference not in usage:
                raise ValueError("barrier scope names an unissued reference")
            usage[barrier.scope.reference].add("grant")
        else:
            cite(barrier.scope.sentence_ids)
    for waiver in frame.waivers:
        if waiver.reference not in usage:
            raise ValueError("waiver names an unissued reference")
        usage[waiver.reference].add("barrier")
    for key, ref in frame.references.items():
        if usage[key] != {ref.kind}:
            raise ValueError(f"reference is unused or used for different target types: {key}")
        options = {*grants, GLOBAL} if ref.kind == "grant" else barriers.keys()
        if ref.excludes.keys() - options:
            raise ValueError(f"exclusion names an unissued target: {key}")
        cite(ref.sentence_ids)
        reasons = [*ref.excludes.values(), *([ref.single_target] if ref.single_target else [])]
        for reason in reasons:
            cite(reason.sentence_ids)

    operative = set()
    for rule in (*frame.grants, *frame.barriers, *frame.waivers):
        cite(rule.when.sentence_ids)
        operative.update(rule.when.sentence_ids)
    for barrier in frame.barriers:
        if isinstance(barrier.scope, reader.GlobalScope):
            operative.update(barrier.scope.sentence_ids)
    for ref in frame.references.values():
        operative.update(ref.sentence_ids)
    cite(tuple(frame.unresolved))
    return sorted(
        inventory.keys() - operative - frame.unresolved.keys() - set(reader.host_notes(inventory))
    )


def choices(ids, single):
    for count in range(1, 2 if single else len(ids) + 1):
        yield from combinations(ids, count)


def assignments(groups, index=0):
    if index == len(groups):
        yield {}
        return
    key, scopes = groups[index]
    for scope in scopes:
        for rest in assignments(groups, index + 1):
            yield {key: scope, **rest}


def target_options(frame, grants, barriers, result):
    grant_matches = {key: matching(row.when) for key, row in grants.items()}
    barrier_matches = {key: matching(row.when) for key, row in barriers.items()}
    scope_refs, waiver_refs = [], []
    for key, ref in sorted(frame.references.items()):
        exclusions = result["exclusions"][key] = {
            target: {"kind": "source", **proof.model_dump(mode="json")}
            for target, proof in ref.excludes.items()
        }
        if ref.kind == "barrier":
            waiver_refs.append((key, ref))
            continue
        rules = [
            rule
            for rule in barriers.values()
            if isinstance(rule.scope, LocalScope) and rule.scope.reference == key
        ]
        for grant, profiles in grant_matches.items():
            if grant not in exclusions and not any(
                profiles & barrier_matches[rule.key] for rule in rules
            ):
                exclusions[grant] = {
                    "kind": "typed",
                    "reason": "grant and restrictions have disjoint conditions",
                }
        options = list(choices(sorted(grants.keys() - exclusions.keys()), ref.single_target))
        if GLOBAL not in exclusions:
            options.insert(0, None)
        scope_refs.append((key, options))
    return grant_matches, barrier_matches, scope_refs, waiver_refs


def materialize(
    frame, grants, barriers, scope_assignment, waiver_assignment, grant_matches, barrier_matches
):
    by_barrier = {key: [] for key in barriers}
    scopes = {
        key: scope_assignment[rule.scope.reference] if isinstance(rule.scope, LocalScope) else None
        for key, rule in barriers.items()
    }
    eligible = {
        key: set().union(*(grant_matches[grant] for grant in (grants if scope is None else scope)))
        & barrier_matches[key]
        for key, scope in scopes.items()
    }
    failures = []
    for waiver in frame.waivers:
        active = matching(waiver.when)
        citations = frame.references[waiver.reference].sentence_ids
        condition = waiver.when.model_copy(
            update={"sentence_ids": tuple(dict.fromkeys((*waiver.when.sentence_ids, *citations)))}
        )
        for target in waiver_assignment[waiver.reference]:
            if not (active & eligible[target]):
                failures.append(
                    {
                        "reference": waiver.reference,
                        "target": target,
                        "reason": "waiver and barrier do not overlap on an eligible affected grant",
                    }
                )
            by_barrier[target].append(condition)
    if failures:
        return None, failures
    rules = []
    for key, rule in barriers.items():
        scope = rule.scope
        if isinstance(scope, LocalScope):
            ids = frame.references[scope.reference].sentence_ids
            targets = scopes[key]
            if targets is None:
                scope = reader.GlobalScope(kind="global", sentence_ids=ids)
            else:
                scope = reader.GrantScope(kind="grants", grant_keys=targets, sentence_ids=ids)
        rules.append(
            reader.Barrier(key=key, when=rule.when, scope=scope, clearances=tuple(by_barrier[key]))
        )
    reading = reader.Reading(
        name="enumerated",
        grants=frame.grants,
        barriers=tuple(rules),
        context={},
        unresolved={},
    )
    return reading, failures


def enumerate_readings(source, frame, *, limit=MAX_ASSIGNMENTS):
    """Return compatible decision classes and source-linked reasons for exclusions.

    The frame describes the source only. A result with incomplete, empty, or
    truncated status is unusable for admission. Citation validation binds the
    reasons to source text. Their semantic fidelity is a separate requirement.
    """
    if type(limit) is not int or not 1 <= limit <= MAX_ASSIGNMENTS:
        raise ValueError("invalid target enumeration limit")
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    grants, barriers = indexed(frame.grants), indexed(frame.barriers)
    missing = validate(frame, inventory, grants, barriers)
    result = {
        "protocol": PROTOCOL,
        "source_sha256": digest(source.encode()),
        "limit": limit,
        "searched": 0,
        "missing_sentences": missing,
        "unresolved": frame.unresolved,
        "exclusions": {},
        "incompatible_assignments": [],
        "alternatives": {},
    }
    if missing or frame.unresolved:
        return result | {"status": "incomplete"}
    grant_profiles, barrier_profiles, scope_refs, waiver_refs = target_options(
        frame, grants, barriers, result
    )
    waiver_choices = [
        (key, list(choices(sorted(barriers.keys() - ref.excludes.keys()), ref.single_target)))
        for key, ref in waiver_refs
    ]
    if any(not options for _, options in (*scope_refs, *waiver_choices)):
        return result | {"status": "empty"}
    domain = cedar_domain()
    for scopes in assignments(scope_refs):
        for waivers in assignments(waiver_choices):
            if result["searched"] == limit:
                return result | {"status": "truncated"}
            result["searched"] += 1
            bindings = {**scopes, **waivers}
            reading, reasons = materialize(
                frame, grants, barriers, scopes, waivers, grant_profiles, barrier_profiles
            )
            if reading is None:
                result["incompatible_assignments"].append(
                    {"bindings": bindings, "reasons": reasons}
                )
                continue
            compiled = scoped.compose(
                reader.compile_reading(reading, reading.name, inventory, labels)
            )
            vector = "".join("1" if allow else "0" for allow in domain.table(compiled))
            alternative = result["alternatives"].setdefault(
                vector, {"formula": expr_data(compiled), "readings": []}
            )
            alternative["readings"].append(
                {"bindings": bindings, "reading": reading.model_dump(mode="json")}
            )
    return result | {"status": "complete" if result["alternatives"] else "empty"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("frame", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, default=MAX_ASSIGNMENTS)
    args = parser.parse_args()
    result = enumerate_readings(
        args.source.read_bytes().decode(),
        SourceFrame.model_validate(read(args.frame)),
        limit=args.limit,
    )
    write(args.output, result)


if __name__ == "__main__":
    main()
