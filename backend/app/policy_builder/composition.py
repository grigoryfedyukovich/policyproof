from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import (
    AliasDecl,
    Ambiguity,
    Declaration,
    DeclarationStatus,
    EnumDecl,
    Expr,
    ExprOp,
    GroupDecl,
    PolicyModule,
    Rule,
    SymbolDecl,
    UnsupportedFragment,
    freeze_build_metadata,
)
from app.dsl.canonicalize import canonicalize_rule, semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module
from app.llm.schemas import PolicyUnitEnvelope
from app.policy_builder.linting import Severity, lint_module
from app.dsl.deontic import deontic_kind

_TOKEN = re.compile(r"[a-z0-9]+")


class LinkDisposition(StrEnum):
    AUTO_MERGE = "AUTO_MERGE"
    REVIEW = "REVIEW"
    REJECT = "REJECT"


class MergeAction(StrEnum):
    MERGE = "MERGE"
    KEEP_SEPARATE = "KEEP_SEPARATE"


class SymbolLinkCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    left_symbol_id: str
    right_symbol_id: str
    score: float = Field(ge=0, le=1)
    disposition: LinkDisposition
    sort_compatible: bool
    exact_name_or_alias: bool
    description_similarity: float = Field(ge=0, le=1)
    rationale: str
    resolved_action: MergeAction | None = None
    resolved_by: str | None = None


class MergeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_symbol_id: str
    target_symbol_id: str
    action: MergeAction
    actor: str
    reason: str | None = None


class CompositionConflict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    severity: Severity
    related_ids: tuple[str, ...] = ()
    suggested_action: str | None = None


class CompositionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    module: PolicyModule
    symbol_candidates: tuple[SymbolLinkCandidate, ...]
    applied_merges: tuple[tuple[str, str], ...]
    conflicts: tuple[CompositionConflict, ...]
    dropped_duplicate_rule_ids: tuple[str, ...] = ()

    @property
    def review_required(self) -> bool:
        return any(item.severity == Severity.ERROR for item in self.conflicts) or any(
            item.disposition == LinkDisposition.REVIEW and item.resolved_action is None
            for item in self.symbol_candidates
        )


def _tokens(value: str) -> set[str]:
    return set(_TOKEN.findall(value.casefold()))


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    union = left | right
    return 0.0 if not union else len(left & right) / len(union)


def _names(symbol: SymbolDecl) -> set[str]:
    return {symbol.name.casefold().strip(), *(item.casefold().strip() for item in symbol.aliases)}


def propose_symbol_links(
    declarations: Iterable[Declaration],
    *,
    review_threshold: float = 0.58,
) -> tuple[SymbolLinkCandidate, ...]:
    symbols = sorted(
        (item for item in declarations if isinstance(item, SymbolDecl)),
        key=lambda item: item.symbol_id,
    )
    result: list[SymbolLinkCandidate] = []
    for index, left in enumerate(symbols):
        for right in symbols[index + 1 :]:
            if left.symbol_id == right.symbol_id:
                continue
            compatible = left.sort == right.sort
            exact = bool(_names(left) & _names(right))
            description_similarity = _jaccard(_tokens(left.description), _tokens(right.description))
            name_similarity = _jaccard(_tokens(left.name), _tokens(right.name))
            score = min(
                1.0, (0.7 if exact else 0.0) + 0.2 * name_similarity + 0.1 * description_similarity
            )
            left_mod = deontic_kind(left.symbol_id)
            right_mod = deontic_kind(right.symbol_id)
            deontic_conflict = (
                left_mod is not None
                and right_mod is not None
                and left_mod != right_mod
            )
            if deontic_conflict and (exact or score >= review_threshold):
                disposition = LinkDisposition.REJECT
                rationale = (
                    "Deontic modalities differ (may/must/must_not); these are "
                    "distinct propositions and must not be merged."
                )
            elif not compatible and (exact or score >= review_threshold):
                disposition = LinkDisposition.REJECT
                rationale = "Names overlap but declared sorts are incompatible."
            elif compatible and exact:
                disposition = LinkDisposition.AUTO_MERGE
                rationale = "Exact canonical-name or alias match with identical sort."
            elif compatible and score >= review_threshold:
                disposition = LinkDisposition.REVIEW
                rationale = "Lexical and description similarity suggest a possible shared meaning."
            else:
                continue
            result.append(
                SymbolLinkCandidate(
                    left_symbol_id=left.symbol_id,
                    right_symbol_id=right.symbol_id,
                    score=round(score, 6),
                    disposition=disposition,
                    sort_compatible=compatible,
                    exact_name_or_alias=exact,
                    description_similarity=round(description_similarity, 6),
                    rationale=rationale,
                )
            )
    return tuple(
        sorted(result, key=lambda item: (-item.score, item.left_symbol_id, item.right_symbol_id))
    )


class _UnionFind:
    def __init__(self, values: Iterable[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        root = value
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[value] != value:
            next_value = self.parent[value]
            self.parent[value] = root
            value = next_value
        return root

    def merge_into(self, source: str, target: str) -> None:
        source_root = self.find(source)
        target_root = self.find(target)
        if source_root != target_root:
            self.parent[source_root] = target_root


def _rewrite_expr(expr: Expr, symbol_map: dict[str, str]) -> Expr:
    if expr.op == ExprOp.REF:
        symbol_id = expr.symbol_id
        if symbol_id is None:
            raise ValueError("REF expression is missing symbol_id")
        return expr.model_copy(update={"symbol_id": symbol_map.get(symbol_id, symbol_id)})
    updates: dict[str, object] = {}
    if expr.arg is not None:
        updates["arg"] = _rewrite_expr(expr.arg, symbol_map)
    if expr.left is not None:
        updates["left"] = _rewrite_expr(expr.left, symbol_map)
    if expr.right is not None:
        updates["right"] = _rewrite_expr(expr.right, symbol_map)
    if expr.antecedent is not None:
        updates["antecedent"] = _rewrite_expr(expr.antecedent, symbol_map)
    if expr.consequent is not None:
        updates["consequent"] = _rewrite_expr(expr.consequent, symbol_map)
    if expr.args:
        updates["args"] = tuple(_rewrite_expr(item, symbol_map) for item in expr.args)
    return expr.model_copy(update=updates) if updates else expr


def _rewrite_rule(rule: Rule, symbol_map: dict[str, str]) -> Rule:
    return canonicalize_rule(
        rule.model_copy(
            update={
                "guard": _rewrite_expr(rule.guard, symbol_map),
                "exceptions": tuple(_rewrite_expr(item, symbol_map) for item in rule.exceptions),
                "assertion": _rewrite_expr(rule.assertion, symbol_map),
            }
        )
    )


def _symbol_rank(symbol: SymbolDecl) -> tuple[int, str]:
    rank = {
        DeclarationStatus.PUBLISHED: 0,
        DeclarationStatus.REVIEWED: 1,
        DeclarationStatus.DRAFT: 2,
    }[symbol.status]
    return rank, symbol.symbol_id


def _merge_same_id_symbols(left: SymbolDecl, right: SymbolDecl) -> SymbolDecl | None:
    """Merge two declarations that already assert the same stable symbol id.

    Span-local composition legitimately rediscovers the same symbol with
    different provenance (and sometimes punctuation-only display spelling).
    Those are not ID conflicts.  Semantic fields must still agree; human-facing
    names become aliases and provenance is unioned.
    """
    if (
        left.symbol_id != right.symbol_id
        or left.sort != right.sort
        or left.bounds != right.bounds
        or left.action_id != right.action_id
        or left.modality != right.modality
    ):
        return None
    target = min((left, right), key=_symbol_rank)
    aliases = {
        alias
        for symbol in (left, right)
        for alias in (*symbol.aliases, symbol.name)
        if alias.casefold().strip() != target.name.casefold().strip()
    }
    provenance = tuple(dict.fromkeys((*left.provenance, *right.provenance)))
    return target.model_copy(
        update={
            "aliases": tuple(sorted(aliases, key=str.casefold)),
            "provenance": provenance,
        }
    )


def compose_policy_units(
    *,
    module_id: str,
    document_ids: Iterable[str],
    units: Iterable[PolicyUnitEnvelope],
    base_module: PolicyModule | None = None,
    merge_decisions: Iterable[MergeDecision] = (),
) -> CompositionResult:
    envelopes = tuple(units)
    decisions = tuple(merge_decisions)
    base_declarations = () if base_module is None else base_module.declarations
    base_rules = () if base_module is None else base_module.rules
    declarations: list[Declaration] = [*base_declarations]
    rules: list[Rule] = [*base_rules]
    ambiguities: list[Ambiguity] = [] if base_module is None else list(base_module.ambiguities)
    unsupported: list[UnsupportedFragment] = (
        [] if base_module is None else list(base_module.unsupported_fragments)
    )
    for unit in envelopes:
        declarations.extend(unit.declarations)
        rules.extend(unit.rules)
        ambiguities.extend(unit.ambiguities)
        unsupported.extend(unit.unsupported_fragments)

    conflicts: list[CompositionConflict] = []
    by_id: dict[str, Declaration] = {}
    unique_declarations: list[Declaration] = []
    for declaration in declarations:
        if isinstance(declaration, EnumDecl):
            identifier = declaration.enum_id
        elif isinstance(declaration, SymbolDecl):
            identifier = declaration.symbol_id
        elif isinstance(declaration, GroupDecl):
            identifier = declaration.group_id
        else:
            identifier = declaration.alias_id
        previous = by_id.get(identifier)
        if previous is None:
            by_id[identifier] = declaration
            unique_declarations.append(declaration)
        elif previous != declaration:
            merged = (
                _merge_same_id_symbols(previous, declaration)
                if isinstance(previous, SymbolDecl) and isinstance(declaration, SymbolDecl)
                else None
            )
            if merged is not None:
                unique_declarations[unique_declarations.index(previous)] = merged
                by_id[identifier] = merged
                continue
            conflicts.append(
                CompositionConflict(
                    code="DECLARATION_ID_CONFLICT",
                    severity=Severity.ERROR,
                    message=f"Declaration ID {identifier} has incompatible definitions.",
                    related_ids=(identifier,),
                    suggested_action="Rename one declaration or explicitly merge compatible definitions.",
                )
            )

    proposed_candidates = propose_symbol_links(unique_declarations)
    decisions_by_pair = {
        frozenset((item.source_symbol_id, item.target_symbol_id)): item for item in decisions
    }
    candidates = tuple(
        candidate.model_copy(
            update={
                "resolved_action": decision.action,
                "resolved_by": decision.actor,
            }
        )
        if (
            decision := decisions_by_pair.get(
                frozenset((candidate.left_symbol_id, candidate.right_symbol_id))
            )
        )
        is not None
        else candidate
        for candidate in proposed_candidates
    )
    symbols = {item.symbol_id: item for item in unique_declarations if isinstance(item, SymbolDecl)}
    union = _UnionFind(symbols)
    keep_separate = {
        frozenset((item.source_symbol_id, item.target_symbol_id))
        for item in decisions
        if item.action == MergeAction.KEEP_SEPARATE
    }
    for candidate in candidates:
        pair = frozenset((candidate.left_symbol_id, candidate.right_symbol_id))
        if candidate.disposition == LinkDisposition.AUTO_MERGE and pair not in keep_separate:
            left, right = symbols[candidate.left_symbol_id], symbols[candidate.right_symbol_id]
            target_id = min((left, right), key=_symbol_rank).symbol_id
            source_id = right.symbol_id if target_id == left.symbol_id else left.symbol_id
            union.merge_into(source_id, target_id)
        elif candidate.disposition == LinkDisposition.REJECT:
            conflicts.append(
                CompositionConflict(
                    code="SYMBOL_SORT_CONFLICT",
                    severity=Severity.ERROR,
                    message=(
                        f"Symbols {candidate.left_symbol_id} and {candidate.right_symbol_id} "
                        "look related but have incompatible sorts."
                    ),
                    related_ids=(candidate.left_symbol_id, candidate.right_symbol_id),
                    suggested_action="Keep them separate and rename one, or correct the declared sort.",
                )
            )

    for decision in decisions:
        if decision.action != MergeAction.MERGE:
            continue
        source_symbol = symbols.get(decision.source_symbol_id)
        target_symbol = symbols.get(decision.target_symbol_id)
        if source_symbol is None or target_symbol is None:
            conflicts.append(
                CompositionConflict(
                    code="UNKNOWN_MERGE_SYMBOL",
                    severity=Severity.ERROR,
                    message=(
                        f"Merge decision references unknown symbol {decision.source_symbol_id} "
                        f"or {decision.target_symbol_id}."
                    ),
                    related_ids=(decision.source_symbol_id, decision.target_symbol_id),
                )
            )
        elif source_symbol.sort != target_symbol.sort:
            conflicts.append(
                CompositionConflict(
                    code="MERGE_SORT_CONFLICT",
                    severity=Severity.ERROR,
                    message="Explicit merge decision uses incompatible sorts.",
                    related_ids=(source_symbol.symbol_id, target_symbol.symbol_id),
                    suggested_action="Correct the sort or keep the symbols separate.",
                )
            )
        elif (
            (sk := deontic_kind(source_symbol.symbol_id)) is not None
            and (tk := deontic_kind(target_symbol.symbol_id)) is not None
            and sk != tk
        ):
            conflicts.append(
                CompositionConflict(
                    code="MERGE_DEONTIC_CONFLICT",
                    severity=Severity.ERROR,
                    message=(
                        "Explicit merge decision mixes deontic modalities "
                        f"({sk} vs {tk}); may/must/must_not are distinct propositions."
                    ),
                    related_ids=(source_symbol.symbol_id, target_symbol.symbol_id),
                    suggested_action="Keep the symbols separate; do not collapse modalities.",
                )
            )
        else:
            union.merge_into(source_symbol.symbol_id, target_symbol.symbol_id)

    symbol_map = {symbol_id: union.find(symbol_id) for symbol_id in symbols}
    grouped: dict[str, list[SymbolDecl]] = defaultdict(list)
    for symbol_id, symbol in symbols.items():
        grouped[symbol_map[symbol_id]].append(symbol)

    merged_declarations: list[Declaration] = [
        item for item in unique_declarations if isinstance(item, EnumDecl)
    ]
    merged_declarations.extend(
        item.model_copy(
            update={
                "target_symbol_id": symbol_map.get(item.target_symbol_id, item.target_symbol_id)
            }
        )
        for item in unique_declarations
        if isinstance(item, AliasDecl)
    )
    for target_id, members in sorted(grouped.items()):
        target_symbol = symbols[target_id]
        aliases = {
            alias
            for member in members
            for alias in (*member.aliases, member.name)
            if alias.casefold().strip() != target_symbol.name.casefold().strip()
        }
        provenance = tuple(dict.fromkeys(ref for member in members for ref in member.provenance))
        merged_declarations.append(
            target_symbol.model_copy(
                update={
                    "aliases": tuple(sorted(aliases, key=str.casefold)),
                    "provenance": provenance,
                }
            )
        )

    rewritten_rules = [_rewrite_rule(rule, symbol_map) for rule in rules]
    rule_by_id: dict[str, Rule] = {}
    rule_by_semantics: dict[str, Rule] = {}
    final_rules: list[Rule] = []
    dropped: list[str] = []
    for rule in rewritten_rules:
        existing_id = rule_by_id.get(rule.rule_id)
        if existing_id is not None and semantic_hash(existing_id) != semantic_hash(rule):
            conflicts.append(
                CompositionConflict(
                    code="RULE_ID_CONFLICT",
                    severity=Severity.ERROR,
                    message=f"Rule ID {rule.rule_id} has incompatible definitions.",
                    related_ids=(rule.rule_id,),
                    suggested_action="Assign stable unique rule IDs before composing.",
                )
            )
            continue
        digest = semantic_hash(rule)
        duplicate = rule_by_semantics.get(digest)
        if duplicate is not None:
            dropped.append(rule.rule_id)
            combined_provenance = tuple(dict.fromkeys((*duplicate.provenance, *rule.provenance)))
            replacement = duplicate.model_copy(update={"provenance": combined_provenance})
            final_rules[final_rules.index(duplicate)] = replacement
            rule_by_semantics[digest] = replacement
            rule_by_id[replacement.rule_id] = replacement
            continue
        rule_by_id[rule.rule_id] = rule
        rule_by_semantics[digest] = rule
        final_rules.append(rule)

    module = PolicyModule(
        module_id=module_id,
        source_document_ids=tuple(
            dict.fromkeys(
                (
                    *(() if base_module is None else base_module.source_document_ids),
                    *document_ids,
                )
            )
        ),
        declarations=tuple(sorted(merged_declarations, key=_declaration_sort_key)),
        rules=tuple(sorted(final_rules, key=lambda item: item.rule_id)),
        ambiguities=tuple(ambiguities),
        unsupported_fragments=tuple(unsupported),
        build_metadata=freeze_build_metadata(
            {
                "composition_units": len(envelopes),
                "merged_symbols": sum(
                    1 for source, target in symbol_map.items() if source != target
                ),
            }
        ),
    )
    try:
        validate_module(module)
    except DSLValidationError as error:
        conflicts.append(
            CompositionConflict(
                code="COMPOSED_MODULE_INVALID",
                severity=Severity.ERROR,
                message=str(error),
                suggested_action="Repair the referenced declarations or rules and recompose.",
            )
        )
    else:
        for finding in lint_module(module):
            if finding.severity == Severity.ERROR:
                conflicts.append(
                    CompositionConflict(
                        code=f"LINT_{finding.code}",
                        severity=finding.severity,
                        message=finding.message,
                        related_ids=tuple(finding.related_ids),
                        suggested_action="Resolve the blocking lint finding before publication.",
                    )
                )

    return CompositionResult(
        module=module,
        symbol_candidates=candidates,
        applied_merges=tuple(
            sorted((source, target) for source, target in symbol_map.items() if source != target)
        ),
        conflicts=tuple(conflicts),
        dropped_duplicate_rule_ids=tuple(sorted(dropped)),
    )


def _declaration_sort_key(declaration: Declaration) -> tuple[str, str]:
    if isinstance(declaration, EnumDecl):
        return "enum", declaration.enum_id
    if isinstance(declaration, SymbolDecl):
        return "symbol", declaration.symbol_id
    if isinstance(declaration, GroupDecl):
        return "group", declaration.group_id
    return "alias", declaration.alias_id
