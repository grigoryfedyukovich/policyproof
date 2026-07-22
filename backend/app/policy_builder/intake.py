from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.documents.models import NormalizedDocument
from app.dsl.ast import (
    Declaration,
    PolicyModule,
    Rule,
    SourceRef,
    freeze_build_metadata,
)
from app.dsl.canonicalize import canonicalize_rule, semantic_hash
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module
from app.llm.schemas import PolicyUnitEnvelope


class DiagnosticSeverity(StrEnum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class RepairDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    severity: DiagnosticSeverity
    path: str
    message: str
    suggested_action: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class PolicyUnitIntakeError(ValueError):
    def __init__(self, diagnostics: list[RepairDiagnostic]):
        self.diagnostics = diagnostics
        summary = "; ".join(f"{item.code}: {item.message}" for item in diagnostics)
        super().__init__(summary)


@dataclass(frozen=True)
class AcceptedPolicyUnit:
    envelope: PolicyUnitEnvelope
    declarations: tuple[Declaration, ...]
    rules: tuple[Rule, ...]
    diagnostics: tuple[RepairDiagnostic, ...]
    provisional_module: PolicyModule


def _diag(
    code: str,
    message: str,
    *,
    path: str = "$",
    severity: DiagnosticSeverity = DiagnosticSeverity.ERROR,
    suggested_action: str | None = None,
    details: dict[str, Any] | None = None,
) -> RepairDiagnostic:
    return RepairDiagnostic(
        code=code,
        severity=severity,
        path=path,
        message=message,
        suggested_action=suggested_action,
        details=details or {},
    )


def _validation_diagnostics(error: ValidationError) -> list[RepairDiagnostic]:
    diagnostics: list[RepairDiagnostic] = []
    for issue in error.errors(include_url=False):
        location = "$" + "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in issue.get("loc", ())
        )
        diagnostics.append(
            _diag(
                "SCHEMA_VALIDATION",
                issue.get("msg", "invalid structured output"),
                path=location,
                suggested_action="Return an object that conforms exactly to the PolicyUnitEnvelope schema.",
                details={"type": issue.get("type", "unknown")},
            )
        )
    return diagnostics


def _all_provenance(envelope: PolicyUnitEnvelope) -> Iterable[tuple[str, SourceRef]]:
    for index, declaration in enumerate(envelope.declarations):
        for provenance in declaration.provenance:
            yield f"$.declarations[{index}].provenance", provenance
    for index, rule in enumerate(envelope.rules):
        for provenance in rule.provenance:
            yield f"$.rules[{index}].provenance", provenance
    for index, ambiguity in enumerate(envelope.ambiguities):
        for provenance in ambiguity.provenance:
            yield f"$.ambiguities[{index}].provenance", provenance
    for index, fragment in enumerate(envelope.unsupported_fragments):
        for provenance in fragment.provenance:
            yield f"$.unsupported_fragments[{index}].provenance", provenance


def diagnose_policy_unit(
    raw_output: str,
    document: NormalizedDocument,
    *,
    base_module: PolicyModule | None = None,
) -> tuple[PolicyUnitEnvelope | None, list[RepairDiagnostic]]:
    try:
        envelope = PolicyUnitEnvelope.model_validate_json(raw_output)
    except ValidationError as error:
        return None, _validation_diagnostics(error)

    diagnostics: list[RepairDiagnostic] = []
    span_map = document.span_map()

    if envelope.document_id != document.document_id:
        diagnostics.append(
            _diag(
                "DOCUMENT_ID_MISMATCH",
                f"expected document_id {document.document_id}, got {envelope.document_id}",
                path="$.document_id",
                suggested_action="Copy the document_id from the formalization request without modification.",
            )
        )

    for index, span_id in enumerate(envelope.span_ids):
        if span_id not in span_map:
            diagnostics.append(
                _diag(
                    "UNKNOWN_SPAN",
                    f"span {span_id} does not exist in document {document.document_id}",
                    path=f"$.span_ids[{index}]",
                    suggested_action="Use only source span IDs supplied in the request.",
                )
            )

    allowed_span_ids = set(envelope.span_ids)
    for path, source_ref in _all_provenance(envelope):
        span = span_map.get(source_ref.span_id)
        if span is None:
            diagnostics.append(
                _diag(
                    "UNKNOWN_PROVENANCE_SPAN",
                    f"provenance references unknown span {source_ref.span_id}",
                    path=path,
                    suggested_action="Use one of the source span IDs supplied in the request.",
                )
            )
            continue
        if source_ref.span_id not in allowed_span_ids:
            diagnostics.append(
                _diag(
                    "PROVENANCE_OUTSIDE_UNIT",
                    f"provenance span {source_ref.span_id} is not listed in span_ids",
                    path=path,
                    suggested_action="Add the span to span_ids or remove the out-of-unit provenance reference.",
                )
            )
        if source_ref.end > len(span.text):
            diagnostics.append(
                _diag(
                    "PROVENANCE_RANGE",
                    f"source range [{source_ref.start}, {source_ref.end}) exceeds span length {len(span.text)}",
                    path=path,
                    suggested_action="Use character offsets relative to the referenced span text.",
                    details={"span_length": len(span.text)},
                )
            )

    for index, declaration in enumerate(envelope.declarations):
        if not declaration.provenance:
            diagnostics.append(
                _diag(
                    "MISSING_PROVENANCE",
                    "declaration has no source provenance",
                    path=f"$.declarations[{index}].provenance",
                    suggested_action="Attach at least one SourceRef to the statement that introduced this declaration.",
                )
            )
    for index, rule in enumerate(envelope.rules):
        if not rule.provenance:
            diagnostics.append(
                _diag(
                    "MISSING_PROVENANCE",
                    "rule has no source provenance",
                    path=f"$.rules[{index}].provenance",
                    suggested_action="Attach at least one SourceRef to the source statement represented by this rule.",
                )
            )

    if base_module is None:
        if envelope.base_module_id is not None:
            diagnostics.append(
                _diag(
                    "UNEXPECTED_BASE_MODULE",
                    "proposal declares a base module but no base module was supplied for validation",
                    path="$.base_module_id",
                    suggested_action="Validate against the referenced base module or omit both base binding fields.",
                )
            )
        base_declarations: tuple[Declaration, ...] = ()
        base_rules: tuple[Rule, ...] = ()
        module_id = f"draft_{document.document_id}"
        source_document_ids: tuple[str, ...] = (document.document_id,)
    else:
        expected_hash = module_semantic_hash(base_module)
        if envelope.base_module_id != base_module.module_id:
            diagnostics.append(
                _diag(
                    "BASE_MODULE_ID_MISMATCH",
                    f"expected base module {base_module.module_id}, got {envelope.base_module_id}",
                    path="$.base_module_id",
                    suggested_action="Bind the proposal to the exact base module supplied in the request.",
                )
            )
        if envelope.base_policy_semantic_hash != expected_hash:
            diagnostics.append(
                _diag(
                    "BASE_MODULE_HASH_MISMATCH",
                    "base policy semantic hash does not match the supplied policy module",
                    path="$.base_policy_semantic_hash",
                    suggested_action="Regenerate the proposal against the current policy-model version.",
                    details={"expected": expected_hash},
                )
            )
        base_declarations = base_module.declarations
        base_rules = base_module.rules
        module_id = base_module.module_id
        source_document_ids = tuple(
            dict.fromkeys((*base_module.source_document_ids, document.document_id))
        )

    canonical_rules = tuple(canonicalize_rule(rule) for rule in envelope.rules)
    provisional = PolicyModule(
        module_id=module_id,
        source_document_ids=source_document_ids,
        declarations=tuple((*base_declarations, *envelope.declarations)),
        rules=tuple((*base_rules, *canonical_rules)),
        ambiguities=tuple(
            (*(() if base_module is None else base_module.ambiguities), *envelope.ambiguities)
        ),
        unsupported_fragments=tuple(
            (
                *(() if base_module is None else base_module.unsupported_fragments),
                *envelope.unsupported_fragments,
            )
        ),
        build_metadata=freeze_build_metadata(
            {"proposal_id": envelope.proposal_id, "proposer_id": envelope.proposer_id}
        ),
    )

    try:
        validate_module(provisional)
    except DSLValidationError as error:
        message = str(error)
        code = "TYPECHECK"
        hint = "Correct the declaration or expression so it uses only declared symbols and compatible sorts."
        if message.startswith("duplicate declaration id"):
            code = "DUPLICATE_DECLARATION_ID"
            hint = "Reuse the existing declaration in rules instead of redeclaring it, or choose a unique ID."
        elif message.startswith("duplicate declaration name"):
            code = "DUPLICATE_DECLARATION_NAME"
            hint = "Use the existing symbol or assign a distinct canonical name."
        elif message.startswith("duplicate rule id"):
            code = "DUPLICATE_RULE_ID"
            hint = "Assign every rule a stable unique rule_id."
        elif "unknown symbol" in message:
            code = "UNKNOWN_SYMBOL"
            hint = "Declare the symbol in this unit or reference an exact symbol_id from the base module."
        elif "ambiguous alias" in message:
            code = "AMBIGUOUS_ALIAS"
            hint = "Remove or disambiguate aliases so each normalized alias resolves to one symbol."
        diagnostics.append(_diag(code, message, suggested_action=hint))

    existing_semantics: dict[str, str] = {}
    for rule in base_rules:
        existing_semantics[semantic_hash(canonicalize_rule(rule))] = rule.rule_id
    for index, rule in enumerate(canonical_rules):
        digest = semantic_hash(rule)
        duplicate = existing_semantics.get(digest)
        if duplicate is not None:
            diagnostics.append(
                _diag(
                    "SEMANTIC_DUPLICATE_RULE",
                    f"rule {rule.rule_id} duplicates existing rule {duplicate}",
                    path=f"$.rules[{index}]",
                    severity=DiagnosticSeverity.WARNING,
                    suggested_action="Drop the duplicate rule or attach the additional provenance to the existing rule.",
                    details={"existing_rule_id": duplicate},
                )
            )
        else:
            existing_semantics[digest] = rule.rule_id

    return envelope, diagnostics


def parse_policy_unit_output(
    raw_output: str,
    document: NormalizedDocument,
    *,
    base_module: PolicyModule | None = None,
) -> AcceptedPolicyUnit:
    envelope, diagnostics = diagnose_policy_unit(raw_output, document, base_module=base_module)
    errors = [item for item in diagnostics if item.severity == DiagnosticSeverity.ERROR]
    if envelope is None or errors:
        raise PolicyUnitIntakeError(diagnostics)

    canonical_rules = tuple(canonicalize_rule(rule) for rule in envelope.rules)
    if base_module is None:
        provisional = PolicyModule(
            module_id=f"draft_{document.document_id}",
            source_document_ids=(document.document_id,),
            declarations=tuple(envelope.declarations),
            rules=canonical_rules,
            ambiguities=tuple(envelope.ambiguities),
            unsupported_fragments=tuple(envelope.unsupported_fragments),
            build_metadata=freeze_build_metadata(
                {
                    "proposal_id": envelope.proposal_id,
                    "proposer_id": envelope.proposer_id,
                }
            ),
        )
    else:
        provisional = PolicyModule(
            module_id=base_module.module_id,
            source_document_ids=tuple(
                dict.fromkeys((*base_module.source_document_ids, document.document_id))
            ),
            declarations=tuple((*base_module.declarations, *envelope.declarations)),
            rules=tuple((*base_module.rules, *canonical_rules)),
            ambiguities=tuple((*base_module.ambiguities, *envelope.ambiguities)),
            unsupported_fragments=tuple(
                (*base_module.unsupported_fragments, *envelope.unsupported_fragments)
            ),
            build_metadata=freeze_build_metadata(
                {
                    **dict(base_module.build_metadata),
                    "proposal_id": envelope.proposal_id,
                    "proposer_id": envelope.proposer_id,
                }
            ),
        )

    return AcceptedPolicyUnit(
        envelope=envelope,
        declarations=tuple(envelope.declarations),
        rules=canonical_rules,
        diagnostics=tuple(diagnostics),
        provisional_module=provisional,
    )
