from __future__ import annotations

from app.dsl.ast import PolicyModule
from app.dsl.canonicalize import semantic_hash


def module_semantic_hash(module: PolicyModule) -> str:
    """Hash only semantic declarations and rules, excluding mutable build metadata."""
    return semantic_hash({
        "dsl_version": module.dsl_version,
        "declarations": [
            item.model_dump(mode="json", exclude_none=True, exclude={"provenance", "status"})
            for item in module.declarations
        ],
        "rules": [
            item.model_dump(
                mode="json",
                exclude_none=True,
                exclude={"name", "provenance", "review_status", "author", "rule_id"},
            )
            for item in module.rules
        ],
    })
