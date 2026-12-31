"""Compile inline Cedar source references into the existing typed frame."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

from app.dsl.ast import FrozenModel
from pydantic import Field, TypeAdapter

from . import r88_reader_contract as reader
from . import r89_frame_review as capture
from . import r89_source_alternatives as legacy
from .study import digest, stable

PROTOCOL = "policyproof-r812-inline-source-frame-v1"
INSTRUCTIONS = (
    "Interpret only the supplied source. Return one raw JSON object using the response schema. "
    "Use one grant per independently sufficient permission. "
    "For a restriction, explicitly give global scope with its evidence or a local target on that "
    "restriction. A waiver has its own inline target and can clear only a restriction. Cite "
    "issued sentence IDs. Do not assign rule or reference keys or declare references separately. "
    "To exclude a grant or restriction, identify its first cited sentence; give the 1-based "
    "occurrence within rules of that type starting at the same sentence only when needed to "
    "distinguish them. Cite why the target is excluded. The host enumerates the remaining "
    "choices. Give single_target with evidence only when exactly one target is supported. "
    "For an explicit global alternative to a local scope, give its own source evidence. "
    "Use same_target only for uses demonstrably referring to the same target, with source "
    "evidence and the first citation of the other use (a restriction for a local scope or "
    "a waiver for a waiver). Identical target wording alone cannot establish shared identity. "
    "For unresolved meaning, give the issued sentence ID and a reason in unresolved. "
    "Do not turn an unknown target into global scope. Deny by default."
)


class RuleLocator(FrozenModel):
    sentence_id: reader.Text
    occurrence: Annotated[int, Field(strict=True, ge=1)] | None = None


class Exclude(FrozenModel):
    target: RuleLocator
    evidence: legacy.SourceReason


class TargetEvidence(FrozenModel):
    kind: Literal["target"] = "target"
    sentence_ids: reader.Keys
    phrase: reader.Text | None = None
    single_target: legacy.SourceReason | None = None
    excludes: tuple[Exclude, ...] = ()


class BarrierTarget(TargetEvidence):
    pass


class GrantTarget(TargetEvidence):
    global_alternative: legacy.SourceReason | None = None
    excludes_global: legacy.SourceReason | None = None


class SharedTarget(FrozenModel):
    kind: Literal["same_target"] = "same_target"
    use: RuleLocator
    evidence: legacy.SourceReason


class LocalScope(FrozenModel):
    kind: Literal["local"] = "local"
    target: Annotated[GrantTarget | SharedTarget, Field(discriminator="kind")]


class InlineGrant(FrozenModel):
    when: reader.Condition


class InlineBarrier(FrozenModel):
    when: reader.Condition
    scope: Annotated[reader.GlobalScope | LocalScope, Field(discriminator="kind")]


class InlineWaiver(FrozenModel):
    when: reader.Condition
    target: Annotated[BarrierTarget | SharedTarget, Field(discriminator="kind")]


class UnresolvedClause(FrozenModel):
    sentence_id: reader.Text
    reason: reader.Text


class InlineFrame(FrozenModel):
    grants: Annotated[tuple[InlineGrant, ...], Field(max_length=12)]
    barriers: Annotated[tuple[InlineBarrier, ...], Field(max_length=12)]
    waivers: Annotated[tuple[InlineWaiver, ...], Field(max_length=12)]
    unresolved: tuple[UnresolvedClause, ...] = ()


class Reviewed(FrozenModel):
    status: Literal["reviewed"]
    frame: InlineFrame


REPLY = TypeAdapter(Annotated[Reviewed | capture.Abstain, Field(discriminator="status")])


@dataclass(frozen=True)
class Compiled:
    frame: legacy.SourceFrame
    grant_ids: tuple[str, ...]
    barrier_ids: tuple[str, ...]
    scope_references: tuple[str | None, ...]
    waiver_references: tuple[str, ...]
    evidence: dict


def cite(ids, inventory):
    unknown = set(ids) - inventory.keys()
    if unknown:
        raise ValueError(f"unknown source sentences: {', '.join(sorted(unknown))}")
    return tuple(dict.fromkeys(ids))


def cited(item, inventory):
    return item.model_copy(update={"sentence_ids": cite(item.sentence_ids, inventory)})


def resolve(locator, rows):
    matches = [
        index for index, row in enumerate(rows) if row.when.sentence_ids[0] == locator.sentence_id
    ]
    if locator.occurrence is None:
        if len(matches) != 1:
            raise ValueError(f"source locator is missing or ambiguous: {locator.sentence_id}")
        return matches[0]
    if locator.occurrence > len(matches):
        raise ValueError(f"source locator occurrence does not exist: {locator.sentence_id}")
    return matches[locator.occurrence - 1]


def declaration(target, kind, rows, keys, inventory):
    ids = cite(target.sentence_ids, inventory)
    if target.phrase is not None and not any(
        target.phrase in inventory[key]["text"] for key in ids
    ):
        raise ValueError("the target phrase does not occur in its cited source")
    excluded = {}
    single = cited(target.single_target, inventory) if target.single_target else None
    for row in target.excludes:
        key = keys[resolve(row.target, rows)]
        proof = cited(row.evidence, inventory)
        if key in excluded and excluded[key] != proof:
            raise ValueError("different exclusion evidence names the same rule")
        excluded[key] = proof
    evidence = {"sentence_ids": ids, "phrase": target.phrase}
    if kind == "grant":
        if not isinstance(target, GrantTarget):
            raise ValueError("local scope needs grant-target evidence")
        if target.global_alternative is not None:
            if target.excludes_global is not None:
                raise ValueError("global scope is both supported and excluded")
            evidence["global_alternative"] = cited(target.global_alternative, inventory).model_dump(
                mode="json"
            )
        else:
            excluded[legacy.GLOBAL] = (
                cited(target.excludes_global, inventory)
                if target.excludes_global
                else legacy.SourceReason(
                    sentence_ids=ids, reason="Only the inline local scope is supported."
                )
            )
    elif isinstance(target, GrantTarget):
        raise ValueError("waivers can target restrictions only")
    return legacy.TargetReference(
        kind=kind, sentence_ids=ids, single_target=single, excludes=excluded
    ), evidence


def compile_references(uses, selecting, selected, keys, kind, inventory):
    """Resolve explicit sharing in one namespace and compile the full declarations."""
    declarations, receipts, aliases = {}, {}, {}
    selecting_targets = [selecting(row) for row in uses]

    def bind(index, visited):
        if index in aliases:
            return aliases[index]
        if index in visited:
            raise ValueError("cycle in shared target evidence")
        target = selecting_targets[index]
        site = f"{kind}-use/{index + 1}"
        if target is None:
            raise ValueError("a shared target must name another inline target")
        if isinstance(target, SharedTarget):
            proof = cited(target.evidence, inventory)
            other = resolve(target.use, uses)
            alias = bind(other, visited | {index})
            receipts[site] = {
                "reference": alias,
                "shares_with": f"{kind}-use/{other + 1}",
                "evidence": proof.model_dump(mode="json"),
            }
        else:
            alias = f"{kind}-reference/{index + 1}"
            declarations[alias], evidence = declaration(target, kind, selected, keys, inventory)
            receipts[site] = {"reference": alias, **evidence}
        aliases[index] = alias
        return alias

    bindings = tuple(
        bind(index, set()) if target is not None else None
        for index, target in enumerate(selecting_targets)
    )
    return bindings, declarations, receipts


def compile_inline(source: str, inline: InlineFrame) -> Compiled:
    """Assign host identities, check issued citations and preserve unresolved source."""
    inline = InlineFrame.model_validate(inline.model_dump(mode="json", serialize_as_any=True))
    inventory = reader.sentence_inventory(source)
    cite(tuple(note.sentence_id for note in inline.unresolved), inventory)
    unresolved = {}
    for note in inline.unresolved:
        if unresolved.setdefault(note.sentence_id, note.reason) != note.reason:
            raise ValueError("one source sentence has conflicting unresolved notes")
    grant_keys = tuple(f"grant/{i + 1}" for i in range(len(inline.grants)))
    barrier_keys = tuple(f"barrier/{i + 1}" for i in range(len(inline.barriers)))
    local, grants, from_scopes = compile_references(
        inline.barriers,
        lambda row: row.scope.target if isinstance(row.scope, LocalScope) else None,
        inline.grants,
        grant_keys,
        "grant",
        inventory,
    )
    clearances, barriers, from_waivers = compile_references(
        inline.waivers, lambda row: row.target, inline.barriers, barrier_keys, "barrier", inventory
    )
    frame = legacy.SourceFrame(
        grants=tuple(
            reader.Grant(key=key, when=cited(row.when, inventory))
            for key, row in zip(grant_keys, inline.grants, strict=True)
        ),
        barriers=tuple(
            legacy.Barrier(
                key=key,
                when=cited(row.when, inventory),
                scope=(
                    legacy.LocalScope(kind="reference", reference=alias)
                    if alias is not None
                    else cited(row.scope, inventory)
                ),
            )
            for key, row, alias in zip(barrier_keys, inline.barriers, local, strict=True)
        ),
        waivers=tuple(
            legacy.Waiver(when=cited(row.when, inventory), reference=alias)
            for row, alias in zip(inline.waivers, clearances, strict=True)
        ),
        references=grants | barriers,
        unresolved=unresolved,
    )
    legacy.validate(frame, inventory, legacy.indexed(frame.grants), legacy.indexed(frame.barriers))
    return Compiled(frame, grant_keys, barrier_keys, local, clearances, from_scopes | from_waivers)


def packet(source, slot, capture_id):
    """Build the source-only packet for future registered inline captures."""
    return capture.packet(source, slot, capture_id) | {
        "protocol": PROTOCOL,
        "instructions": INSTRUCTIONS,
        "response_schema": REPLY.json_schema(),
    }


def admit(raw, issued, *, limit=legacy.MAX_ASSIGNMENTS):
    """Bind a source-only submission, compile it, and retain a held frame when needed."""
    source = issued["source"]
    if issued != packet(source, issued["reviewer"], issued["capture_id"]):
        raise ValueError("inline packet changed")
    if type(limit) is not int or not 1 <= limit <= legacy.MAX_ASSIGNMENTS:
        raise ValueError("invalid target enumeration limit")
    receipt = {
        "protocol": PROTOCOL,
        "packet_sha256": digest(stable(issued)),
        "response_sha256": digest(raw),
    }
    try:
        reply = REPLY.validate_python(capture.parse_json(raw))
        if isinstance(reply, capture.Abstain):
            return receipt | {"status": "abstain", "note": reply.note}, None
        compiled = compile_inline(source, reply.frame)
        enumeration = legacy.enumerate_readings(source, compiled.frame, limit=limit)
    except (ValueError, RecursionError) as error:
        return receipt | {"status": "invalid", "error": str(error)}, None
    return receipt | {
        "status": enumeration["status"],
        "host_evidence": compiled.evidence,
        "enumeration": enumeration,
    }, compiled
