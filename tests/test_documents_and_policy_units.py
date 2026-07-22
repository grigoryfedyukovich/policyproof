from __future__ import annotations

from app.documents.normalization import normalize_document
from app.dsl.ast import BOOL, Expr, Rule, SourceRef, SymbolDecl
from app.llm.schemas import PolicyUnitEnvelope
from app.policy_builder.intake import (
    DiagnosticSeverity,
    diagnose_policy_unit,
    parse_policy_unit_output,
)


def _proposal(document_id: str, span_id: str, span_length: int) -> PolicyUnitEnvelope:
    provenance = [SourceRef(span_id=span_id, start=0, end=span_length)]
    return PolicyUnitEnvelope(
        proposal_id="proposal_1",
        proposer_id="translator_a",
        document_id=document_id,
        span_ids=[span_id],
        declarations=[
            SymbolDecl(
                symbol_id="is_entry_allowed",
                name="is_entry_allowed",
                sort=BOOL,
                description="Whether entry is allowed",
                provenance=provenance,
            )
        ],
        rules=[
            Rule(
                rule_id="rule_entry",
                name="Entry is allowed",
                assertion=Expr.ref("is_entry_allowed"),
                provenance=provenance,
                author="translator_a",
            )
        ],
    )


def test_normalization_and_span_ids_are_stable() -> None:
    first = normalize_document(
        "# Admission  \r\n\r\nGeneral admission is $50.\r\n",
        source_name="policy.md",
    )
    second = normalize_document(
        "# Admission\n\nGeneral admission is $50.",
        source_name="policy.md",
    )
    assert first.document_id == second.document_id
    assert first.normalized_text == second.normalized_text
    assert [item.span_id for item in first.spans] == [item.span_id for item in second.spans]
    assert [item.kind.value for item in first.spans] == ["HEADING", "PARAGRAPH"]


def test_policy_unit_intake_binds_provenance_and_typechecks() -> None:
    document = normalize_document("Entry is allowed.", source_name="policy.txt")
    span = document.spans[0]
    proposal = _proposal(document.document_id, span.span_id, len(span.text))

    accepted = parse_policy_unit_output(proposal.model_dump_json(), document)
    assert accepted.envelope.proposal_id == "proposal_1"
    assert accepted.provisional_module.rules[0].rule_id == "rule_entry"
    assert not [item for item in accepted.diagnostics if item.severity == DiagnosticSeverity.ERROR]


def test_policy_unit_diagnostics_are_actionable() -> None:
    document = normalize_document("Entry is allowed.", source_name="policy.txt")
    span = document.spans[0]
    proposal = _proposal(document.document_id, span.span_id, len(span.text))
    broken = proposal.model_copy(
        update={
            "rules": [
                proposal.rules[0].model_copy(
                    update={
                        "assertion": Expr.ref("unknown_symbol"),
                        "provenance": (
                            SourceRef(span_id=span.span_id, start=0, end=len(span.text) + 4),
                        ),
                    }
                )
            ],
        }
    )

    _, diagnostics, _ = diagnose_policy_unit(broken.model_dump_json(), document)
    codes = {item.code for item in diagnostics}
    assert "UNKNOWN_SYMBOL" in codes
    assert "PROVENANCE_RANGE" in codes
    assert all(
        item.suggested_action for item in diagnostics if item.severity == DiagnosticSeverity.ERROR
    )
