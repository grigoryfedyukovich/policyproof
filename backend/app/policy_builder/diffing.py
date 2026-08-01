from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.dsl.ast import AliasDecl, Claim, EnumDecl, GroupDecl, PolicyModule, SymbolDecl
from app.dsl.canonicalize import canonicalize_rule, semantic_hash
from app.dsl.hashes import module_semantic_hash
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


class ClaimFindingChange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    claim_id: str
    before: Finding
    after: Finding


class PolicySemanticDiff(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    before_model_id: str
    after_model_id: str
    before_semantic_hash: str
    after_semantic_hash: str
    semantic_hash_changed: bool
    added_declaration_ids: tuple[str, ...] = ()
    removed_declaration_ids: tuple[str, ...] = ()
    changed_declaration_ids: tuple[str, ...] = ()
    added_rule_ids: tuple[str, ...] = ()
    removed_rule_ids: tuple[str, ...] = ()
    changed_rule_ids: tuple[str, ...] = ()
    claim_finding_changes: tuple[ClaimFindingChange, ...] = ()


def _declaration_id(item: EnumDecl | SymbolDecl | AliasDecl | GroupDecl) -> str:
    if isinstance(item, EnumDecl):
        return item.enum_id
    if isinstance(item, SymbolDecl):
        return item.symbol_id
    if isinstance(item, GroupDecl):
        return item.group_id
    return item.alias_id


def _declaration_semantics(item: EnumDecl | SymbolDecl | AliasDecl | GroupDecl) -> str:
    payload = item.model_dump(mode="json", exclude={"provenance", "status"})
    if isinstance(item, EnumDecl):
        payload["members"] = sorted(payload["members"])
    elif isinstance(item, SymbolDecl):
        payload["aliases"] = sorted(payload.get("aliases", []), key=str.casefold)
    elif isinstance(item, GroupDecl):
        payload["attributes"] = sorted(payload["attributes"])
    return semantic_hash(payload)


def _rule_semantics(module: PolicyModule) -> dict[str, str]:
    return {
        rule.rule_id: semantic_hash(
            canonicalize_rule(rule).model_dump(
                mode="json",
                exclude={"name", "provenance", "review_status", "author"},
            )
        )
        for rule in module.rules
    }


def compare_policy_models(
    before: PolicyModule,
    after: PolicyModule,
    *,
    regression_claims: tuple[Claim, ...] = (),
    timeout_ms: int = 2_000,
) -> PolicySemanticDiff:
    before_declarations = {
        _declaration_id(item): _declaration_semantics(item) for item in before.declarations
    }
    after_declarations = {
        _declaration_id(item): _declaration_semantics(item) for item in after.declarations
    }
    before_rules = _rule_semantics(before)
    after_rules = _rule_semantics(after)

    shared_declarations = set(before_declarations) & set(after_declarations)
    shared_rules = set(before_rules) & set(after_rules)
    claim_changes: list[ClaimFindingChange] = []
    for claim in regression_claims:
        old = verify_claim(before, claim, timeout_ms=timeout_ms).finding
        new = verify_claim(after, claim, timeout_ms=timeout_ms).finding
        if old != new:
            claim_changes.append(ClaimFindingChange(claim_id=claim.claim_id, before=old, after=new))

    before_hash = module_semantic_hash(before)
    after_hash = module_semantic_hash(after)
    return PolicySemanticDiff(
        before_model_id=before.module_id,
        after_model_id=after.module_id,
        before_semantic_hash=before_hash,
        after_semantic_hash=after_hash,
        semantic_hash_changed=before_hash != after_hash,
        added_declaration_ids=tuple(sorted(set(after_declarations) - set(before_declarations))),
        removed_declaration_ids=tuple(sorted(set(before_declarations) - set(after_declarations))),
        changed_declaration_ids=tuple(
            sorted(
                identifier
                for identifier in shared_declarations
                if before_declarations[identifier] != after_declarations[identifier]
            )
        ),
        added_rule_ids=tuple(sorted(set(after_rules) - set(before_rules))),
        removed_rule_ids=tuple(sorted(set(before_rules) - set(after_rules))),
        changed_rule_ids=tuple(
            sorted(
                identifier
                for identifier in shared_rules
                if before_rules[identifier] != after_rules[identifier]
            )
        ),
        claim_finding_changes=tuple(claim_changes),
    )
