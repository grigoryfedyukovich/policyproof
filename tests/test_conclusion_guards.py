"""Regression tests for the Phase-2b conclusion guards in arc_bench.py:
_is_tautology_true (semantic) and _compile_conclusion_atoms (fail-closed).

Run:  python bench/test_conclusion_guards.py      (or: pytest bench/test_conclusion_guards.py)
"""
from __future__ import annotations

import itertools
import random
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "backend"))
sys.path.insert(0, str(_REPO / "bench"))
import arc_bench as ab  # noqa: E402


def ref(s): return {"op": "ref", "symbol_id": s}
def NOT(a): return {"op": "not", "arg": a}
def AND(*a): return {"op": "and", "args": list(a)}
def OR(*a): return {"op": "or", "args": list(a)}
def IMP(a, c): return {"op": "implies", "antecedent": a, "consequent": c}
def B(v): return {"op": "bool", "bool_value": v}
def GT(l, r): return {"op": "gt", "left": l, "right": r}
def INT(n): return {"op": "int", "int_value": n}

a, b = ref("a"), ref("b")

# ---- tautologies: all must be caught -------------------------------------
TAUTOLOGIES = {
    "true": B(True),
    "implies(a,true)": IMP(a, B(True)),
    "or(a,true)": OR(a, B(True)),
    "not(false)": NOT(B(False)),
    # the previously missed shapes
    "or(a,not a)": OR(a, NOT(a)),
    "implies(a,a)": IMP(a, a),
    "and(true,true)": AND(B(True), B(True)),
    "not(not(true))": NOT(NOT(B(True))),
    "not(and(a,not a))": NOT(AND(a, NOT(a))),
    "implies(false,a)": IMP(B(False), a),
    "implies(and(a,b),a)": IMP(AND(a, b), a),
    "or(a,b,not a)": OR(a, b, NOT(a)),
    "or(gt(x,5),not gt(x,5))  (opaque atom)": OR(GT(ref("x"), INT(5)), NOT(GT(ref("x"), INT(5)))),
    "and()": AND(),
}
# ---- non-tautologies: must NOT be flagged (false abstains cost recall) -----
CONTINGENT = {
    "ref": a,
    "not ref": NOT(a),
    "or(a,b)": OR(a, b),
    "and(a,not a)": AND(a, NOT(a)),          # contradiction, not tautology
    "false": B(False),
    "implies(a,b)": IMP(a, b),
    "or()": OR(),
    "or(may_x, not must_not_x)": OR(ref("may_x"), NOT(ref("must_not_x"))),
    "gt(x,5)": GT(ref("x"), INT(5)),
}


def test_tautology_detector():
    for name, e in TAUTOLOGIES.items():
        assert ab._is_tautology_true(e), f"missed tautology: {name}"
    for name, e in CONTINGENT.items():
        assert not ab._is_tautology_true(e), f"false alarm: {name}"


def test_tautology_detector_matches_sympy():
    try:
        from sympy import And, Not, Or, Implies, symbols, true, false
        from sympy.logic.inference import satisfiable
    except ImportError:  # optional independent oracle
        return
    rng = random.Random(11)
    names = ["a", "b", "c", "d"]
    syms = {n: symbols(n) for n in names}

    def gen(d=0):
        if d > 2 or rng.random() < 0.35:
            n = rng.choice(names)
            return (ref(n), syms[n]) if rng.random() < 0.7 else (NOT(ref(n)), Not(syms[n]))
        k = rng.choice(["and", "or", "implies", "not"])
        if k == "not":
            e, s = gen(d + 1); return NOT(e), Not(s)
        (e1, s1), (e2, s2) = gen(d + 1), gen(d + 1)
        if k == "implies": return IMP(e1, e2), Implies(s1, s2)
        return (AND(e1, e2), And(s1, s2)) if k == "and" else (OR(e1, e2), Or(s1, s2))

    n_taut = 0
    for _ in range(3000):
        e, s = gen()
        oracle = not satisfiable(Not(s))          # valid iff ¬s is UNSAT
        n_taut += oracle
        assert ab._is_tautology_true(e) == oracle, f"disagrees with sympy on {e}"
    assert n_taut > 50, "generator produced too few tautologies to be meaningful"


def test_pydantic_expr_path():
    """main() passes pydantic Expr objects, not dicts."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    try:
        from app.dsl.ast import Expr
    except Exception:  # pydantic/backend deps not installed here
        return
    e = Expr.model_validate(OR(ref("may_x"), NOT(ref("may_x"))))
    assert ab._is_tautology_true(e)
    assert not ab._is_tautology_true(Expr.model_validate(OR(ref("may_x"), ref("may_y"))))


def test_too_many_atoms_falls_back_to_structural():
    wide = OR(*[ref(f"s{i}") for i in range(20)], B(True))
    assert ab._is_tautology_true(wide)                       # legacy shape still caught
    assert not ab._is_tautology_true(OR(*[ref(f"s{i}") for i in range(20)]))


# ---- conclusion compiler ---------------------------------------------------
CANDS = ["may_claim", "must_not_claim", "must_register"]
ABSTAIN = ({"op": "bool", "bool_value": False}, False)


def _compile(sel, q="Can I claim?"):
    c, matched, dropped = ab._compile_conclusion_atoms(
        sel, outcome_candidates=CANDS, question_text=q)
    return c, matched, dropped


def test_compiler_rejects_dual_polarity():
    c, m, d = _compile([{"symbol_id": "may_claim", "polarity": "positive"},
                        {"symbol_id": "may_claim", "polarity": "negative"}])
    assert (c, m) == ABSTAIN
    assert any("may_claim" in x for x in d)


def test_compiler_rejects_negative_may():
    c, m, d = _compile([{"symbol_id": "may_claim", "polarity": "negative"}])
    assert (c, m) == ABSTAIN and d


def test_compiler_dual_polarity_on_must_not_also_rejected():
    c, m, d = _compile([{"symbol_id": "must_not_claim", "polarity": "positive"},
                        {"symbol_id": "must_not_claim", "polarity": "negative"}],
                       q="Is the claim banned?")   # non-permission q: ban literal is fine
    assert (c, m) == ABSTAIN


def test_compiler_one_bad_pick_poisons_selection():
    c, m, d = _compile(["must_register",
                        {"symbol_id": "may_claim", "polarity": "negative"}])
    assert (c, m) == ABSTAIN


def test_compiler_valid_shapes_unchanged():
    assert _compile(["may_claim"])[:2] == (ref("may_claim"), True)
    # Ban literals are valid on a NON-permission question ("is it banned?") ...
    q = "Is the claim banned?"
    assert _compile(["must_not_claim"], q=q)[:2] == (ref("must_not_claim"), True)
    assert _compile([{"symbol_id": "must_not_claim", "polarity": "negative"}], q=q)[:2] == (
        NOT(ref("must_not_claim")), True)
    c, m, dropped = _compile(["may_claim", "must_register"])
    assert (c, m) == ({"op": "bool", "bool_value": False}, False)
    assert any("multiple distinct outcome candidates" in item for item in dropped)
    assert _compile([])[:2] == ABSTAIN
    # unknown ids are still just dropped, with no reject marker
    c, m, d = _compile(["may_claim", "made_up"])
    assert (c, m) == (ref("may_claim"), True) and d == ["made_up"]


def test_compiler_rejects_ban_literal_on_permission_question():
    """"Can I claim?" asks may_claim.  A ban literal -- bare (asserts the ban) or
    negated ("no ban applies", which is not "permitted") -- is a different
    proposition: fail closed, never rewrite, and point at the right symbol."""
    for pick in ("must_not_claim", {"symbol_id": "must_not_claim", "polarity": "negative"},
                 {"symbol_id": "must_not_claim", "polarity": "positive"}):
        c, m, d = _compile([pick])
        assert (c, m) == ABSTAIN, pick
        assert any("must_not_claim" in x and "may_claim" in x for x in d), d


def test_compiler_ban_rejection_covers_permission_phrasings_the_old_regex_missed():
    for q in ("Can we claim?", "Can a tenant claim?", "Am I entitled to claim?",
              "Is claiming permitted?", "Under what circumstances can I claim?"):
        assert _compile(["must_not_claim"], q=q)[:2] == ABSTAIN, q


def test_compiler_permission_kind_alone_triggers_rejection():
    c, m, d = ab._compile_conclusion_atoms(
        ["must_not_claim"], outcome_candidates=CANDS, question_kind="YES_NO_PERMISSION",
        question_text="Claiming -- what applies?")
    assert (c, m) == ABSTAIN and d


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
