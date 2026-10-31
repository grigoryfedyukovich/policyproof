"""Permission questions are answered with may_X -- never with a ban literal.

The bug: "can I X?" was encoded as not(ref(must_not_X)) ("no ban applies"), and a
live rewrite (apply_permission_ban_encoding) forced that shape even when the model
never wrote it.  "No ban applies" is not "X is permitted": the only axiom linking
the modalities is must_not_X -> not may_X, so absence of a ban never derives
permission, while an unrelated duty (duty -> must_X, with must_X excluding
must_not_X) *does* derive not(must_not_X) -- a manufactured "yes".

The fix has two halves, both covered here:

* modal closure -- composition declares may_X / must_X / must_not_X for every
  action, so the permission atom always exists to be asked about (a fired ban
  still answers NO through the exclusion axiom; silence abstains);
* the question layer rejects ban literals for permission/refusal questions
  instead of rewriting them (deterministic compiler, deterministic audit, and
  every prompt that used to teach the old encoding).

Run:  python tests/test_permission_encoding.py      (or: pytest tests/...)
"""
from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import inspect
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "backend"))
sys.path.insert(0, str(_REPO / "bench"))

from app.policy_builder import relation_rules as rr  # noqa: E402
import arc_bench as ab  # noqa: E402


def _atom(cond, act="camp", modality="may", relation="enables", pol="positive"):
    return dict(condition={"label": cond, "polarity": pol},
                action={"label": act, "modality": modality}, relation=relation)


def _compose(atoms):
    return rr.compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")


def _ids(env):
    return {d["symbol_id"] for d in env["declarations"] if d["kind"] == "symbol"}


# ---- modal closure ----------------------------------------------------------
def test_closure_declares_all_three_modalities_for_a_ban_only_policy():
    env = _compose([_atom("after dark", "camp", "must_not")])
    assert {"may_camp", "must_camp", "must_not_camp"} <= _ids(env)


def test_closure_only_adds_the_missing_siblings():
    env = _compose([_atom("adult", "vote", "may"), _atom("felon", "vote", "must_not")])
    assert {"may_vote", "must_vote", "must_not_vote"} <= _ids(env)
    assert [d["symbol_id"] for d in env["declarations"]].count("may_vote") == 1


def test_closure_adds_declarations_never_rules():
    atoms = [_atom("after dark", "camp", "must_not")]
    env = _compose(atoms)
    assert len(env["rules"]) == 1
    assert env["rules"][0]["assertion"]["consequent"] == {"op": "ref", "symbol_id": "must_not_camp"}
    assert "may_camp" not in str(env["rules"]) and "must_camp" not in str(env["rules"])


def test_closure_does_not_touch_condition_facts():
    env = _compose([_atom("is a minor", "vote", "may")])
    assert {i for i in _ids(env) if not i.startswith(("may_", "must_"))} == {"is_a_minor"}


def test_closure_carries_action_metadata_on_the_atoms_path():
    env = _compose([_atom("after dark", "camp", "must_not")])
    by = {d["symbol_id"]: d for d in env["declarations"] if d["kind"] == "symbol"}
    for sid, modality in (("may_camp", "may"), ("must_camp", "must"), ("must_not_camp", "must_not")):
        assert (by[sid].get("action_id"), by[sid].get("modality")) == ("camp", modality), sid


def test_closure_is_idempotent_and_names_stay_unique():
    env = _compose([_atom("a", "file the return", "may"), _atom("b", "pay tax", "must")])
    again = rr.close_action_modalities(env["declarations"], span_id="s")
    assert len(again) == len(env["declarations"])
    names = [d["name"].casefold().strip() for d in env["declarations"]]
    assert len(names) == len(set(names))            # validate_module requires unique names


def test_closure_skips_a_sibling_that_would_reparse_as_another_action():
    # stem "not_apply": "must_" + stem reads back as must_not_apply, a different action.
    env = _compose([_atom("c", "not apply", "may")])
    for d in env["declarations"]:
        if d["kind"] == "symbol" and d.get("action_id"):
            assert rr.deontic_split(d["symbol_id"]) == (d["modality"], d["action_id"]), d["symbol_id"]


def test_closure_for_tree_composer_respects_action_ids():
    decls = [rr.bool_symbol_decl("has_x", "x", "x", "s"),
             rr.bool_symbol_decl("must_not_camp", "must not camp", "d", "s")]
    out = rr.close_action_modalities(decls, span_id="s", action_ids={"must_not_camp"})
    assert {d["symbol_id"] for d in out} == {"has_x", "must_not_camp", "may_camp", "must_camp"}
    # a fact is never closed even if its name happens to look deontic
    out = rr.close_action_modalities(decls, span_id="s", action_ids=set())
    assert len(out) == 2


# ---- permission-question detection -----------------------------------------
PERMISSION_QUESTIONS = [
    "Can I camp after dark?", "Can we camp here?", "Can a tenant sublet?",
    "May the tenant sublet?", "Am I entitled to camp?", "Are we permitted to camp?",
    "Is camping permitted?", "Is it OK to camp?", "Do I have the right to camp?",
    "Under what circumstances can I camp?", "Which items may be claimed?",
    "If so, could they camp?", "Are employees allowed to smoke?",
    "Would it be acceptable to camp?", "Might I camp there?",
]
NON_PERMISSION_QUESTIONS = [
    "What is the annual permit fee?", "Is camping prohibited?", "Do I have to pay the fee?",
    "Must I register?", "Is registration required?", "How much is the fee?",
    "The deadline is in May 2019, what applies?",
]


def test_permission_question_detection_covers_common_phrasings():
    assert [q for q in PERMISSION_QUESTIONS if not ab._question_is_permission(q)] == []


def test_permission_question_detection_is_not_a_catch_all():
    assert [q for q in NON_PERMISSION_QUESTIONS if ab._question_is_permission(q)] == []


# ---- the rewrite is gone ---------------------------------------------------
def test_ban_rewrite_helpers_are_removed():
    assert not hasattr(ab, "apply_permission_ban_encoding")
    assert not hasattr(ab, "_wrap_bare_must_not_ref")


def test_ban_symbol_ids_finds_bans_at_any_polarity_and_depth():
    ref = lambda s: {"op": "ref", "symbol_id": s}          # noqa: E731
    assert ab._ban_symbol_ids(ref("must_not_x")) == {"must_not_x"}
    assert ab._ban_symbol_ids({"op": "not", "arg": ref("must_not_x")}) == {"must_not_x"}
    assert ab._ban_symbol_ids({"op": "or", "args": [ref("may_y"), {"op": "not", "arg": ref("must_not_x")}]}) == {"must_not_x"}
    assert ab._ban_symbol_ids(ref("may_x")) == set()
    assert ab._ban_symbol_ids(ref("must_notify_x")) == set()   # must_notify_ is not a ban


def test_ban_symbol_ids_fails_closed_instead_of_reporting_no_bans():
    """Model-like objects with only some optional fields still traverse; a broken node
    raises (so the deterministic audit rejects) rather than returning an empty set."""
    from types import SimpleNamespace as NS
    leaf = NS(symbol_id="must_not_x", arg=None, args=())
    node = NS(symbol_id=None, arg=leaf, args=())            # no .left/.right/.antecedent at all
    assert ab._ban_symbol_ids(node) == {"must_not_x"}

    class Broken:
        symbol_id = None
        @property
        def arg(self):
            raise RuntimeError("boom")
    try:
        ab._ban_symbol_ids(Broken())
    except RuntimeError:
        pass
    else:
        raise AssertionError("traversal error must propagate, not be swallowed")


# ---- every prompt that taught the old encoding no longer does --------------
_FORBIDDEN = (
    "conclusion=not(ref(must_not_camp_after_dark))",
    "that is still a match: conclusion=not(ref(must_not_X))",
    "(polarity encoding), not a",
    "wrapped bare must_not ref as not(ref",
    "onto a ban of that same action (PERMISSION vs BAN)",
)


def test_no_prompt_or_log_line_teaches_ban_negation_for_permission():
    src = arc_bench_source(ab.__file__)
    for text in _FORBIDDEN:
        assert text not in src, text
    # the atom prompt no longer tells the model to select {must_not_X, polarity=negative}
    atom_src = inspect.getsource(ab.build_question_atom_prompt)
    assert '"polarity\\": \\"negative\\"} -- the compiler' not in atom_src
    assert "may_camp_after_dark" in atom_src


def test_live_prompt_teaches_may_x_for_permission():
    src = inspect.getsource(ab.build_question_prompt)   # source-level: no pydantic needed
    assert "conclusion=ref(may_camp_after_dark)" in src
    assert "Never encode a permission question with a ban literal" in src


def test_llm_audit_prompt_rejects_ban_literal_for_permission():
    src = arc_bench_source(ab.__file__)
    assert "is NOT the same" in src and "Return supported=false for it." in src


# ---- deterministic audit (needs the pydantic-backed DSL) -------------------
class _Skipped(Exception):
    """Raised when pytest is unavailable; the __main__ runner reports it as SKIP."""


def _module_or_skip():
    try:
        from app.dsl.ast import BOOL, PolicyModule, SymbolDecl
    except Exception:                                   # pydantic / backend deps not installed
        try:
            import pytest
        except ImportError:
            raise _Skipped("pydantic-backed DSL not installed") from None
        pytest.skip("pydantic-backed DSL not installed")
    ids = ("has_after_dark", "may_camp", "must_camp", "must_not_camp")
    return PolicyModule(
        module_id="audit",
        declarations=tuple(SymbolDecl(symbol_id=s, name=s, sort=BOOL, description=s) for s in ids),
        rules=())


def test_audit_rejects_ban_literals_for_permission_questions():
    m = _module_or_skip()
    ref = lambda s: {"op": "ref", "symbol_id": s}          # noqa: E731
    cands = ["may_camp", "must_camp", "must_not_camp"]
    for concl in (ref("must_not_camp"), {"op": "not", "arg": ref("must_not_camp")}):
        ok, why = ab._deterministic_semantic_audit("Can we camp after dark?", concl, cands, m)
        assert not ok and "ban literal" in why, (concl, why)
    ok, _ = ab._deterministic_semantic_audit("Can we camp after dark?", ref("may_camp"), cands, m)
    assert ok


def test_audit_still_accepts_ban_literals_for_non_permission_questions():
    m = _module_or_skip()
    ref = lambda s: {"op": "ref", "symbol_id": s}          # noqa: E731
    ok, _ = ab._deterministic_semantic_audit(
        "Is camping after dark prohibited?", ref("must_not_camp"), ["must_not_camp"], m)
    assert ok

# ---- identity robustness ---------------------------------------------------
def test_slug_ignores_orthographic_punctuation_but_preserves_meaning_bearing_chars():
    base = rr.slug_label("file the return")
    assert rr.slug_label("file the return.") == base
    assert rr.slug_label("file-the-return") == base
    assert rr.slug_label("file (the) return") == base
    assert rr.slug_label("tenant's application") == rr.slug_label("tenant’s application")

    ge = rr.slug_label("age >= 18")
    gt = rr.slug_label("age > 18")
    assert ge != gt
    assert ge.startswith("age_18_") and gt.startswith("age_18_")
    assert rr.slug_label("age>=18") == ge


def test_explicit_symbol_ids_with_duplicate_display_names_are_disambiguated():
    atoms = [
        {
            "condition": {"label": "online", "polarity": "positive"},
            "action": {"label": "apply", "modality": "may", "symbol_id": "may_apply_online"},
            "relation": "enables",
        },
        {
            "condition": {"label": "by post", "polarity": "positive"},
            "action": {"label": "apply", "modality": "may", "symbol_id": "may_apply_by_post"},
            "relation": "enables",
        },
    ]
    env = _compose(atoms)
    names = [d["name"].casefold().strip() for d in env["declarations"]]
    assert len(names) == len(set(names))

    # This is the failure mode the fuzzer exposed: the composed envelope must
    # survive the same name-uniqueness check used by validate_module.
    from app.llm.schemas import PolicyUnitEnvelope
    from app.dsl.ast import PolicyModule
    from app.dsl.typecheck import validate_module
    unit = PolicyUnitEnvelope(**env)
    module = PolicyModule(module_id="duplicate-display-regression",
                          declarations=tuple(unit.declarations), rules=tuple(unit.rules))
    validate_module(module)


def test_explicit_action_identity_links_different_symbol_stems_without_fuzzy_guessing():
    atoms = [
        {
            "condition": {"label": "direct channel", "polarity": "positive"},
            "action": {
                "label": "apply directly", "modality": "must_not",
                "symbol_id": "must_not_apply_directly", "action_id": "apply",
            },
            "relation": "enables",
        },
        {
            "condition": {"label": "eligible", "polarity": "positive"},
            "action": {
                "label": "apply", "modality": "may",
                "symbol_id": "may_apply", "action_id": "apply",
            },
            "relation": "enables",
        },
    ]
    env = _compose(atoms)
    by_id = {d["symbol_id"]: d for d in env["declarations"] if d["kind"] == "symbol"}
    assert by_id["must_not_apply_directly"]["action_id"] == "apply"
    assert by_id["may_apply"]["action_id"] == "apply"
    assert by_id["must_apply"]["action_id"] == "apply"

    from app.llm.schemas import PolicyUnitEnvelope
    from app.dsl.ast import Expr, PolicyModule, Rule
    from app.dsl.deontic import build_deontic_axiom_rules
    unit = PolicyUnitEnvelope(**env)
    module = PolicyModule(module_id="semantic-action-id-regression",
                          declarations=tuple(unit.declarations), rules=tuple(unit.rules))
    axioms = build_deontic_axiom_rules(module, rule_cls=Rule, expr_cls=Expr)
    assert any(
        ax.assertion.op.value == "implies"
        and ax.assertion.antecedent.symbol_id == "must_not_apply_directly"
        and ax.assertion.consequent.op.value == "not"
        and ax.assertion.consequent.arg.symbol_id == "may_apply"
        for ax in axioms
    )


def test_tree_composer_closure_is_end_to_end_and_carries_action_metadata():
    from app.policy_builder.discourse import process_text, trees_to_llm_jobs

    text = "No philosopher will live forever."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    answers = {
        "s0_0": {
            "kind": "mixed",
            "condition": {"label": "is a philosopher", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "will live forever", "modality": "must_not", "symbol_id": None, "group": None},
            "relation": "prohibits", "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = rr.compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-tree-close", document_id="d", span_id="s",
    )
    by = {d["symbol_id"]: d for d in env["declarations"] if d["kind"] == "symbol"}
    for sid, modality in (
        ("may_will_live_forever", "may"),
        ("must_will_live_forever", "must"),
        ("must_not_will_live_forever", "must_not"),
    ):
        assert sid in by
        assert (by[sid].get("action_id"), by[sid].get("modality")) == ("will_live_forever", modality)

if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    skipped = 0
    for t in tests:
        try:
            t()
        except _Skipped as why:
            skipped += 1
            print("SKIP", t.__name__, f"({why})")
        else:
            print("ok  ", t.__name__)
    print(f"{len(tests) - skipped} passed, {skipped} skipped")

