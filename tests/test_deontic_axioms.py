"""Tests for the deontic exclusion axioms (audit finding #2) in arc_bench.py.

The real classes need pydantic + Z3, so this uses injected stubs and a
truth-table replica of verify_claim's three queries (exact for Boolean rules).

Run:  python bench/test_deontic_axioms.py      (or: pytest bench/test_deontic_axioms.py)
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path
from types import SimpleNamespace as NS

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "backend"))
sys.path.insert(0, str(_REPO / "bench"))
import arc_bench as ab  # noqa: E402
from app.dsl import deontic as _deontic  # noqa: E402
ab._deontic_split = _deontic.deontic_split
ab.with_deontic_axioms = _deontic.with_deontic_axioms
ab.build_deontic_axiom_rules = _deontic.build_deontic_axiom_rules
ab._DEONTIC_AXIOM_PREFIX = _deontic.DEONTIC_AXIOM_PREFIX


# ---- minimal stand-ins for app.dsl.ast ------------------------------------
class Op:
    def __init__(s, v): s.value = v


class E:
    def __init__(s, op, symbol_id=None, arg=None, antecedent=None, consequent=None, args=(), bool_value=None):
        s.op = Op(op); s.symbol_id = symbol_id; s.arg = arg; s.left = None; s.right = None
        s.antecedent = antecedent; s.consequent = consequent; s.args = tuple(args); s.bool_value = bool_value

    @classmethod
    def model_validate(cls, d):
        o = d["op"]
        if o == "ref": return cls("ref", symbol_id=d["symbol_id"])
        if o == "not": return cls("not", arg=cls.model_validate(d["arg"]))
        if o == "implies":
            return cls("implies", antecedent=cls.model_validate(d["antecedent"]),
                       consequent=cls.model_validate(d["consequent"]))
        raise ValueError(o)


def ref(x): return E("ref", symbol_id=x)
def NOT(a): return E("not", arg=a)
def IMP(a, b): return E("implies", antecedent=a, consequent=b)
def AND(*a): return E("and", args=a)
def B(v): return E("bool", bool_value=v)


def Rule(rule_id, name="", assertion=None, guard=None, exceptions=()):
    return NS(rule_id=rule_id, name=name or rule_id, assertion=assertion, guard=guard,
              exceptions=tuple(exceptions), provenance=())


class Mod:
    def __init__(self, decls, rules):
        self.declarations, self.rules = tuple(decls), tuple(rules)

    def model_copy(self, update):
        return Mod(update.get("declarations", self.declarations), update.get("rules", self.rules))


def sym(sid, kind="Bool"):
    return NS(symbol_id=sid, sort=NS(kind=kind))


def mod(rules, *ids, kind="Bool"):
    return Mod([sym(i, kind) for i in ids], rules)


def augment(m):
    return ab.with_deontic_axioms(m, rule_cls=Rule, expr_cls=E)


# ---- truth-table replica of verify_claim (Boolean fragment) -----------------
def _ev(e, a):
    o = e.op.value
    if o == "ref": return a[e.symbol_id]
    if o == "bool": return e.bool_value
    if o == "not": return not _ev(e.arg, a)
    if o == "and": return all(_ev(x, a) for x in e.args)
    if o == "implies": return (not _ev(e.antecedent, a)) or _ev(e.consequent, a)
    raise ValueError(o)


def verify(m, premise, concl):
    S = set(ab._collect_symbol_ids(premise)) | set(ab._collect_symbol_ids(concl))
    for r in m.rules: S |= ab._collect_symbol_ids(r.assertion)
    S = sorted(S)
    models = []
    for bits in itertools.product([False, True], repeat=len(S)):
        a = dict(zip(S, bits))
        if all(_ev(r.assertion, a) for r in m.rules): models.append(a)
    mp = [a for a in models if _ev(premise, a)]
    if not mp: return "IMPOSSIBLE_PREMISES"
    if not any(_ev(concl, a) for a in mp): return "INVALID"
    if all(_ev(concl, a) for a in mp): return "VALID"
    return "SATISFIABLE_BUT_NOT_ENTAILED"


# ---- the bug, and the fix ---------------------------------------------------
def _ban_and_permission():
    return mod([Rule("r1", assertion=IMP(ref("is_a"), ref("must_not_apply"))),
                Rule("r2", assertion=IMP(ref("is_b"), ref("may_apply")))],
               "is_a", "is_b", "must_not_apply", "may_apply")


def test_bug_reproduced_without_axioms():
    m = _ban_and_permission()
    # ban and permission both fire; the un-augmented model still says VALID -> "yes"
    assert verify(m, AND(ref("is_a"), ref("is_b")), ref("may_apply")) == "VALID"


def test_conflicting_ban_and_permission_now_abstains():
    m, ids = augment(_ban_and_permission())
    assert ids == ["deontic_axiom_apply_ban_excludes_may"]
    assert verify(m, AND(ref("is_a"), ref("is_b")), ref("may_apply")) == "IMPOSSIBLE_PREMISES"


def test_triggered_ban_makes_permission_invalid_instead_of_unresolved():
    base = mod([Rule("r1", assertion=IMP(ref("is_a"), ref("must_not_apply")))],
               "is_a", "must_not_apply", "may_apply")
    assert verify(base, ref("is_a"), ref("may_apply")) == "SATISFIABLE_BUT_NOT_ENTAILED"
    m, _ = augment(base)
    assert verify(m, ref("is_a"), ref("may_apply")) == "INVALID"


def test_no_new_yes_from_axioms():
    """Exclusion-only: a permission that was not VALID before is never VALID after
    (must_X -> may_X is deliberately NOT added)."""
    base = mod([Rule("r1", assertion=IMP(ref("is_a"), ref("must_register")))],
               "is_a", "must_register", "may_register", "must_not_register")
    m, _ = augment(base)
    assert verify(base, ref("is_a"), ref("may_register")) == "SATISFIABLE_BUT_NOT_ENTAILED"
    assert verify(m, ref("is_a"), ref("may_register")) == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_ban_excludes_obligation():
    base = mod([Rule("r1", assertion=IMP(ref("is_a"), ref("must_not_pay"))),
                Rule("r2", assertion=IMP(ref("is_b"), ref("must_pay")))],
               "is_a", "is_b", "must_not_pay", "must_pay")
    m, ids = augment(base)
    assert ids == ["deontic_axiom_pay_ban_excludes_must"]
    assert verify(m, AND(ref("is_a"), ref("is_b")), ref("must_pay")) == "IMPOSSIBLE_PREMISES"


def test_no_conflict_no_change():
    """Non-overlapping conditions: verdicts identical with and without axioms."""
    base = mod([Rule("r1", assertion=IMP(ref("is_a"), ref("must_not_apply"))),
                Rule("r2", assertion=IMP(ref("is_b"), ref("may_apply")))],
               "is_a", "is_b", "must_not_apply", "may_apply")
    m, _ = augment(base)
    for prem, concl in [(ref("is_b"), ref("may_apply")), (ref("is_a"), ref("must_not_apply")),
                        (B(True), ref("may_apply"))]:
        assert verify(base, prem, concl) == verify(m, prem, concl) or (
            # the only permitted difference: an unresolved answer becomes decided
            verify(base, prem, concl) == "SATISFIABLE_BUT_NOT_ENTAILED")


# ---- what gets paired --------------------------------------------------------
def test_nothing_to_add_returns_same_object():
    base = mod([Rule("r1", assertion=IMP(ref("a"), ref("may_apply")))], "a", "may_apply")
    m, ids = augment(base)
    assert m is base and ids == []


def test_only_exact_stems_pair():
    base = mod([], "may_apply_to_court", "must_not_apply")
    assert augment(base)[1] == []          # documented scope limit


def test_prefix_classification_edge_cases():
    assert ab._deontic_split("must_not_be_x") == ("must_not", "be_x")
    assert ab._deontic_split("must_be_x") == ("must", "be_x")
    assert ab._deontic_split("must_notify_x") == ("must", "notify_x")   # not a ban
    assert ab._deontic_split("may_") is None and ab._deontic_split("is_a_thing") is None
    base = mod([], "must_notify_x", "may_notify_x")
    assert augment(base)[1] == []          # must_notify_x is not a ban of may_notify_x's stem
    base = mod([], "must_not_be_x", "must_be_x")
    assert augment(base)[1] == ["deontic_axiom_be_x_ban_excludes_must"]


def test_non_bool_symbols_skipped():
    base = mod([], "must_not_x", "may_x", kind="Int")
    assert augment(base)[1] == []


def test_rule_id_collision_is_avoided():
    clash = Rule("deontic_axiom_apply_ban_excludes_may", assertion=IMP(ref("a"), ref("may_apply")))
    base = mod([clash], "a", "must_not_apply", "may_apply")
    m, ids = augment(base)
    assert ids == ["deontic_axiom_apply_ban_excludes_may_"]
    assert len({r.rule_id for r in m.rules}) == len(m.rules)


# ---- the design invariant that makes this verification-only -----------------
def test_axioms_must_not_reach_sink_inference():
    base = _ban_and_permission()
    assert ab.infer_outcome_symbols(base) == ["must_not_apply", "may_apply"]
    m, _ = augment(base)
    sinks = ab.infer_outcome_symbols(m)
    assert "must_not_apply" not in sinks     # would delete the ban from the candidates
    # ...which is exactly why main() keeps `module` and `verify_module` separate.


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
