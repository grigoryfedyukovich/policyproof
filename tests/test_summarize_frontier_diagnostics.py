from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_summary():
    spec = importlib.util.spec_from_file_location(
        "summarize_bench_logs", _REPO_ROOT / "bench" / "summarize_bench_logs.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_frontier_diagnostics_are_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
PHASE 1 — Formalize
PHASE 2a — Scenario
PHASE 2b — Question
PHASE 3 — Verify
Finding         : SATISFIABLE_BUT_NOT_ENTAILED
Diagnostic SAT blockers: target_rules=3; satisfied=2; contradicted=1; open_input=4; scenario_near_miss=1; policy_derived=2; complex=1
Diagnostic premise core: load_bearing=2; weak_grounding=1; terms_checked=4
Diagnostic action neighbors: 3
Action identity candidates: 2
    ACTION_IDENTITY_CANDIDATE trigger=detached_restriction query=q neighbor=n shared=2 coverage=0.667 predicate_match=1 source_gap=20
    ACTION_IDENTITY_CANDIDATE trigger=alternate_sink query=q neighbor=n2 shared=2 coverage=0.667 predicate_match=0 source_gap=30
Action identity review: same_action=1; distinct_action=1; uncertain=0
Action identity dry-run: same_pairs=1; components=1; ref_rewrites=1; rule_expr_rewrites=2; transition=SATISFIABLE_BUT_NOT_ENTAILED->VALID
Scenario grounding candidates: 2
Scenario grounding review: entailed=1; contradicted=0; not_stated=1; uncertain=0; downgraded=0
Scenario grounding dry-run: added_literals=1; conflicts=0; transition=SATISFIABLE_BUT_NOT_ENTAILED->VALID
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.diagnostic_sat_target_rules == 3
    assert row.diagnostic_sat_open_input == 4
    assert row.diagnostic_sat_scenario_near_miss == 1
    assert row.diagnostic_sat_policy_derived == 2
    assert row.diagnostic_premise_load_bearing == 2
    assert row.diagnostic_premise_weak_grounding == 1
    assert row.diagnostic_action_neighbors == 3
    assert row.action_identity_candidates == 2
    assert row.action_identity_triggers == "alternate_sink=1;detached_restriction=1"
    assert row.action_identity_review_same == 1
    assert row.action_identity_review_distinct == 1
    assert row.action_identity_review_uncertain == 0
    assert row.action_identity_preview_components == 1
    assert row.action_identity_preview_ref_rewrites == 1
    assert row.action_identity_preview_rule_rewrites == 2
    assert row.action_identity_preview_transition == "SATISFIABLE_BUT_NOT_ENTAILED->VALID"
    assert row.scenario_grounding_candidates == 2
    assert row.scenario_grounding_review_entailed == 1
    assert row.scenario_grounding_review_not_stated == 1
    assert row.scenario_grounding_preview_added_literals == 1
    assert row.scenario_grounding_preview_transition == "SATISFIABLE_BUT_NOT_ENTAILED->VALID"


def test_parse_action_identity_v2_review_and_dry_run(tmp_path):
    mod = _load_summary()
    text = """
Action identity candidates: 3
  ACTION_IDENTITY_CANDIDATE trigger=alternate_sink query=q neighbor=a shared=2 coverage=1.000 predicate_match=1 source_gap=0
Action identity review: equivalent_proposition=1; same_action_family=1; same_action_constrained=1; distinct_action=0; uncertain=0
Action identity dry-run: equivalent_pairs=1; family_pairs=1; constrained_pairs=1; components=1; ref_rewrites=1; rule_expr_rewrites=2; transition=SATISFIABLE_BUT_NOT_ENTAILED->VALID
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.action_identity_review_equivalent == 1
    assert row.action_identity_review_family == 1
    assert row.action_identity_review_constrained == 1
    assert row.action_identity_review_same == 3
    assert row.action_identity_preview_equivalent_pairs == 1
    assert row.action_identity_preview_family_pairs == 1
    assert row.action_identity_preview_constrained_pairs == 1
    assert row.action_identity_preview_transition == "SATISFIABLE_BUT_NOT_ENTAILED->VALID"


def test_scenario_grounding_commit_is_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
Scenario grounding committed: accepted=2; added_literals=1.
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.scenario_grounding_commit_accepted == 2
    assert row.scenario_grounding_commit_added_literals == 1
    assert row.scenario_grounding_commit_changed is True


def test_policy_materiality_review_is_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
Policy materiality candidates: 3
Policy materiality review: affects_query=1; unrelated=1; representable_missing_rule=1; uncertain=0; downgraded=0
Policy materiality dry-run: ignored=1; remaining=2; missing_rule=1; gate_released=false; preview_verdict=abstain
Refine-policy-materiality zip: work/dev-x_refine_policy_materiality.zip
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.policy_materiality_candidates == 3
    assert row.policy_materiality_review_affects == 1
    assert row.policy_materiality_review_unrelated == 1
    assert row.policy_materiality_review_missing_rule == 1
    assert row.policy_materiality_preview_ignored == 1
    assert row.policy_materiality_preview_remaining == 2
    assert row.policy_materiality_preview_gate_released is False
    assert row.policy_materiality_preview_verdict == "abstain"
    assert row.refine_policy_materiality_emitted is True


def test_proof_trust_review_is_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
Proof trust candidates: target=1; core_rules=2; risk_reasons=1
Proof trust review: target=faithful; core_faithful=2; core_unfaithful=0; core_uncertain=0; downgraded=0; trusted=true
Materiality + proof-trust dry-run: trusted=true; release_allowed=true; preview_verdict=yes
Refine-proof-trust zip: work/dev-x_refine_proof_trust.zip
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.proof_trust_target_candidates == 1
    assert row.proof_trust_core_rule_candidates == 2
    assert row.proof_trust_risk_reasons == 1
    assert row.proof_trust_target_verdict == "faithful"
    assert row.proof_trust_core_faithful == 2
    assert row.proof_trust_trusted is True
    assert row.proof_trust_release_allowed is True
    assert row.proof_trust_preview_verdict == "yes"
    assert row.refine_proof_trust_emitted is True


def test_step23_provenance_and_target_fidelity_are_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
Proof provenance: core_rules=2; mapped=2; trusted_rules=2; failures=0; trusted=true
Target fidelity review: verdict=faithful; scope_cues=1; downgraded=0
Materiality + Step-23 trust dry-run: provenance_trusted=true; target=faithful; release_allowed=true; preview_verdict=yes
Refine-target-fidelity zip: work/dev-x_refine_target_fidelity.zip
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.proof_provenance_core_rules == 2
    assert row.proof_provenance_mapped == 2
    assert row.proof_provenance_trusted_rules == 2
    assert row.proof_provenance_failures == 0
    assert row.proof_provenance_trusted is True
    assert row.target_fidelity_verdict == "faithful"
    assert row.target_fidelity_scope_cues == 1
    assert row.step23_release_allowed is True
    assert row.step23_preview_verdict == "yes"
    assert row.refine_target_fidelity_emitted is True


def test_step24_consolidated_trust_is_parsed() -> None:
    mod = _load_summary()
    text = """
Proof provenance            : core_rules=1; mapped=1; trusted_rules=1; failures=0; trusted=true
Materiality + consolidated trust dry-run: lineage=true; target_structure=true; core_semantic=true; release_allowed=true; preview_verdict=yes
"""
    row = mod.parse_log("dev-x-staged.txt", text, len(text.encode()))
    assert row.consolidated_lineage_trusted is True
    assert row.consolidated_target_structure_trusted is True
    assert row.consolidated_core_semantic_trusted is True
    assert row.consolidated_release_allowed is True
    assert row.consolidated_preview_verdict == "yes"
