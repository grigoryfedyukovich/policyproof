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

from app.dsl.ast import Expr  # noqa: E402


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench_scenario_grounding", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _rule(rid: str, antecedent: Expr, consequent: Expr):
    return SimpleNamespace(
        rule_id=rid,
        name=rid,
        source_relation="enables",
        guard=None,
        exceptions=(),
        assertion=Expr(op="implies", antecedent=antecedent, consequent=consequent),
    )


def test_candidates_only_include_scenario_near_misses_and_deduplicate(arc) -> None:
    target = Expr(op="ref", symbol_id="may_receive_help")
    near = _rule("r1", Expr(op="ref", symbol_id="cannot_afford_payment"), target)
    duplicate = _rule("r2", Expr(op="ref", symbol_id="cannot_afford_payment"), target)
    open_rule = _rule("r3", Expr(op="ref", symbol_id="has_form"), target)
    module = SimpleNamespace(rules=(near, duplicate, open_rule))
    scenario = "I cannot afford this payment every month."
    names = {
        "cannot_afford_payment": "cannot afford payment",
        "has_form": "has the required form",
        "may_receive_help": "may receive help",
    }
    diag = arc.sat_antecedent_blocker_diagnostics(
        module,
        Expr(op="bool", bool_value=True),
        scenario,
        target,
        name_map=names,
    )
    assert diag["counts"]["scenario_near_miss"] == 2
    assert diag["counts"]["open_input"] == 1

    candidates = arc.scenario_grounding_review_candidates(
        diag, scenario, name_map=names,
    )
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["symbol_id"] == "cannot_afford_payment"
    assert candidate["desired"] is True
    assert candidate["rule_ids"] == ["r1", "r2"]
    assert candidate["evidence_sentences"] == [scenario]


def test_review_requires_exact_current_candidate_set(arc) -> None:
    candidates = [{
        "candidate_id": "has_fact:true",
        "symbol_id": "has_fact",
        "desired": True,
        "proposition": "has fact",
        "rule_ids": ["r1"],
        "dependency_sources": ["antecedent"],
        "evidence_sentences": ["I have the fact."],
    }]
    with pytest.raises(arc.BenchConfigError, match="stale/unknown"):
        arc._validate_scenario_grounding_review(
            {
                "schema_version": "0.1",
                "decisions": [{
                    "candidate_id": "other:true",
                    "relation": "entailed",
                    "evidence": "I have the fact.",
                    "reason": "explicit",
                }],
            },
            candidates,
            scenario_text="I have the fact.",
        )


def test_non_exact_evidence_is_downgraded_to_uncertain(arc) -> None:
    candidates = [{
        "candidate_id": "has_fact:true",
        "symbol_id": "has_fact",
        "desired": True,
        "proposition": "has fact",
        "rule_ids": ["r1"],
        "dependency_sources": ["antecedent"],
        "evidence_sentences": ["I have the fact."],
    }]
    out = arc._validate_scenario_grounding_review(
        {
            "schema_version": "0.1",
            "decisions": [{
                "candidate_id": "has_fact:true",
                "relation": "entailed",
                "evidence": "I definitely have the fact.",
                "reason": "paraphrased instead of copied",
            }],
        },
        candidates,
        scenario_text="I have the fact.",
    )
    assert out[0]["relation"] == "uncertain"
    assert "exact substring" in out[0]["validation_warning"]


def test_preview_adds_reviewed_literal_without_mutating_original(arc) -> None:
    premise = Expr(op="ref", symbol_id="lives_here")
    decisions = [{
        "candidate_id": "cannot_afford:true",
        "symbol_id": "cannot_afford",
        "desired": True,
        "relation": "entailed",
        "evidence": "I cannot afford it.",
        "reason": "explicit",
        "validation_warning": "",
    }]
    preview = arc.build_scenario_grounding_preview(
        premise, decisions, expr_cls=Expr,
    )
    assert preview["changed"] is True
    assert preview["added"] == [{"symbol_id": "cannot_afford", "value": True}]
    assert set(arc._collect_symbol_ids(preview["premise"])) == {"lives_here", "cannot_afford"}
    assert set(arc._collect_symbol_ids(premise)) == {"lives_here"}


def test_preview_never_adds_conflicting_literal(arc) -> None:
    premise = Expr(op="not", arg=Expr(op="ref", symbol_id="is_adult"))
    decisions = [{
        "candidate_id": "is_adult:true",
        "symbol_id": "is_adult",
        "desired": True,
        "relation": "entailed",
        "evidence": "I am an adult.",
        "reason": "explicit",
        "validation_warning": "",
    }]
    preview = arc.build_scenario_grounding_preview(
        premise, decisions, expr_cls=Expr,
    )
    assert preview["changed"] is False
    assert preview["conflicts"] == ["is_adult"]


def test_contradicted_relation_adds_opposite_literal(arc) -> None:
    premise = Expr(op="bool", bool_value=True)
    decisions = [{
        "candidate_id": "away_12_months:true",
        "symbol_id": "away_12_months",
        "desired": True,
        "relation": "contradicted",
        "evidence": "I will be away for five weeks.",
        "reason": "explicit incompatible duration",
        "validation_warning": "",
    }]
    preview = arc.build_scenario_grounding_preview(
        premise, decisions, expr_cls=Expr,
    )
    assert preview["added"] == [{"symbol_id": "away_12_months", "value": False}]
    assert preview["premise"].op.value == "not"
    assert preview["premise"].arg.symbol_id == "away_12_months"


def test_write_grounding_pack_is_isolated_and_contains_no_question(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    (bd / "manifest.json").write_text(
        '{"protocol":"test","phases":{}}', encoding="utf-8"
    )
    scenario = "I cannot afford this payment."
    candidates = [{
        "candidate_id": "cannot_afford:true",
        "symbol_id": "cannot_afford",
        "desired": True,
        "proposition": "cannot afford payment",
        "rule_ids": ["r1"],
        "dependency_sources": ["antecedent"],
        "evidence_sentences": [scenario],
    }]
    pack = arc.write_refine_scenario_grounding_bundle(
        bd,
        scenario_text=scenario,
        candidates=candidates,
        proposal_id="proposal",
    )
    assert (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.prompt.txt").exists()
    assert (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.json").exists()
    import zipfile
    with zipfile.ZipFile(pack["zip"], "r") as zf:
        assert set(zf.namelist()) == {
            f"{arc.SCENARIO_GROUNDING_PHASE}.prompt.txt",
            f"{arc.SCENARIO_GROUNDING_PHASE}.json",
        }
        prompt = zf.read(f"{arc.SCENARIO_GROUNDING_PHASE}.prompt.txt").decode()
    assert scenario in prompt
    assert '"question"' not in prompt
