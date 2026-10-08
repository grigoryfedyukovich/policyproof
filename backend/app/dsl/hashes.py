from __future__ import annotations

from typing import Any

from app.dsl.ast import AliasDecl, EnumDecl, GroupDecl, PolicyModule, Rule, SymbolDecl
from app.dsl.canonicalize import canonicalize_rule, semantic_hash


def _declaration_payload(item: EnumDecl | SymbolDecl | AliasDecl | GroupDecl) -> dict[str, Any]:
    payload = item.model_dump(
        mode="json",
        exclude_none=True,
        exclude={"provenance", "status"},
    )
    if isinstance(item, EnumDecl):
        # Enum ordinals are an implementation detail; policy expressions refer to
        # member names, so declaration order and member order are non-semantic.
        payload["members"] = sorted(payload["members"])
    elif isinstance(item, SymbolDecl):
        payload["aliases"] = sorted(payload.get("aliases", []), key=str.casefold)
        # ``exclusive`` is diagnostic-only in B0+ v1, so it is intentionally
        # non-semantic. Actor identity, however, participates in deterministic
        # answer matching. Canonicalize it against the symbol id so redundant
        # metadata (e.g. may_court_X with or without actor="court") hashes the
        # same, while a genuinely conflicting actor annotation changes the hash.
        from app.policy_builder.b0plus import actor_from_symbol_id

        sid = str(payload.get("symbol_id") or "")
        inferred_actor = actor_from_symbol_id(sid)
        effective_actor = str(payload.get("actor") or inferred_actor or "applicant")
        if effective_actor == "applicant":
            if inferred_actor == "applicant":
                payload.pop("actor", None)
            else:
                # Explicit applicant overrides an ambiguous role-like stem.
                # Keep this distinction in the hash because it changes
                # deterministic question matching.
                payload["actor"] = "applicant"
            payload.pop("actor_label", None)
        else:
            payload["actor"] = effective_actor
            if effective_actor != "other":
                payload.pop("actor_label", None)
        payload.pop("exclusive", None)

    elif isinstance(item, GroupDecl):
        # Attribute order is likewise non-semantic -- forall/exists reference
        # attributes by name, never by position.
        payload["attributes"] = sorted(payload["attributes"])
    return payload


def _declaration_key(payload: dict[str, Any]) -> tuple[str, str]:
    return (
        str(payload["kind"]),
        str(
            payload.get("enum_id")
            or payload.get("symbol_id")
            or payload.get("group_id")
            or payload.get("alias_id")
        ),
    )


def _rule_payload(rule: Rule) -> dict[str, Any]:
    canonical = canonicalize_rule(rule)
    return canonical.model_dump(
        mode="json",
        exclude_none=True,
        exclude={"name", "provenance", "review_status", "author", "rule_id", "source_relation", "source_condition", "source_outcome", "source_atom_index", "source_quote", "source_transform"},
    )


def module_semantic_hash(module: PolicyModule) -> str:
    """Hash logical content independently of presentation and tuple ordering."""

    declarations = sorted(
        (_declaration_payload(item) for item in module.declarations),
        key=_declaration_key,
    )
    rules = [_rule_payload(rule) for rule in module.rules]
    rules.sort(key=semantic_hash)
    return semantic_hash(
        {
            "dsl_version": module.dsl_version,
            "declarations": declarations,
            "rules": rules,
        }
    )
