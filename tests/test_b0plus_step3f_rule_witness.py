"""Synthetic regression tests for source-anchored modal witness auditing."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from app.dsl.ast import Expr, PolicyModule
from app.policy_builder.relation_rules import compose_envelope_from_atoms

ROOT = Path(__file__).resolve().parents[1]


def _load_arc():
    spec = importlib.util.spec_from_file_location("step3f_arc", ROOT / "bench/arc_bench.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _module(source: str, action: str, modality: str, *, condition: dict | None = None):
    atom = {
        "kind": "mixed", "relation": "enables",
        "condition": condition or {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": action, "modality": modality},
        "source_quote": source,
    }
    env = compose_envelope_from_atoms([atom], proposal_id="p", document_id="d",
                                      span_id="s", source_text=source)
    return PolicyModule(module_id="m", declarations=env["declarations"], rules=env["rules"])


def test_negative_permission_witness_is_visible_even_when_rule_outcome_is_must_not():
    arc = _load_arc()
    source = "You cannot use a personal credit card.\nProcessing usually takes three days."
    mod = _module("You cannot use a personal credit card.",
                  "use a personal credit card", "must_not")
    result = arc._rule_local_overlap_audit(
        ["Processing usually takes three days."], mod,
        Expr.ref("may_use_a_personal_credit_card"), source)
    assert len(result["candidate_rules"]) == 1
    rule = result["candidate_rules"][0]
    assert rule["relationship"] == "potential_negative_modal_witness"
    assert rule["source_outcome_ids"] == ["must_not_use_a_personal_credit_card"]
    assert rule["quote_verified"] is True
    assert source[rule["source_offsets"]["start"]:rule["source_offsets"]["end"]] == rule["source_quote"]
    assert result["release_certified"] is False


def test_different_action_does_not_supply_negative_permission_witness():
    arc = _load_arc()
    mod = _module("You cannot pay in cash.", "pay in cash", "must_not")
    result = arc._rule_local_overlap_audit(
        ["Related words"], mod, Expr.ref("may_pay_by_card"), "You cannot pay in cash.")
    assert result["candidate_rules"] == []
    assert result["unresolved_fragments"] == ["Related words"]
    assert not result["release_certified"]


def test_conditional_rule_preserves_condition_and_does_not_claim_released():
    arc = _load_arc()
    source = "When a company is dormant and starts trading, it must file two returns."
    mod = _module(source, "file two returns", "must", condition={
        "expression": {"op": "and", "args": [
            {"op": "fact", "label": "company was dormant"},
            {"op": "fact", "label": "company started trading"},
        ]}})
    out = arc._rule_local_overlap_audit(["extra filing rules"], mod,
            Expr.ref("must_file_two_returns"), source)
    rule = out["candidate_rules"][0]
    assert rule["relationship"] == "direct"
    assert rule["assertion_antecedent"]["op"] == "and"
    assert len(rule["assertion_antecedent"]["args"]) == 2
    assert not out["release_certified"]


def test_quote_absent_from_policy_does_not_create_verified_witness():
    arc = _load_arc()
    mod = _module("You cannot pay in cash.", "pay in cash", "must_not")
    out = arc._rule_local_overlap_audit([], mod, Expr.ref("may_pay_in_cash"),
                                        "Source did not contain the supporting quote")
    rule = out["candidate_rules"][0]
    assert rule["quote_verified"] is False
    assert rule["source_offsets"] is None
    assert not out["release_certified"]


def test_source_extraction_requires_single_frozen_prompt_marker(tmp_path):
    from bench.b0plus_step3f_rule_witness import source_from_car_prompt
    good = tmp_path / "input.txt"
    good.write_text("instructions\nINPUT:\n" + json.dumps({"text": "actual source"}))
    assert source_from_car_prompt(good) == "actual source"
    good.write_text('INPUT: {"text": "not exact marker"}')
    with pytest.raises(ValueError, match="INPUT marker"):
        source_from_car_prompt(good)
    good.write_text('instructions\nINPUT:\n{"foo": "no text"}')
    with pytest.raises(ValueError, match="missing document text"):
        source_from_car_prompt(good)


def test_report_never_certifies_release(tmp_path):
    from bench.b0plus_step3f_rule_witness import write_report
    item = {
        "item": "sample-A", "mode": "classical", "score": "ABSTAIN", "finding": "INVALID",
        "gate_reasons": "policy_overlap", "query_symbols": ["may_act"],
        "verified_witnesses": 0, "witness_rules": [],
        "overlapping_unsupported_fragments": [], "release_certified": False,
    }
    write_report([item], tmp_path)
    rows = json.loads((tmp_path / "rule_witnesses.json").read_text())
    assert rows[0]["release_certified"] is False
    assert "review required" in (tmp_path / "rule_witnesses.md").read_text().lower()
    assert "unreviewed" in (tmp_path / "review_frontier.csv").read_text()
