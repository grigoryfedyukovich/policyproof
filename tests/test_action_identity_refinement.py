from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.dsl.ast import Expr

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location("arc_bench_action_identity", _REPO_ROOT / "bench" / "arc_bench.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _decl(sid: str, name: str, action_id: str, modality: str):
    return SimpleNamespace(
        symbol_id=sid,
        name=name,
        action_id=action_id,
        modality=modality,
    )


def _ref(start: int, end: int):
    return SimpleNamespace(span_id="span-1", start=start, end=end)


def _rule(rid: str, sid: str, *, relation="enables", start=0, end=20, exceptions=()):
    assertion = Expr(
        op="implies",
        antecedent=Expr.boolean(True),
        consequent=Expr.ref(sid),
    )
    return SimpleNamespace(
        rule_id=rid,
        name=rid,
        assertion=assertion,
        source_relation=relation,
        exceptions=exceptions,
        provenance=(_ref(start, end),),
    )


def _module(decls, rules):
    return SimpleNamespace(declarations=tuple(decls), rules=tuple(rules))


def test_action_identity_candidate_accepts_time_off_paraphrase_on_sat(arc):
    q = _decl("may_take_time_off", "may you take time off", "take_time_off", "may")
    n = _decl("may_get_time_off", "may you get time off", "get_time_off", "may")
    module = _module(
        [q, n],
        [_rule("r-q", q.symbol_id, start=0, end=20), _rule("r-n", n.symbol_id, start=30, end=50)],
    )
    rows = arc.action_identity_refinement_candidates(
        module,
        Expr.ref(q.symbol_id),
        finding_value="SATISFIABLE_BUT_NOT_ENTAILED",
        policy_text="x" * 80,
    )
    assert len(rows) == 1
    assert rows[0]["trigger"] == "alternate_sink"
    assert rows[0]["neighbor_symbol"] == n.symbol_id


def test_action_identity_candidate_rejects_register_deregister_topic_neighbor(arc):
    q = _decl("may_register_casc", "may you register as a CASC", "register_casc", "may")
    n = _decl("may_deregister_casc", "may you deregister a CASC", "deregister_casc", "may")
    module = _module(
        [q, n],
        [_rule("r-q", q.symbol_id), _rule("r-n", n.symbol_id, start=30, end=50)],
    )
    rows = arc.action_identity_refinement_candidates(
        module,
        Expr.ref(q.symbol_id),
        finding_value="SATISFIABLE_BUT_NOT_ENTAILED",
        policy_text="x" * 80,
    )
    assert rows == []


def test_action_identity_candidate_accepts_nearby_nominalized_restriction(arc):
    q = _decl(
        "may_complain_adviser",
        "may you complain about an immigration adviser",
        "complain_adviser",
        "may",
    )
    n = _decl(
        "must_not_old_complaint",
        "must not you make a complaint more than 12 months ago",
        "old_complaint",
        "must_not",
    )
    module = _module(
        [q, n],
        [_rule("r-q", q.symbol_id, start=100, end=160), _rule("r-n", n.symbol_id, start=180, end=240)],
    )
    rows = arc.action_identity_refinement_candidates(
        module,
        Expr.ref(q.symbol_id),
        finding_value="VALID",
        policy_text="x" * 300,
    )
    assert len(rows) == 1
    assert rows[0]["trigger"] == "detached_restriction"
    assert rows[0]["predicate_match"] is True
    assert rows[0]["source_gap"] == 20


def test_action_identity_candidate_rejects_same_generic_apply_verb_different_object(arc):
    q = _decl("may_apply_asylum", "may you apply for asylum", "apply_asylum", "may")
    n = _decl("may_apply_funding", "may you apply for travel funding", "apply_funding", "may")
    module = _module(
        [q, n],
        [_rule("r-q", q.symbol_id), _rule("r-n", n.symbol_id, start=30, end=50)],
    )
    rows = arc.action_identity_refinement_candidates(
        module,
        Expr.ref(q.symbol_id),
        finding_value="SATISFIABLE_BUT_NOT_ENTAILED",
        policy_text="x" * 80,
    )
    assert rows == []


def test_write_action_identity_pack_is_isolated_and_placeholder(arc, tmp_path: Path):
    bundle = tmp_path / "dev-x"
    bundle.mkdir()
    (bundle / "manifest.json").write_text(
        json.dumps({"protocol": "conditionalqa-frontier-phased-v1", "proposal_id": "p", "phases": {}}),
        encoding="utf-8",
    )
    candidates = [{
        "trigger": "alternate_sink",
        "query_symbol": "may_take_time_off",
        "query_action_id": "a1",
        "query_label": "may you take time off",
        "neighbor_symbol": "may_get_time_off",
        "neighbor_action_id": "a2",
        "neighbor_label": "may you get time off",
        "neighbor_rule_id": "r-2",
        "neighbor_relation": "enables",
        "neighbor_modality": "may",
        "shared_tokens": 2,
        "coverage": 0.667,
        "predicate_match": False,
        "source_gap": 20,
        "query_source": ["You can take time off."],
        "neighbor_source": ["You can get time off."],
    }]
    pack = arc.write_refine_action_identity_bundle(bundle, candidates=candidates, proposal_id="p")
    prompt = bundle / "refine_action_identity.prompt.txt"
    answer = bundle / "refine_action_identity.json"
    assert prompt.exists() and answer.exists()
    assert "equivalent_proposition|same_action_family|same_action_constrained|distinct_action|uncertain" in prompt.read_text(encoding="utf-8")
    assert not arc._phase_filled(answer)
    assert Path(pack["zip"]).exists()
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert "refine_action_identity" in manifest["phases"]


def _real_decl(sid: str, name: str, action_id: str, modality: str):
    from app.dsl.ast import BOOL, SymbolDecl
    return SymbolDecl(
        symbol_id=sid,
        name=name,
        sort=BOOL,
        description=name,
        action_id=action_id,
        modality=modality,
    )


def _real_rule(rid: str, sid: str):
    from app.dsl.ast import Rule
    return Rule(
        rule_id=rid,
        name=rid,
        assertion=Expr(
            op="implies",
            antecedent=Expr.boolean(True),
            consequent=Expr.ref(sid),
        ),
    )


def _real_module(decls, rules):
    from app.dsl.ast import PolicyModule
    return PolicyModule(
        module_id="m",
        source_document_ids=("d",),
        declarations=tuple(decls),
        rules=tuple(rules),
    )


def test_validate_action_identity_review_requires_exact_current_pairs(arc):
    candidates = [
        {"query_symbol": "may_take", "neighbor_symbol": "may_get"},
        {"query_symbol": "may_take", "neighbor_symbol": "must_not_take"},
    ]
    payload = {
        "schema_version": "0.2",
        "decisions": [
            {
                "query_symbol": "may_take",
                "neighbor_symbol": "may_get",
                "relation": "equivalent_proposition",
                "canonical": {"actor": "you", "predicate": "take", "object": "time off"},
                "constraint_summary": "",
                "reason": "paraphrase",
            },
            {
                "query_symbol": "may_take",
                "neighbor_symbol": "must_not_take",
                "relation": "uncertain",
                "canonical": {"actor": "", "predicate": "", "object": ""},
                "constraint_summary": "",
                "reason": "insufficient source",
            },
        ],
    }
    out = arc._validate_action_identity_review(payload, candidates)
    assert [x["relation"] for x in out] == ["equivalent_proposition", "uncertain"]

    payload["decisions"] = payload["decisions"][:1]
    with pytest.raises(arc.BenchConfigError, match="incomplete"):
        arc._validate_action_identity_review(payload, candidates)


def test_action_identity_preview_rewrites_same_modality_alias_to_query_symbol(arc):
    q = _real_decl("may_take_time_off", "may you take time off", "take_time_off", "may")
    n = _real_decl("may_get_time_off", "may you get time off", "get_time_off", "may")
    module = _real_module([q, n], [_real_rule("r-n", n.symbol_id)])
    decisions = [{
        "query_symbol": q.symbol_id,
        "neighbor_symbol": n.symbol_id,
        "relation": "equivalent_proposition",
        "canonical": {"actor": "you", "predicate": "take", "object": "time off"},
        "constraint_summary": "",
        "reason": "same proposition",
    }]
    preview = arc.build_action_identity_preview(
        module,
        Expr.boolean(True),
        Expr.ref(q.symbol_id),
        decisions,
    )
    assert preview["ref_mapping"] == {n.symbol_id: q.symbol_id}
    assert preview["conclusion"] == Expr.ref(q.symbol_id)
    assertion = preview["module"].rules[0].assertion
    assert assertion.consequent == Expr.ref(q.symbol_id)
    decls = {d.symbol_id: d for d in preview["module"].declarations}
    assert decls[q.symbol_id].action_id == "take_time_off"
    assert decls[n.symbol_id].action_id == "take_time_off"


def test_action_identity_preview_links_cross_modality_without_collapsing_symbols(arc):
    q = _real_decl("may_complain", "may you complain", "complain", "may")
    n = _real_decl(
        "must_not_old_complaint",
        "must not you complain after 12 months",
        "old_complaint",
        "must_not",
    )
    module = _real_module([q, n], [_real_rule("r-ban", n.symbol_id)])
    decisions = [{
        "query_symbol": q.symbol_id,
        "neighbor_symbol": n.symbol_id,
        "relation": "same_action_family",
        "canonical": {"actor": "you", "predicate": "complain", "object": ""},
        "constraint_summary": "",
        "reason": "same action, different modality only",
    }]
    preview = arc.build_action_identity_preview(
        module,
        Expr.boolean(True),
        Expr.ref(q.symbol_id),
        decisions,
    )
    assert preview["ref_mapping"] == {}
    decls = {d.symbol_id: d for d in preview["module"].declarations}
    assert decls[q.symbol_id].action_id == "complain"
    assert decls[n.symbol_id].action_id == "complain"
    # Different modalities remain distinct propositions; coherence axioms are
    # added later by the verifier preview.
    assert preview["module"].rules[0].assertion.consequent == Expr.ref(n.symbol_id)


def test_action_identity_preview_does_not_merge_constrained_same_action(arc):
    q = _real_decl("may_take_time_off", "may you take time off", "take_time_off", "may")
    n = _real_decl(
        "must_not_take_time_off_after_birth",
        "must not you take time off after the birth",
        "take_time_off_after_birth",
        "must_not",
    )
    module = _real_module([q, n], [_real_rule("r-ban", n.symbol_id)])
    decisions = [{
        "query_symbol": q.symbol_id,
        "neighbor_symbol": n.symbol_id,
        "relation": "same_action_constrained",
        "canonical": {"actor": "you", "predicate": "take", "object": "time off"},
        "constraint_summary": "neighbor applies only after the birth",
        "reason": "same core action with a temporal restriction",
    }]
    preview = arc.build_action_identity_preview(
        module,
        Expr.boolean(True),
        Expr.ref(q.symbol_id),
        decisions,
    )
    assert preview["changed"] is False
    assert preview["ref_mapping"] == {}
    assert len(preview["constrained_pairs"]) == 1
    decls = {d.symbol_id: d for d in preview["module"].declarations}
    assert decls[q.symbol_id].action_id == "take_time_off"
    assert decls[n.symbol_id].action_id == "take_time_off_after_birth"


def test_constrained_same_action_routes_to_neighbor_rule_car_target(arc):
    decisions = [{
        "query_symbol": "may_take",
        "neighbor_symbol": "must_not_take_after_birth",
        "relation": "same_action_constrained",
        "canonical": {"actor": "you", "predicate": "take", "object": "time off"},
        "constraint_summary": "after the birth",
        "reason": "temporal restriction",
    }]
    candidates = [{
        "query_symbol": "may_take",
        "neighbor_symbol": "must_not_take_after_birth",
        "neighbor_rule_id": "r-ban",
    }]
    targets = arc.identify_action_identity_constraint_refine_targets(decisions, candidates)
    assert len(targets) == 1
    assert targets[0]["rule_id"] == "r-ban"
    assert "qualifier" in targets[0]["reason"]


def test_action_identity_review_modality_mismatch_downgrades_instead_of_aborting(arc):
    candidates = [{
        "query_symbol": "may_complain",
        "neighbor_symbol": "must_not_complain",
        "query_modality": "may",
        "neighbor_modality": "must_not",
    }]
    payload = {
        "schema_version": "0.2",
        "decisions": [{
            "query_symbol": "may_complain",
            "neighbor_symbol": "must_not_complain",
            "relation": "equivalent_proposition",
            "canonical": {"actor": "you", "predicate": "complain", "object": ""},
            "constraint_summary": "",
            "reason": "model overclaimed equivalence",
        }],
    }
    out = arc._validate_action_identity_review(payload, candidates)
    assert out[0]["relation"] == "uncertain"
    assert "modality mismatch" in out[0]["validation_warning"]
    assert out[0]["canonical"] == {"actor": "", "predicate": "", "object": ""}


def test_action_identity_effect_gate_uses_direct_entailment_query(arc):
    class Claim:
        def __init__(self, conclusion):
            self.conclusion = conclusion
        def model_copy(self, update):
            return Claim(update.get("conclusion", self.conclusion))

    claim = Claim(Expr.ref("query"))
    candidates = [
        {"query_symbol": "query", "neighbor_symbol": "entailed"},
        {"query_symbol": "query", "neighbor_symbol": "possible_only"},
    ]

    def fake_verify(*, claim, module, timeout_ms, smt_dump_session):
        sid = claim.conclusion.symbol_id
        finding = "VALID" if sid == "entailed" else "SATISFIABLE_BUT_NOT_ENTAILED"
        return SimpleNamespace(finding=finding)

    out = arc.annotate_action_identity_effect_relevance(
        candidates,
        claim=claim,
        verify_module=object(),
        verify_claim_fn=fake_verify,
        expr_cls=Expr,
        timeout_ms=1000,
    )
    assert out[0]["effect_relevant"] is True
    assert out[0]["neighbor_entailment_finding"] == "VALID"
    assert out[1]["effect_relevant"] is False
    assert out[1]["neighbor_entailment_finding"] == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_constrained_same_action_ignores_nonentailed_neighbor(arc):
    decisions = [{
        "query_symbol": "may_take",
        "neighbor_symbol": "must_not_take_after_birth",
        "relation": "same_action_constrained",
        "canonical": {"actor": "you", "predicate": "take", "object": "time off"},
        "constraint_summary": "after the birth",
        "reason": "temporal restriction",
    }]
    candidates = [{
        "query_symbol": "may_take",
        "neighbor_symbol": "must_not_take_after_birth",
        "neighbor_rule_id": "r-ban",
        "effect_relevant": False,
    }]
    assert arc.identify_action_identity_constraint_refine_targets(decisions, candidates) == []


def test_review_frontier_is_effect_gated_and_trigger_asymmetric(arc):
    candidates = [
        {
            "trigger": "alternate_sink",
            "query_modality": "may",
            "neighbor_modality": "may",
            "predicate_match": True,
            "effect_relevant": True,
            "query_symbol": "q1",
            "neighbor_symbol": "n1",
        },
        {
            "trigger": "alternate_sink",
            "query_modality": "may",
            "neighbor_modality": "may",
            "predicate_match": False,
            "effect_relevant": True,
            "query_symbol": "q2",
            "neighbor_symbol": "n2",
        },
        {
            "trigger": "alternate_sink",
            "query_modality": "may",
            "neighbor_modality": "must",
            "predicate_match": True,
            "effect_relevant": True,
            "query_symbol": "q3",
            "neighbor_symbol": "n3",
        },
        {
            "trigger": "detached_restriction",
            "query_modality": "may",
            "neighbor_modality": "must_not",
            "predicate_match": False,
            "effect_relevant": True,
            "query_symbol": "q4",
            "neighbor_symbol": "n4",
        },
        {
            "trigger": "detached_restriction",
            "query_modality": "may",
            "neighbor_modality": "must_not",
            "predicate_match": True,
            "effect_relevant": False,
            "query_symbol": "q5",
            "neighbor_symbol": "n5",
        },
    ]
    out = arc.select_action_identity_review_candidates(candidates)
    assert [(x["query_symbol"], x["neighbor_symbol"]) for x in out] == [
        ("q1", "n1"),
        ("q4", "n4"),
    ]


def test_constrained_car_target_reason_does_not_copy_llm_free_text(arc):
    decisions = [{
        "query_symbol": "may_complain",
        "neighbor_symbol": "must_not_old_complaint",
        "relation": "same_action_constrained",
        "canonical": {"actor": "you", "predicate": "complain", "object": ""},
        "constraint_summary": "UNRELATED MODEL RATIONALE ABOUT ROAD RIDING",
        "reason": "UNRELATED MODEL RATIONALE ABOUT ROAD RIDING",
    }]
    candidates = [{
        "query_symbol": "may_complain",
        "neighbor_symbol": "must_not_old_complaint",
        "query_label": "may complain about an adviser",
        "neighbor_label": "must not make an old complaint",
        "neighbor_rule_id": "r-ban",
        "effect_relevant": True,
    }]
    targets = arc.identify_action_identity_constraint_refine_targets(decisions, candidates)
    assert len(targets) == 1
    assert "UNRELATED MODEL RATIONALE" not in targets[0]["reason"]
    assert "may complain about an adviser" in targets[0]["reason"]
    assert "must not make an old complaint" in targets[0]["reason"]


def test_retire_unwritten_identity_generation_moves_all_top_level_artifacts(arc, tmp_path: Path):
    bundle = tmp_path / "dev-x"
    bundle.mkdir()
    (bundle / "refine_action_identity.json").write_text('{"schema_version":"0.2","decisions":[]}', encoding="utf-8")
    (bundle / "refine_action_identity.prompt.txt").write_text("old prompt", encoding="utf-8")
    (bundle / "action_identity_preview.json").write_text("{}", encoding="utf-8")
    zip_path = arc._isolated_zip_path(bundle, arc.ACTION_IDENTITY_PHASE)
    zip_path.write_bytes(b"old zip")

    arc._retire_unwritten_refine_fills(bundle, written=set())

    assert not (bundle / "refine_action_identity.json").exists()
    assert not (bundle / "refine_action_identity.prompt.txt").exists()
    assert not (bundle / "action_identity_preview.json").exists()
    assert not zip_path.exists()
    archived = list((bundle / "refinement_history" / "stale-action-identity").glob("generation-*"))
    assert len(archived) == 1
    assert (archived[0] / "refine_action_identity.json").exists()
