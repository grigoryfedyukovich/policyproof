"""Explicit state shared by the sequential benchmark runner phases.

Fields deliberately have no initial value.  Each is assigned at the same
point as its former main-local binding; None is a real value, not an unbound
sentinel.  Phase-private temporaries and exception targets stay local.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunContext:
    """The main-local bindings that are read or written by more than one phase."""

    Claim: Any = field(init=False)
    DiagnosticSeverity: Any = field(init=False)
    EnumDecl: Any = field(init=False)
    Expr: Any = field(init=False)
    Finding: Any = field(init=False)
    GroupDecl: Any = field(init=False)
    GroupInstantiation: Any = field(init=False)
    LLMConfigurationError: Any = field(init=False)
    LLMSettings: Any = field(init=False)
    Rule: Any = field(init=False)
    SmtDumpSession: Any = field(init=False)
    SymbolDecl: Any = field(init=False)
    ValidationError: Any = field(init=False)
    _audit_ok: Any = field(init=False)
    _audit_reason: Any = field(init=False)
    _gate_config_meta: Any = field(init=False)
    actionable_sat_suspect_ids: Any = field(init=False)
    actionable_sat_suspect_reasons: Any = field(init=False)
    advance_bundle: Any = field(init=False)
    answers: Any = field(init=False)
    apply_refine_all_arg: Any = field(init=False)
    apply_refine_car_arg: Any = field(init=False)
    apply_scenario_grounding_arg: Any = field(init=False)
    args: Any = field(init=False)
    assumption_line: Any = field(init=False)
    call_counter: Any = field(init=False)
    claim: Any = field(init=False)
    conclusion_expr: Any = field(init=False)
    conclusion_is_false_placeholder: Any = field(init=False)
    consume_bundle: Any = field(init=False)
    consume_manifest: Any = field(init=False)
    core_semantic_status: Any = field(init=False)
    create_gemini_raw_client: Any = field(init=False)
    create_ollama_provider: Any = field(init=False)
    create_openai_provider: Any = field(init=False)
    diagnose_policy_unit: Any = field(init=False)
    diagnostics: Any = field(init=False)
    doc_meta: Any = field(init=False)
    emit_bundle: Any = field(init=False)
    evidence_text: Any = field(init=False)
    evidences: Any = field(init=False)
    finding_already_conclusive: Any = field(init=False)
    force_abstain: Any = field(init=False)
    formalization_uncertain: Any = field(init=False)
    fragment_rule_ids: Any = field(init=False)
    fragmentation_abstain: Any = field(init=False)
    fragmentation_reasons: Any = field(init=False)
    ground_truth: Any = field(init=False)
    group_instantiations: Any = field(init=False)
    has_ambiguity: Any = field(init=False)
    identity_review_candidates: Any = field(init=False)
    identity_review_current: Any = field(init=False)
    identity_review_decisions: Any = field(init=False)
    irrelevant_sids: Any = field(init=False)
    is_bool_true: Any = field(init=False)
    item: Any = field(init=False)
    model_label: Any = field(init=False)
    module: Any = field(init=False)
    multi_sink_question_issue: Any = field(init=False)
    name_map: Any = field(init=False)
    narrow_permission_abstain: Any = field(init=False)
    norm_doc: Any = field(init=False)
    normalize_document: Any = field(init=False)
    outcome_candidates: Any = field(init=False)
    policy_gate_matches: Any = field(init=False)
    policy_materiality_candidates: Any = field(init=False)
    policy_materiality_decisions: Any = field(init=False)
    policy_materiality_preview: Any = field(init=False)
    policy_materiality_review_current: Any = field(init=False)
    policy_overlap_unresolved_matches: Any = field(init=False)
    policy_unsupported_fragments: Any = field(init=False)
    policy_unsupported_query_matches: Any = field(init=False)
    premise_envelope: Any = field(init=False)
    premise_expr: Any = field(init=False)
    primary_polarity_abstain: Any = field(init=False)
    proof_provenance: Any = field(init=False)
    proof_trust_preview: Any = field(init=False)
    proof_trust_review: Any = field(init=False)
    proof_trust_review_current: Any = field(init=False)
    proof_trust_review_input: Any = field(init=False)
    proposal_id: Any = field(init=False)
    question_envelope: Any = field(init=False)
    question_has_ambiguity: Any = field(init=False)
    question_matched: Any = field(init=False)
    question_structural_reasons: Any = field(init=False)
    question_text: Any = field(init=False)
    question_unsupported: Any = field(init=False)
    question_unsupported_relevant_matches: Any = field(init=False)
    raw_client: Any = field(init=False)
    relevance_ok: Any = field(init=False)
    render_expr: Any = field(init=False)
    render_rule: Any = field(init=False)
    replay_dir: Any = field(init=False)
    result: Any = field(init=False)
    robustness_diagnostics: Any = field(init=False)
    run_dir: Any = field(init=False)
    sat_scenario_near_miss_diagnostics: Any = field(init=False)
    scenario_grounding_candidates: Any = field(init=False)
    scenario_grounding_review_current: Any = field(init=False)
    scenario_has_ambiguity: Any = field(init=False)
    scenario_structural_reasons: Any = field(init=False)
    scenario_text: Any = field(init=False)
    scenario_unsupported: Any = field(init=False)
    scenario_unsupported_relevant_matches: Any = field(init=False)
    sink_load_bearing: Any = field(init=False)
    smt_dump_session: Any = field(init=False)
    span_id: Any = field(init=False)
    strict_translation_reasons: Any = field(init=False)
    target_fidelity_review: Any = field(init=False)
    target_fidelity_review_current: Any = field(init=False)
    target_fidelity_review_input: Any = field(init=False)
    target_resolution: Any = field(init=False)
    target_structure: Any = field(init=False)
    timeout_value: Any = field(init=False)
    translator_id: Any = field(init=False)
    unmatched_question_candidate_ids: Any = field(init=False)
    unwarranted_sink_symbols: Any = field(init=False)
    verify_claim: Any = field(init=False)
    verify_module: Any = field(init=False)
    witness_premise_facts: Any = field(init=False)
    work_dir: Any = field(init=False)

    def __getattr__(self, name: str) -> Any:
        if name in self.__dataclass_fields__:
            raise UnboundLocalError(
                f"cannot access local variable '{name}' where it is not associated with a value"
            ) from None
        raise AttributeError(name)

    def read_free(self, name: str) -> Any:
        """Preserve a generator/lambda/nested function's unbound-cell error."""
        try:
            return vars(self)[name]
        except KeyError:
            raise NameError(
                f"cannot access free variable '{name}' where it is not associated with a value in enclosing scope",
                name=name,
            ) from None
