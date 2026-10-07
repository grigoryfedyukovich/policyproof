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
        # Actor/exclusive are matching diagnostics, not solver-visible. Non-
        # applicant actors already change the symbol_id (may_court_X).
        for key in ("actor", "actor_label", "exclusive"):
            payload.pop(key, None)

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
