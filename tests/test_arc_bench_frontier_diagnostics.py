from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.dsl.ast import Claim, Expr  # noqa: E402


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench_frontier_diag", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _rule(rid: str, antecedent: Expr, consequent: Expr, *, relation: str = "enables"):
    return SimpleNamespace(
        rule_id=rid,
        name=rid,
        source_relation=relation,
        guard=None,
        exceptions=(),
        assertion=Expr(op="implies", antecedent=antecedent, consequent=consequent),
    )


def test_sat_blocker_taxonomy_distinguishes_open_input_and_policy_derived(arc) -> None:
    x = Expr(op="ref", symbol_id="may_receive_help")
    need_input = _rule("r-input", Expr(op="ref", symbol_id="has_form"), x)
    need_derived = _rule("r-derived", Expr(op="ref", symbol_id="is_eligible"), x)
    producer = _rule(
        "r-producer",
        Expr(op="ref", symbol_id="meets_test"),
        Expr(op="ref", symbol_id="is_eligible"),
    )
    module = SimpleNamespace(rules=(need_input, need_derived, producer))
    diag = arc.sat_antecedent_blocker_diagnostics(
        module,
        Expr(op="bool", bool_value=True),
        "The applicant is waiting for a decision.",
        x,
        name_map={
            "has_form": "has the required form",
            "is_eligible": "is eligible",
            "meets_test": "meets the test",
            "may_receive_help": "may receive help",
        },
    )
    assert diag["counts"]["open_input"] == 1
    assert diag["counts"]["policy_derived"] == 1
    assert diag["target_rule_count"] == 2


def test_sat_blocker_taxonomy_marks_explicit_contradiction(arc) -> None:
    x = Expr(op="ref", symbol_id="may_apply")
    rule = _rule("r1", Expr(op="ref", symbol_id="is_adult"), x)
    module = SimpleNamespace(rules=(rule,))
    premise = Expr(op="not", arg=Expr(op="ref", symbol_id="is_adult"))
    diag = arc.sat_antecedent_blocker_diagnostics(
        module, premise, "I am a child.", x, name_map={"is_adult": "is adult"}
    )
    assert diag["counts"]["contradicted"] == 1


def test_premise_core_grounding_marks_load_bearing_weak_fact(arc) -> None:
    premise = Expr(
        op="and",
        args=(
            Expr(op="ref", symbol_id="has_license"),
            Expr(op="ref", symbol_id="lives_in_region"),
        ),
    )
    claim = Claim(
        claim_id="c",
        premise=premise,
        conclusion=Expr(op="ref", symbol_id="may_apply"),
        source_text="synthetic diagnostic test",
    )

    # Treat has_license as load-bearing: removing it changes VALID -> SAT.
    def fake_verify(*, claim, module, timeout_ms, smt_dump_session=None):
        ids = arc._collect_symbol_ids(claim.premise)
        finding = "VALID" if "has_license" in ids else "SATISFIABLE_BUT_NOT_ENTAILED"
        return SimpleNamespace(finding=finding)

    declarations = (
        SimpleNamespace(symbol_id="has_license", name="has a professional licence", description=""),
        SimpleNamespace(symbol_id="lives_in_region", name="lives in the region", description=""),
    )
    module = SimpleNamespace(declarations=declarations)
    diag = arc.premise_core_grounding_diagnostics(
        claim=claim,
        premise_expr=premise,
        scenario_text="I live in the region.",  # no support for has_license
        module=module,
        verify_module=module,
        verify_claim_fn=fake_verify,
        original_finding="VALID",
        expr_cls=Expr,
        timeout_ms=100,
    )
    assert diag["load_bearing"] == 1
    assert diag["load_bearing_weak_grounding"] == 1
    lb = [r for r in diag["terms"] if r["load_bearing"]]
    assert lb[0]["symbols"] == ["has_license"]
    assert lb[0]["grounded"] is False


def test_action_neighbor_detector_surfaces_detached_restriction(arc) -> None:
    qdecl = SimpleNamespace(
        symbol_id="may_complain_about_adviser",
        name="may complain about an adviser",
        action_id="complain_about_adviser",
        modality="may",
    )
    neighbor = SimpleNamespace(
        symbol_id="must_not_make_complaint_after_deadline",
        name="must not make a complaint after 12 months",
        action_id="make_complaint_after_deadline",
        modality="must_not",
    )
    unrelated = SimpleNamespace(
        symbol_id="must_not_appeal_decision",
        name="must not appeal a decision",
        action_id="appeal_decision",
        modality="must_not",
    )
    rules = (
        _rule("r-q", Expr(op="bool", bool_value=True), Expr(op="ref", symbol_id=qdecl.symbol_id)),
        _rule("r-neighbor", Expr(op="bool", bool_value=True), Expr(op="ref", symbol_id=neighbor.symbol_id), relation="prohibits"),
        _rule("r-other", Expr(op="bool", bool_value=True), Expr(op="ref", symbol_id=unrelated.symbol_id), relation="prohibits"),
    )
    module = SimpleNamespace(declarations=(qdecl, neighbor, unrelated), rules=rules)
    rows = arc.action_neighbor_diagnostics(
        module, Expr(op="ref", symbol_id=qdecl.symbol_id)
    )
    assert any(r["neighbor_symbol"] == neighbor.symbol_id for r in rows)
    assert not any(r["neighbor_symbol"] == unrelated.symbol_id for r in rows)


def test_action_neighbor_detector_ignores_already_shared_action_id(arc) -> None:
    qdecl = SimpleNamespace(
        symbol_id="may_apply",
        name="may apply",
        action_id="apply",
        modality="may",
    )
    ban = SimpleNamespace(
        symbol_id="must_not_apply",
        name="must not apply",
        action_id="apply",
        modality="must_not",
    )
    module = SimpleNamespace(
        declarations=(qdecl, ban),
        rules=(
            _rule("r1", Expr(op="bool", bool_value=True), Expr(op="ref", symbol_id=qdecl.symbol_id)),
            _rule("r2", Expr(op="bool", bool_value=True), Expr(op="ref", symbol_id=ban.symbol_id), relation="prohibits"),
        ),
    )
    assert arc.action_neighbor_diagnostics(
        module, Expr(op="ref", symbol_id=qdecl.symbol_id)
    ) == []
