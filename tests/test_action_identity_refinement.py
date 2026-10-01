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
    assert "same_action|distinct_action|uncertain" in prompt.read_text(encoding="utf-8")
    assert not arc._phase_filled(answer)
    assert Path(pack["zip"]).exists()
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert "refine_action_identity" in manifest["phases"]
