from __future__ import annotations

from types import SimpleNamespace
import importlib.util
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

spec = importlib.util.spec_from_file_location("arc_bench", _REPO_ROOT / "bench" / "arc_bench.py")
ab = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(ab)


def _op(value: str):
    return SimpleNamespace(value=value)


def _ref(symbol_id: str):
    return SimpleNamespace(op=_op("ref"), symbol_id=symbol_id, args=[], arg=None,
                           left=None, right=None, antecedent=None, consequent=None)


def _implies(a, b):
    return SimpleNamespace(op=_op("implies"), symbol_id=None, args=[], arg=None,
                           left=None, right=None, antecedent=a, consequent=b)


def _decl(symbol_id: str):
    return SimpleNamespace(symbol_id=symbol_id, sort=SimpleNamespace(kind="Bool"))


def _module():
    # Source asserts a ban on submit and a factual status output.  Generated
    # modal siblings exist, while unrelated condition/modal symbols should not
    # enter the initial question candidates.
    decls = [
        _decl("has_registered"),
        _decl("must_not_submit_request"),
        _decl("may_submit_request"),
        _decl("must_submit_request"),
        _decl("has_approval_status"),
        _decl("may_unrelated_action"),
        _decl("must_unrelated_action"),
        _decl("must_not_unrelated_action"),
    ]
    rules = [
        SimpleNamespace(rule_id="r1", assertion=_implies(_ref("has_registered"), _ref("must_not_submit_request")), guard=None, exceptions=[]),
        SimpleNamespace(rule_id="r2", assertion=_implies(_ref("has_registered"), _ref("has_approval_status")), guard=None, exceptions=[]),
    ]
    return SimpleNamespace(declarations=decls, rules=rules)


def test_initial_outcomes_are_source_backed_families_not_all_bools():
    m = _module()
    assert ab.infer_initial_outcome_symbols(m) == [
        "must_not_submit_request",
        "has_approval_status",
    ]
    assert set(ab.infer_outcome_symbols(m)) != set(ab.infer_initial_outcome_symbols(m))


def test_initial_scenario_vocab_drops_unrelated_modal_closure():
    m = _module()
    vocab = {
        "symbols": [
            {"symbol_id": d.symbol_id, "sort": {"kind": "Bool", "enum_id": None}, "name": d.symbol_id, "aliases": []}
            for d in m.declarations
        ],
        "enums": [], "aliases": [], "groups": [],
    }
    got = ab.initial_scenario_vocabulary(m, vocab)
    ids = {s["symbol_id"] for s in got["symbols"]}
    assert "has_registered" in ids
    assert "has_approval_status" in ids  # non-modal factual symbols stay available
    assert "may_unrelated_action" not in ids
    assert "must_not_submit_request" not in ids


def test_initial_question_vocab_is_exact_candidate_set():
    m = _module()
    vocab = {
        "symbols": [
            {"symbol_id": d.symbol_id, "sort": {"kind": "Bool", "enum_id": None}, "name": d.symbol_id, "aliases": []}
            for d in m.declarations
        ],
        "enums": [], "aliases": [], "groups": [],
    }
    candidates = ab.infer_initial_outcome_symbols(m)
    got = ab.initial_question_vocabulary(vocab, candidates)
    assert [s["symbol_id"] for s in got["symbols"]] == candidates


def test_initial_prompts_are_shorter_than_refinement_prompt():
    q = ab.build_question_prompt(has_groups=False)
    s = ab.build_premise_prompt(has_groups=False)
    r = ab.build_refine_car_prompt()
    assert len(q) < 9000
    assert len(s) < 9000
    assert "Revise ONLY targeted atom(s)" in r


def test_modal_family_exposes_declared_siblings_without_duplicating_candidates():
    from app.dsl.ast import Expr, Rule, PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl

    def ref(sid: str):
        return Expr(op="ref", symbol_id=sid)

    rule = Rule(
        rule_id="r1", name="registered / submit request",
        guard=Expr.boolean(True), exceptions=[], provenance=[],
        assertion=Expr(op="implies", antecedent=ref("has_registered"),
                       consequent=ref("must_not_submit_request")),
    )
    decls = [
        bool_symbol_decl("has_registered", name="registered", description="x", span_id="s"),
        bool_symbol_decl("must_not_submit_request", name="must not submit request", description="x", span_id="s"),
        bool_symbol_decl("may_submit_request", name="may submit request", description="x", span_id="s"),
        bool_symbol_decl("must_submit_request", name="must submit request", description="x", span_id="s"),
    ]
    m = PolicyModule(module_id="m", declarations=decls, rules=[rule])
    candidates = ab.infer_initial_outcome_symbols(m)
    assert candidates == ["must_not_submit_request"]

    families = ab.initial_modal_families(m, candidates)
    assert len(families) == 1
    family = families[0]
    assert family["action_name"] == "submit request"
    assert family["source_symbols"] == ["must_not_submit_request"]
    assert family["query_symbols"] == {
        "permission": "may_submit_request",
        "obligation": "must_submit_request",
        "prohibition": "must_not_submit_request",
    }

    ctx = ab.outcome_candidate_context(m, candidates)
    assert list(ctx) == ["must_not_submit_request"]
    assert "may_submit_request" not in ctx
