"""Tests for the fragmented-conjunction sensitivity gate (audit finding #3).

Stubs + a truth-table replica of verify_claim stand in for pydantic/Z3.
Run:  python bench/test_fragmentation_gate.py      (or: pytest ...)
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
from test_deontic_axioms import E, Mod, NOT, IMP, AND, B, ref, sym, verify  # noqa: E402


class E2(E):
    @classmethod
    def model_validate(cls, d):
        if d["op"] == "and":
            return cls("and", args=[cls.model_validate(x) for x in d["args"]])
        if d["op"] == "bool":
            return cls("bool", bool_value=d["bool_value"])
        return super().model_validate(d)


class R:
    def __init__(self, rule_id, assertion, guard=None, exceptions=()):
        self.rule_id, self.assertion, self.guard, self.exceptions = rule_id, assertion, guard, tuple(exceptions)
        self.name, self.provenance = rule_id, ()

    def model_copy(self, update):
        return R(self.rule_id, update.get("assertion", self.assertion), self.guard, self.exceptions)


def M(rules, *ids):
    return Mod([sym(i) for i in ids], rules)


def frag_module():
    """'You may claim if over 18 AND resident' mis-split into two rules."""
    return M([R("r1", IMP(ref("is_over_18"), ref("may_claim"))),
              R("r2", IMP(ref("is_resident"), ref("may_claim")))],
             "is_over_18", "is_resident", "may_claim")


def gate(m, premise, concl, core=None):
    groups = ab.find_fragmented_sufficiency_groups(m)
    calls = []

    def finding_fn(alt):
        calls.append(1)
        return verify(alt, premise, concl)

    ok, reasons, ids = ab.check_fragmented_conjunction_sensitivity(
        verify_module=m, groups=groups,
        core_rule_ids=[r.rule_id for r in m.rules] if core is None else core,
        expr_cls=E2, finding_fn=finding_fn)
    return ok, reasons, ids, len(calls)


# ---- detection ---------------------------------------------------------------
def test_groups_detected_structurally():
    g = ab.find_fragmented_sufficiency_groups(frag_module())
    assert g == {"may_claim": [("r1", "is_over_18", False), ("r2", "is_resident", False)]}


def test_no_group_cases():
    single = M([R("r1", IMP(ref("a"), ref("may_x")))], "a", "may_x")
    assert ab.find_fragmented_sufficiency_groups(single) == {}
    compound = M([R("r1", IMP(AND(ref("a"), ref("b")), ref("may_x"))),
                  R("r2", IMP(ref("c"), ref("may_x")))], "a", "b", "c", "may_x")
    assert ab.find_fragmented_sufficiency_groups(compound) == {}      # only one single-symbol grant
    same_cond = M([R("r1", IMP(ref("a"), ref("may_x"))), R("r2", IMP(NOT(ref("a")), ref("may_x")))],
                  "a", "may_x")
    assert ab.find_fragmented_sufficiency_groups(same_cond) == {}      # same symbol, not fragmentation
    necessity = M([R("r1", IMP(NOT(ref("a")), NOT(ref("may_x")))), R("r2", IMP(NOT(ref("b")), NOT(ref("may_x"))))],
                  "a", "b", "may_x")
    assert ab.find_fragmented_sufficiency_groups(necessity) == {}      # necessity shape excluded


def test_negated_condition_captured():
    m = M([R("r1", IMP(NOT(ref("is_minor")), ref("may_x"))), R("r2", IMP(ref("is_a"), ref("may_x")))],
          "is_minor", "is_a", "may_x")
    g = ab.find_fragmented_sufficiency_groups(m)["may_x"]
    assert ("r1", "is_minor", True) in g


# ---- the gate ----------------------------------------------------------------
def test_bug_reproduced_without_gate():
    m = frag_module()
    assert verify(m, ref("is_over_18"), ref("may_claim")) == "VALID"      # 'yes' from ONE of two conditions


def test_fragmented_and_with_partial_scenario_abstains():
    ok, reasons, ids, calls = gate(frag_module(), ref("is_over_18"), ref("may_claim"))
    assert not ok and calls == 1 and ids == ("r1", "r2")
    assert "conjunctive reading" in reasons[0]


def test_full_scenario_keeps_the_yes():
    ok, reasons, _, _ = gate(frag_module(), AND(ref("is_over_18"), ref("is_resident")), ref("may_claim"))
    assert ok and reasons == []           # VALID under both readings: recall preserved


def test_genuine_disjunction_with_one_branch_abstains_documented_cost():
    """'over 65 OR disabled' + scenario states only one branch: indistinguishable from
    the mis-fragmented AND, so it abstains. Documented recall cost."""
    m = M([R("r1", IMP(ref("over_65"), ref("may_claim"))), R("r2", IMP(ref("is_disabled"), ref("may_claim")))],
          "over_65", "is_disabled", "may_claim")
    assert verify(m, ref("over_65"), ref("may_claim")) == "VALID"
    assert gate(m, ref("over_65"), ref("may_claim"))[0] is False


def test_core_avoiding_fragments_skips_the_solver_call():
    m = M([R("r1", IMP(ref("a"), ref("may_claim"))), R("r2", IMP(ref("b"), ref("may_claim"))),
           R("r3", IMP(ref("is_x"), ref("must_register")))],
          "a", "b", "may_claim", "is_x", "must_register")
    ok, _, _, calls = gate(m, ref("is_x"), ref("must_register"), core=["r3"])
    assert ok and calls == 0


def test_solver_failure_fails_closed():
    m = frag_module()
    groups = ab.find_fragmented_sufficiency_groups(m)

    def boom(_):
        raise RuntimeError("z3 exploded")

    ok, reasons, _ = ab.check_fragmented_conjunction_sensitivity(
        verify_module=m, groups=groups, core_rule_ids=["r1"], expr_cls=E2, finding_fn=boom)
    assert not ok and "RuntimeError" in reasons[0]
    ok, _, _ = ab.check_fragmented_conjunction_sensitivity(
        verify_module=m, groups=groups, core_rule_ids=["r1"], expr_cls=E2,
        finding_fn=lambda _a: "SOLVER_UNKNOWN")
    assert not ok                               # timeout / unknown is not VALID


def test_rewrite_keeps_rule_id_guard_and_exceptions():
    g, exc = ref("in_scope"), [ref("is_excluded")]
    m = M([R("r1", IMP(ref("a"), ref("may_claim")), guard=g, exceptions=exc),
           R("r2", IMP(ref("b"), ref("may_claim")))], "a", "b", "may_claim", "in_scope", "is_excluded")
    seen = {}

    def spy(alt):
        for r in alt.rules:
            seen[r.rule_id] = r
        return "VALID"

    ab.check_fragmented_conjunction_sensitivity(
        verify_module=m, groups=ab.find_fragmented_sufficiency_groups(m),
        core_rule_ids=["r1"], expr_cls=E2, finding_fn=spy)
    assert seen["r1"].guard is g and seen["r1"].exceptions == tuple(exc)
    assert seen["r1"].assertion.antecedent.op.value == "and"


# ---- the soundness theorem the gate rests on ----------------------------------
def _models(m, syms):
    from test_deontic_axioms import _ev
    out = set()
    for bits in itertools.product([False, True], repeat=len(syms)):
        a = dict(zip(syms, bits))
        if all(_ev(r.assertion, a) for r in m.rules):
            out.add(bits)
    return out


def test_conjunctive_module_is_entailed_by_original_random():
    """Models(M) is a subset of Models(M'): so VALID under M' implies VALID under M.
    Exercised through the real rewrite code on random modules, incl. negated conditions."""
    rng = random.Random(3)
    conds = ["a", "b", "c"]
    for _ in range(300):
        k = rng.randint(2, 3)
        picked = rng.sample(conds, k)
        rules = []
        for i, c in enumerate(picked):
            ant = ref(c) if rng.random() < 0.7 else NOT(ref(c))
            rules.append(R(f"r{i}", IMP(ant, ref("o"))))
        rules.append(R("rx", IMP(ref("o"), ref("d"))))           # downstream rule, must be untouched
        syms = sorted(["a", "b", "c", "o", "d"])
        m = M(rules, *syms)
        captured = {}
        ok, _, _ = ab.check_fragmented_conjunction_sensitivity(
            verify_module=m, groups=ab.find_fragmented_sufficiency_groups(m),
            core_rule_ids=[r.rule_id for r in rules], expr_cls=E2,
            finding_fn=lambda alt: captured.setdefault("alt", alt) and "VALID")
        assert _models(m, syms) <= _models(captured["alt"], syms)
        assert [r.rule_id for r in captured["alt"].rules] == [r.rule_id for r in rules]
        assert captured["alt"].rules[-1].assertion is rules[-1].assertion


def test_only_load_bearing_fragment_group_is_returned_and_rewritten():
    m = M([
        R("r1", IMP(ref("a"), ref("may_x"))),
        R("r2", IMP(ref("b"), ref("may_x"))),
        R("r3", IMP(ref("c"), ref("may_y"))),
        R("r4", IMP(ref("d"), ref("may_y"))),
    ], "a", "b", "c", "d", "may_x", "may_y")
    seen = {}

    def spy(alt):
        seen.update({r.rule_id: r for r in alt.rules})
        return "SATISFIABLE_BUT_NOT_ENTAILED"

    ok, reasons, ids = ab.check_fragmented_conjunction_sensitivity(
        verify_module=m, groups=ab.find_fragmented_sufficiency_groups(m),
        core_rule_ids=["r1"], expr_cls=E2, finding_fn=spy)
    assert not ok
    assert ids == ("r1", "r2")
    assert seen["r1"].assertion.antecedent.op.value == "and"
    assert seen["r2"].assertion.antecedent.op.value == "and"
    assert seen["r3"].assertion.antecedent.op.value == "ref"
    assert seen["r4"].assertion.antecedent.op.value == "ref"
    assert reasons


def test_fragmentation_abstain_is_a_real_strict_gate():
    force, reasons = ab._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
        fragmentation_abstain=True,
    )
    assert force is True
    assert "load-bearing fragmented-sufficiency ambiguity" in reasons


def test_fragmentation_refine_targets_are_policy_local():
    targets = ab.identify_fragmentation_refine_targets(
        ["r1", "r2"], ["may_x changes under conjunctive reading"]
    )
    assert [t["rule_id"] for t in targets] == ["r1", "r2"]
    assert all(t["target_type"] == "rule" for t in targets)
    assert all("AND versus OR" in t["reason"] for t in targets)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
