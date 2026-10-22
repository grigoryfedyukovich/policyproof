"""Validate and expand explicitly bound CAR condition reuse.

No text interpretation, aliases, eligibility facts or equivalences are inferred.
All references and their evidence are checked before any rule is composed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.llm.schemas import ConditionScope, SourceExcerpt


@dataclass(frozen=True)
class ExpandedScope:
    conditions: tuple[dict[str, Any], ...]
    evidence: tuple[SourceExcerpt, ...]
    child: SourceExcerpt


def resolve_condition_scopes(atoms: list[dict], definitions: list[dict],
                             source_text: str | None) -> dict[int, ExpandedScope]:
    if not definitions and not any(a.get("scope_refs") for a in atoms if isinstance(a, dict)):
        return {}
    if source_text is None:
        raise ValueError("condition scope references require original policy source")
    if len(definitions) > 256:
        raise ValueError("condition scope definition limit exceeded")
    scopes: dict[str, ConditionScope] = {}

    def exact(excerpt: SourceExcerpt) -> None:
        if source_text[excerpt.start:excerpt.end] != excerpt.quote:
            raise ValueError("condition scope evidence does not match original source offsets")

    def key(excerpt: SourceExcerpt) -> tuple[int, int, str]:
        return excerpt.start, excerpt.end, excerpt.quote

    for raw in definitions:
        scope = ConditionScope.model_validate(raw)
        if scope.scope_id in scopes:
            raise ValueError("duplicate condition scope identity")
        exact(scope.evidence)
        for member in scope.members:
            exact(member)
            if scope.evidence.end > member.start:
                raise ValueError("condition scope must precede its governed child")
        if len({key(m) for m in scope.members}) != len(scope.members):
            raise ValueError("duplicate condition scope member")
        if len(set(scope.parents)) != len(scope.parents):
            raise ValueError("duplicate parent condition scope")
        scopes[scope.scope_id] = scope

    expanded: dict[str, tuple[str, ...]] = {}
    depths: dict[str, int] = {}

    def visit(sid: str, trail: tuple[str, ...] = ()) -> tuple[str, ...]:
        if sid in trail:
            raise ValueError("condition scope reference cycle")
        if len(trail) >= 64:
            raise ValueError("condition scope nesting limit exceeded")
        if sid not in scopes:
            raise ValueError(f"missing condition scope reference {sid!r}")
        if sid in expanded:
            return expanded[sid]
        scope = scopes[sid]
        ids: list[str] = []
        for parent_id in scope.parents:
            # Traverse first so missing references/cycles cannot be hidden by evidence errors.
            inherited = visit(parent_id, (*trail, sid))
            parent = scopes[parent_id]
            if parent.direction != scope.direction:
                raise ValueError("parent condition scope direction mismatch")
            if parent.evidence.end > scope.evidence.start:
                raise ValueError("parent condition scope must precede nested scope")
            if not {key(m) for m in scope.members} <= {key(m) for m in parent.members}:
                raise ValueError("nested condition scope members are not bound by parent")
            ids.extend(inherited)
        depths[sid] = 1 + max((depths[p] for p in scope.parents), default=0)
        if depths[sid] > 64:
            raise ValueError("condition scope nesting limit exceeded")
        expanded[sid] = tuple(dict.fromkeys([*ids, sid]))
        return expanded[sid]

    for sid in scopes:
        visit(sid)

    result = {}
    for index, raw in enumerate(atoms):
        if not isinstance(raw, dict) or not raw.get("scope_refs"):
            continue
        refs = raw["scope_refs"]
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs) or len(set(refs)) != len(refs):
            raise ValueError("invalid/duplicate condition scope references")
        if (raw.get("unsupported") or raw.get("relation") not in ("enables", "necessary")
                or not raw.get("action") or raw.get("scope_quote") or raw.get("scope_conditions")):
            raise ValueError("condition scope reference requires an unmixed enables/necessary action rule")
        child = SourceExcerpt.model_validate(raw.get("source_evidence"))
        if child.quote != raw.get("source_quote"):
            raise ValueError("child source evidence does not match rule quote")
        exact(child)
        ids = tuple(dict.fromkeys(sid for ref in refs for sid in visit(ref)))
        for sid in ids:
            scope = scopes[sid]
            if scope.direction != raw["relation"]:
                raise ValueError("condition scope direction does not match rule relation")
            if key(child) not in {key(m) for m in scope.members}:
                raise ValueError("rule is not an explicitly bound condition scope member")
        result[index] = ExpandedScope(
            conditions=tuple(scopes[sid].condition.model_dump(exclude_none=True) for sid in ids),
            evidence=tuple(scopes[sid].evidence for sid in ids), child=child,
        )
    return result
