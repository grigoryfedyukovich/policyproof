"""Step 3D synthetic, source-specific regressions; no benchmark item IDs."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from app.dsl.ast import Expr, PolicyModule
from app.policy_builder.b0plus import (
    actor_mismatch_reason, unresolved_action_scope_reason,
)
from app.policy_builder.relation_rules import compose_envelope_from_atoms

ROOT = Path(__file__).resolve().parents[1]


def bench():
    spec = importlib.util.spec_from_file_location("policyproof_step3d_runner", ROOT / "bench/arc_bench.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def atom(label: str, modal: str, quote: str, actor: str = "applicant", actor_label: str | None = None):
    return {"relation": "enables", "kind": "mixed",
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": label, "modality": modal,
                       "actor": actor, "actor_label": actor_label},
            "source_quote": quote}


def module_from(atoms):
    source = "\n".join(a["source_quote"] for a in atoms)
    env = compose_envelope_from_atoms(
        atoms, proposal_id="p", document_id="d", span_id="source", source_text=source)
    return PolicyModule(module_id="m", declarations=env["declarations"], rules=env["rules"])


def test_legacy_question_text_ambiguity_becomes_explicit_unmatched_diagnostic():
    arc = bench()
    data = {"matched": True, "conclusion": {"op": "ref", "symbol_id": "may_claim"},
            "ambiguities": ["The agent may be reversed."], "unsupported_fragments": []}
    result = arc._coerce_phase2_envelope(data, kind="question")
    assert result["matched"] is False
    assert result["conclusion"] == {"op": "bool", "bool_value": False}
    assert result["ambiguities"] == [{
        "text": "The agent may be reversed.", "reason": "legacy unstructured ambiguity", "blocking": True}]
    assert "normalized" in result["unsupported_fragments"][0]["reason"]
    assert data["matched"] is True  # do not mutate frozen response dict
    assert arc._has_explicit_blocking_ambiguity(type("Envelope", (), {"ambiguities": result["ambiguities"]})())


def test_valid_question_ambiguity_objects_pass_through_unchanged():
    arc = bench()
    data = {"matched": True, "conclusion": {"op": "ref", "symbol_id": "may_claim"},
            "ambiguities": [{"text": "review", "blocking": False}]}
    assert arc._coerce_phase2_envelope(data, kind="question")["matched"] is True


def test_malformed_ambiguity_other_than_string_is_not_silently_repaired():
    arc = bench()
    data = {"matched": True, "ambiguities": [42]}
    assert arc._coerce_phase2_envelope(data, kind="question")["ambiguities"] == [42]


def test_generic_complaint_permission_with_distinct_subject_ban_is_not_release_ready():
    mod = module_from([
        atom("complain about adviser", "may",
             "You can complain if you think the adviser did a bad job."),
        atom("complain about pending proceedings", "must_not",
             "You cannot make a complaint about something already in ongoing legal action."),
    ])
    reason = unresolved_action_scope_reason(Expr.ref("may_complain_about_adviser"), mod)
    assert reason and "unresolved_action_scope" in reason
    assert "ongoing legal action" not in reason  # generic mechanism, not item-specific
    assert unresolved_action_scope_reason(Expr.ref("may_unrelated"), mod) is None


def test_complaint_without_source_ban_has_no_extra_scope_veto():
    mod = module_from([atom("complain about adviser", "may",
                            "You can complain if you think the adviser did a bad job.")])
    assert unresolved_action_scope_reason(Expr.ref("may_complain_about_adviser"), mod) is None


def test_date_for_separate_event_does_not_imply_complaint_time_bar():
    # Neither this helper nor any source-side scope check synthesizes a date.
    mod = module_from([
        atom("complain about adviser", "may", "You may complain about poor adviser service."),
        atom("complain about pending proceedings", "must_not",
             "You cannot make a complaint about an ongoing court case."),
    ])
    base = unresolved_action_scope_reason(Expr.ref("may_complain_about_adviser"), mod)
    assert base
    assert base == unresolved_action_scope_reason(Expr.ref("may_complain_about_adviser"), mod)
    # A date of an unrelated decision is not a source-grounded complaint restriction trigger.
    assert "18 months" not in base


def test_qualified_prohibition_is_not_converted_to_unconditional_ban():
    source = "You usually cannot make a complaint after one year; exceptions can be granted."
    env = compose_envelope_from_atoms([atom("complain after one year", "must_not", source)],
                                      proposal_id="p", document_id="d", span_id="s", source_text=source)
    assert not env["rules"]
    assert any("qualified" in f["reason"] for f in env["unsupported_fragments"])


def test_generic_agency_matches_only_when_exact_rule_quote_is_generic():
    broad = module_from([atom("refuse payment", "must_not",
                              "Your agency cannot refuse payment because a customer is unhappy.",
                              actor="other", actor_label="recruitment agency")])
    sid = next(d.symbol_id for d in broad.declarations if getattr(d, "modality", None) == "must_not")
    assert actor_mismatch_reason(
        question_text="Can the agency refuse payment because a customer is unhappy?",
        conclusion_expr=Expr.ref(sid), module=broad) is None
    assert actor_mismatch_reason(
        question_text="Can the modelling agency refuse payment?",
        conclusion_expr=Expr.ref(sid), module=broad) is not None
    narrow = module_from([atom("refuse payment", "must_not",
                               "Recruitment agencies cannot refuse payment for work completed.",
                               actor="other", actor_label="recruitment agency")])
    sid = next(d.symbol_id for d in narrow.declarations if getattr(d, "modality", None) == "must_not")
    assert actor_mismatch_reason(
        question_text="Can the agency refuse payment?", conclusion_expr=Expr.ref(sid),
        module=narrow) is not None


def test_rule_local_audit_does_not_release_from_quote_locality():
    arc = bench()
    mod = module_from([atom("pay by credit card", "must_not",
                            "You cannot pay by personal credit card.")])
    evidence = "You cannot pay by personal credit card.\nDifferent payment steps may apply."
    report = arc._rule_local_overlap_audit(
        ["Different payment steps may apply."], mod, Expr.ref("must_not_pay_by_credit_card"), evidence)
    assert report["candidate_rules"][0]["quote_verified"] is True
    assert report["release_certified"] is False
    assert report["unresolved_fragments"]


def test_uncompiled_exclusion_fragments_still_block_generic_grant():
    # Mixed prohibitions + qualified 'usually cannot' may fail composer
    # source-modal checks; their original source text must still veto a broad grant.
    mod = module_from([atom("complain about adviser", "may",
                            "You can complain if your adviser gives bad service.")])
    unresolved = [{"text": "You cannot make a complaint about a pending court matter. "
                            "You usually cannot complain after a year.",
                   "reason": "multi-clause uncertainty; unsupported"}]
    reason = unresolved_action_scope_reason(
        Expr.ref("may_complain_about_adviser"), mod, unresolved)
    assert reason and "uncompiled exclusions" in reason


def test_modal_sibling_of_explicit_ban_inherits_source_generic_agency():
    from app.dsl.deontic import deontic_split
    mod = module_from([atom("refuse payment", "must_not",
                            "Your agency cannot refuse payment because a customer is unhappy.",
                            actor="other", actor_label="recruitment agency")])
    ban = next(d.symbol_id for d in mod.declarations if getattr(d, "modality", None) == "must_not")
    stem = deontic_split(ban)[1]
    permission = Expr.ref("may_" + stem)
    assert actor_mismatch_reason(
        question_text="Can the agency refuse payment?", conclusion_expr=permission, module=mod,
    ) is None
