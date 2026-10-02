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


def _write_grounding_commit_bundle(
    arc, tmp_path, *, relation="entailed", desired=True, premise=None,
    transition="SATISFIABLE_BUT_NOT_ENTAILED->SATISFIABLE_BUT_NOT_ENTAILED",
):
    import json

    bd = tmp_path / "dev-commit"
    bd.mkdir()
    scenario_text = "I cannot afford this payment."
    (bd / "formalize_car.json").write_text('{"atoms":[]}', encoding="utf-8")
    (bd / "formalize_car.prompt.txt").write_text("car prompt", encoding="utf-8")
    scenario_payload = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "p",
        "policy_semantic_hash": "h",
        "premise": premise or {"op": "bool", "bool_value": True},
        "group_instantiations": [],
        "ambiguities": [],
        "unsupported_fragments": [],
    }
    (bd / "scenario.json").write_text(json.dumps(scenario_payload), encoding="utf-8")
    (bd / "scenario.prompt.txt").write_text("scenario prompt", encoding="utf-8")
    (bd / "question.json").write_text(
        '{"matched":true,"conclusion":{"op":"bool","bool_value":true}}',
        encoding="utf-8",
    )
    (bd / "question.prompt.txt").write_text("question prompt", encoding="utf-8")
    (bd / "OPERATOR.md").write_text("operator", encoding="utf-8")
    (bd / "manifest.json").write_text(json.dumps({
        "protocol": "test",
        "phases": {
            arc.SCENARIO_GROUNDING_PHASE: {"prompt_sha256": "old"},
            "refine_scenario": {"prompt_sha256": "generic"},
        },
    }), encoding="utf-8")
    # Existing generic scenario refinement must be invalidated only when the
    # grounding commit actually changes the premise.
    (bd / "refine_scenario.json").write_text('{"some":"old refinement"}', encoding="utf-8")
    (bd / "refine_scenario.prompt.txt").write_text("old generic refine", encoding="utf-8")

    candidate = {
        "candidate_id": "cannot_afford:true",
        "symbol_id": "cannot_afford",
        "desired": desired,
        "proposition": "cannot afford payment",
        "rule_ids": ["r1"],
        "dependency_sources": ["antecedent"],
        "evidence_sentences": [scenario_text],
    }
    review = {
        "schema_version": "0.1",
        "decisions": [{
            "candidate_id": candidate["candidate_id"],
            "relation": relation,
            "evidence": scenario_text if relation in {"entailed", "contradicted"} else "",
            "reason": "explicit" if relation in {"entailed", "contradicted"} else "not explicit",
        }],
    }
    grounding_path = bd / f"{arc.SCENARIO_GROUNDING_PHASE}.json"
    grounding_path.write_text(json.dumps(review), encoding="utf-8")
    (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.prompt.txt").write_text(
        "grounding prompt", encoding="utf-8",
    )

    decisions = arc._validate_scenario_grounding_review(
        review, [candidate], scenario_text=scenario_text,
    )
    rebuilt = arc.build_scenario_grounding_preview(
        Expr.model_validate(scenario_payload["premise"]), decisions, expr_cls=Expr,
    )
    candidates = [candidate]
    preview = {
        "schema_version": "0.2",
        "proposal_id": "p1",
        "scenario_text_sha256": arc._sha256_text(scenario_text),
        "base_phase_sha256": {
            "car": arc._sha256_file(bd / "formalize_car.json"),
            "scenario": arc._sha256_file(bd / "scenario.json"),
            "question": arc._sha256_file(bd / "question.json"),
        },
        "review_sha256": arc._sha256_file(grounding_path),
        "candidate_sha256": arc._sha256_text(json.dumps(
            arc._canonical_json_value(candidates), ensure_ascii=False,
            sort_keys=True, separators=(",", ":"),
        )),
        "candidates": candidates,
        "validated_decisions": decisions,
        "review_counts": {relation: 1},
        "added_literals": rebuilt["added"],
        "conflicts": rebuilt["conflicts"],
        "old_finding": "SATISFIABLE_BUT_NOT_ENTAILED",
        "preview_finding": transition.split("->", 1)[-1],
        "transition": transition,
        "committed": False,
    }
    (bd / "scenario_grounding_preview.json").write_text(json.dumps(preview), encoding="utf-8")
    return bd, scenario_text


def test_apply_grounding_commits_source_validated_literal_even_without_solver_improvement(
    arc, tmp_path,
) -> None:
    bd, scenario_text = _write_grounding_commit_bundle(
        arc, tmp_path,
        transition="SATISFIABLE_BUT_NOT_ENTAILED->SATISFIABLE_BUT_NOT_ENTAILED",
    )
    out = arc.apply_scenario_grounding_bundle(bd, scenario_text=scenario_text)
    assert out["stage"] == "scenario_grounding_committed"
    assert out["added_literals"] == 1

    scenario = arc._read_json_maybe_fenced(bd / "scenario.json")
    assert set(
        arc._collect_symbol_ids(Expr.model_validate(scenario["premise"]))
    ) == {"cannot_afford"}
    history = Path(out["history_dir"])
    assert (history / "originals" / "scenario.json").exists()
    assert (history / "submitted_refinements" / f"{arc.SCENARIO_GROUNDING_PHASE}.json").exists()
    assert (history / "commit.json").exists()
    # A generic scenario repair authored against the old premise is stale now.
    assert not (bd / "refine_scenario.json").exists()
    assert (history / "invalidated_refinements" / "refine_scenario.json").exists()


def test_apply_grounding_archives_reviewed_not_stated_as_noop(arc, tmp_path) -> None:
    bd, scenario_text = _write_grounding_commit_bundle(
        arc, tmp_path, relation="not_stated",
    )
    before = (bd / "scenario.json").read_bytes()
    out = arc.apply_scenario_grounding_bundle(bd, scenario_text=scenario_text)
    assert out["stage"] == "scenario_grounding_noop"
    assert out["added_literals"] == 0
    assert (bd / "scenario.json").read_bytes() == before
    # No semantic scenario change => existing generic scenario refinement remains valid.
    assert (bd / "refine_scenario.json").exists()
    submitted = (
        Path(out["history_dir"]) / "submitted_refinements"
        / f"{arc.SCENARIO_GROUNDING_PHASE}.json"
    )
    assert submitted.exists()


def test_apply_grounding_rejects_stale_base_before_mutation(arc, tmp_path) -> None:
    bd, scenario_text = _write_grounding_commit_bundle(arc, tmp_path)
    original = (bd / "scenario.json").read_text(encoding="utf-8")
    (bd / "question.json").write_text('{"changed":true}', encoding="utf-8")
    with pytest.raises(arc.BenchConfigError, match="question.json changed"):
        arc.apply_scenario_grounding_bundle(bd, scenario_text=scenario_text)
    assert (bd / "scenario.json").read_text(encoding="utf-8") == original
    assert not (bd / "refinement_history").exists()


def test_apply_grounding_rejects_premise_conflict(arc, tmp_path) -> None:
    bd, scenario_text = _write_grounding_commit_bundle(
        arc, tmp_path,
        premise={"op": "not", "arg": {"op": "ref", "symbol_id": "cannot_afford"}},
    )
    # The dry-run correctly recorded a conflict; a controlled commit must fail closed.
    with pytest.raises(arc.BenchConfigError, match="conflicts with the current explicit premise"):
        arc.apply_scenario_grounding_bundle(bd, scenario_text=scenario_text)
    assert not (bd / "refinement_history").exists()
