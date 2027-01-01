"""Source-bound direct and exactly-one Cedar targets for the inline review format."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Annotated, Literal

from app.dsl.ast import FrozenModel
from pydantic import Field, TypeAdapter

from . import r88_reader_contract as reader
from . import r89_source_alternatives as legacy
from . import r812_frame_inline as prior
from . import r812_frame_target_domains as domains
from .study import digest, stable

InlineGrant = prior.InlineGrant
PROTOCOL = "policyproof-r812-inline-source-frame-v2"
INSTRUCTIONS = (
    "Interpret only the supplied source. Return one raw JSON object following response_schema. "
    "Use one grant for each independently sufficient route, including its action, document, "
    "activity, ownership, membership and approval conditions when stated. Cite issued sentence IDs. "
    "A local restriction targets grants and a waiver targets restrictions. "
    "Use direct when the source identifies the affected rules. List every affected rule, "
    "including every member of a stated group. Use one_of when the condition is known and "
    "the source leaves which single rule in a known set is affected open. "
    "For example, 'exactly one of the two reading grants' gives one_of with the two grant locators. "
    "Preserve the restriction and both alternatives in that case. For direct or one_of, "
    "give the source evidence that identifies the rules or alternative set. A rule locator "
    "uses the rule's first cited sentence and a 1-based occurrence only if multiple same-type "
    "rules start at that sentence. Use shared_use only to reuse the target of another local "
    "restriction or another waiver; its locator specifies that other use, not the rule it targets. "
    "Use target for source-constrained open bindings you cannot list, with source evidence for "
    "any cardinality or exclusions. Use global only for an explicit global restriction and "
    "supply evidence for any global alternative. Unresolved notes are for unknown source meaning "
    "that cannot be represented as alternative targets. A waiver must have a restriction to clear. "
    "Do not invent rule identifiers or infer global scope from missing evidence. Deny by default."
)


class RuleTarget(FrozenModel):
    kind: Literal["direct"] = "direct"
    rules: Annotated[tuple[prior.RuleLocator, ...], Field(min_length=1, max_length=12)]
    evidence: legacy.SourceReason


class OneOfTargets(FrozenModel):
    kind: Literal["one_of"] = "one_of"
    rules: Annotated[tuple[prior.RuleLocator, ...], Field(min_length=2, max_length=12)]
    evidence: legacy.SourceReason


class SharedUse(FrozenModel):
    kind: Literal["shared_use"] = "shared_use"
    use: prior.RuleLocator
    evidence: legacy.SourceReason


class LocalScope(FrozenModel):
    kind: Literal["local"] = "local"
    target: Annotated[
        prior.GrantTarget | RuleTarget | OneOfTargets | SharedUse, Field(discriminator="kind")
    ]


class InlineBarrier(FrozenModel):
    when: reader.Condition
    scope: Annotated[reader.GlobalScope | LocalScope, Field(discriminator="kind")]


class InlineWaiver(FrozenModel):
    when: reader.Condition
    target: Annotated[
        prior.BarrierTarget | RuleTarget | OneOfTargets | SharedUse, Field(discriminator="kind")
    ]


class InlineFrame(FrozenModel):
    grants: Annotated[tuple[InlineGrant, ...], Field(max_length=12)]
    barriers: Annotated[tuple[InlineBarrier, ...], Field(max_length=12)]
    waivers: Annotated[tuple[InlineWaiver, ...], Field(max_length=12)]
    unresolved: tuple[prior.UnresolvedClause, ...] = ()


class Reviewed(FrozenModel):
    status: Literal["reviewed"]
    frame: InlineFrame


REPLY = TypeAdapter(Annotated[Reviewed | prior.capture.Abstain, Field(discriminator="status")])


@dataclass(frozen=True)
class Compiled(prior.Compiled):
    required_targets: dict[str, tuple[str, ...]]


def rule_locators(rows):
    anchors = [row.when.sentence_ids[0] for row in rows]
    totals = Counter(anchors)
    seen = Counter()
    result = []
    for anchor in anchors:
        seen[anchor] += 1
        result.append(
            prior.RuleLocator(
                sentence_id=anchor, occurrence=seen[anchor] if totals[anchor] > 1 else None
            )
        )
    return tuple(result)


def lower(target, rules, locators, target_type, inventory):
    if isinstance(target, SharedUse):
        return prior.SharedTarget(use=target.use, evidence=target.evidence), None
    if not isinstance(target, (RuleTarget, OneOfTargets)):
        return target, None
    evidence = prior.cited(target.evidence, inventory)
    try:
        selected = tuple(sorted(prior.resolve(item, rules) for item in target.rules))
    except ValueError as error:
        raise ValueError(f"{target_type.__name__} {target.kind}: {error}") from error
    if len(set(selected)) != len(selected):
        raise ValueError("target locators must identify distinct rules")
    lowered = target_type(
        sentence_ids=evidence.sentence_ids,
        single_target=evidence if isinstance(target, OneOfTargets) or len(selected) == 1 else None,
        excludes=tuple(
            prior.Exclude(target=locator, evidence=evidence)
            for index, locator in enumerate(locators)
            if index not in selected
        ),
    )
    return lowered, (target.kind, selected, evidence)


def compile_inline(source: str, inline: InlineFrame) -> Compiled:
    """Resolve typed rule targets, preserving the existing host compiler and source evidence."""
    inline = InlineFrame.model_validate(inline.model_dump(mode="json", serialize_as_any=True))
    inventory = reader.sentence_inventory(source)
    grant_locators = rule_locators(inline.grants)
    barrier_locators = rule_locators(inline.barriers)
    restrictions, waivers = [], []
    explicit_scopes, explicit_waivers = {}, {}
    for index, barrier in enumerate(inline.barriers):
        scope = barrier.scope
        if isinstance(scope, LocalScope):
            target, selection = lower(
                scope.target, inline.grants, grant_locators, prior.GrantTarget, inventory
            )
            if selection is not None:
                explicit_scopes[index] = selection
            scope = prior.LocalScope(target=target)
        restrictions.append(prior.InlineBarrier(when=barrier.when, scope=scope))
    for index, waiver in enumerate(inline.waivers):
        target, selection = lower(
            waiver.target, inline.barriers, barrier_locators, prior.BarrierTarget, inventory
        )
        if selection is not None:
            explicit_waivers[index] = selection
        waivers.append(prior.InlineWaiver(when=waiver.when, target=target))
    compiler_input = prior.InlineFrame(
        grants=inline.grants,
        barriers=tuple(restrictions),
        waivers=tuple(waivers),
        unresolved=inline.unresolved,
    )
    compiled = prior.compile_inline(source, compiler_input)
    pins, selections = {}, {}
    for explicit, aliases, keys in (
        (explicit_scopes, compiled.scope_references, compiled.grant_ids),
        (explicit_waivers, compiled.waiver_references, compiled.barrier_ids),
    ):
        for index, (kind, selected, evidence) in explicit.items():
            alias = aliases[index]
            rule_ids = tuple(keys[position] for position in selected)
            if kind == "direct":
                pins[alias] = rule_ids
            selections[alias] = {
                "kind": kind,
                "rules": list(rule_ids),
                "evidence": evidence.model_dump(mode="json"),
            }
    return Compiled(
        frame=compiled.frame,
        grant_ids=compiled.grant_ids,
        barrier_ids=compiled.barrier_ids,
        scope_references=compiled.scope_references,
        waiver_references=compiled.waiver_references,
        evidence=compiled.evidence | {"explicit_targets": selections},
        required_targets=pins,
    )


def enumerate_compiled(source, compiled, *, limit=legacy.MAX_ASSIGNMENTS):
    result = domains.enumerate_readings(
        source, compiled.frame, compiled.required_targets, limit=limit
    )
    if result["status"] != "complete":
        return result
    choices = {
        alias: set(choice["rules"])
        for alias, choice in compiled.evidence["explicit_targets"].items()
        if choice["kind"] == "one_of"
    }
    if not choices:
        return result
    for alternative in result["alternatives"].values():
        for row in alternative["readings"]:
            for alias, pending in choices.items():
                binding = row["bindings"][alias]
                if binding is not None and len(binding) == 1:
                    pending.discard(binding[0])
    missing = {alias: sorted(pending) for alias, pending in choices.items() if pending}
    if missing:
        # A failed compatibility check cannot turn the remaining choice into a
        # supported definite decision when the source asserted both choices.
        return result | {
            "status": "incomplete",
            "unmaterialized_target_choices": missing,
            "provisional_alternatives": result["alternatives"],
            "alternatives": {},
        }
    return result


def packet(source, slot, capture_id):
    return prior.packet(source, slot, capture_id) | {
        "protocol": PROTOCOL,
        "instructions": INSTRUCTIONS,
        "response_schema": REPLY.json_schema(),
    }


def admit(raw, issued, *, limit=legacy.MAX_ASSIGNMENTS):
    source = issued["source"]
    if issued != packet(source, issued["reviewer"], issued["capture_id"]):
        raise ValueError("inline target packet changed")
    if type(limit) is not int or not 1 <= limit <= legacy.MAX_ASSIGNMENTS:
        raise ValueError("invalid target enumeration limit")
    receipt = {
        "protocol": PROTOCOL,
        "packet_sha256": digest(stable(issued)),
        "response_sha256": digest(raw),
    }
    try:
        reply = REPLY.validate_python(prior.capture.parse_json(raw))
        if isinstance(reply, prior.capture.Abstain):
            return receipt | {"status": "abstain", "note": reply.note}, None
        compiled = compile_inline(source, reply.frame)
        enumeration = enumerate_compiled(source, compiled, limit=limit)
    except (ValueError, RecursionError) as error:
        return receipt | {"status": "invalid", "error": str(error)}, None
    return receipt | {
        "status": enumeration["status"],
        "host_evidence": compiled.evidence,
        "enumeration": enumeration,
    }, compiled
