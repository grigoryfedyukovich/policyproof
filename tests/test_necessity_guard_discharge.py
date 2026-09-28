"""Tests for the "necessary-guard discharge" feature in bench/arc_bench.py
(_necessity_components / collect_necessary_guards_for_conclusion /
discharge_necessary_guards_with_scenario).

This feature exists to catch a specific soundness gap: the primary
verification check (Rules ∧ Scenario ⊨ Conclusion, i.e. F ∧ ¬C is UNSAT)
can come back VALID even when an over-strong "enables" rule skips a
required precondition, so long as a *separate* necessity rule (C → G)
exists for that same precondition. Example: if a formalizer mistakenly
writes "having $3 alone lets you buy beer" (m → b) instead of the correct
"(21-or-over AND $3) lets you buy beer" ((a ∧ m) → b), and a *correct*
necessity rule "buying requires being 21+" (b → a) is also present, then
Rules ∧ {m} already entails b, and b → a then looks like it also entails
a -- even though the scenario never said anything about age. Guard
discharge re-checks each such necessary guard against the scenario ALONE
(with the C→G rules removed), so a is required to be independently
provable, not just chained through the disputed conclusion.

The worked "beer" example below is the canonical illustration for this
feature (given verbatim by the person who requested these tests):

    a = at least 21 years old       m = at least $3
    b = can buy the beer            c = the beer costs $3 (irrelevant)

    Necessity  (buying requires both):        b → (a ∧ m)
    Sufficiency (assumed to also hold):        (a ∧ m) → b

    CNF: (¬b∨a) ∧ (¬b∨m) ∧ (¬a∨¬m∨b)

    Given only "m" (c is irrelevant once m is given, and is omitted here):
      F ∧ b   is SAT  (a=T, m=T, b=T)   -- buying is POSSIBLE
      F ∧ ¬b  is SAT  (a=F, m=T, b=F)   -- buying is NOT entailed ("must" fails)

    So the correct finding for "must I be able to buy the beer?" is
    SATISFIABLE_BUT_NOT_ENTAILED (abstain), not VALID -- with the full,
    correct encoding, the PRIMARY check alone already gets this right and
    guard discharge is never even reached (see
    test_beer_full_encoding_is_satisfiable_but_not_entailed below). Guard
    discharge is what catches the *broken* variant of this same policy,
    where the sufficiency rule wrongly omits the age requirement (see
    test_discharge_fails_on_broken_over_strong_enables_rule below).

A second, un-narrated bug was found and fixed while integrating this
feature: an earlier draft of _necessity_components also tried to
recognize a *direct*, non-negated implies(ref(C), ref(G)) as a necessity
relation ("Shape 2"). That shape is indistinguishable from an entirely
ordinary sufficiency/obligation rule that happens to use the conclusion
symbol as its antecedent for an unrelated reason (e.g. "may_vote IMPLIES
must_be_recorded" -- a downstream consequence of having permission, not a
prerequisite for it). Confirmed live: that detector misfired on exactly
this pattern and wrongly forced an abstain on an otherwise-sound VALID
answer. It has been removed; only the unambiguous double-negated shape
that necessity_implies() actually produces is recognized. See
test_shape2_regression_downstream_corollary_is_not_misdetected below.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from app.dsl.ast import BOOL, Claim, Expr, ExprOp, PolicyModule, Rule, SymbolDecl
from app.verifier.models import Finding
from app.verifier.verification import verify_claim

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


# ---------------------------------------------------------------------------
# Expr-building helpers
# ---------------------------------------------------------------------------


def _necessity(guard_id: str, outcome_id: str) -> Expr:
    """implies(not(guard), not(outcome)) -- the exact shape necessity_implies()
    produces for "guard is necessary for outcome" (equivalently outcome → guard).
    """
    return Expr(
        op=ExprOp.IMPLIES,
        antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref(guard_id)),
        consequent=Expr(op=ExprOp.NOT, arg=Expr.ref(outcome_id)),
    )


def _direct_implies(antecedent_id: str, consequent_id: str) -> Expr:
    """A plain implies(ref(P), ref(Q)) -- the shape an ordinary sufficiency or
    obligation rule compiles to. Also the shape the removed "Shape 2"
    detector used to (wrongly) treat as necessity.
    """
    return Expr(op=ExprOp.IMPLIES, antecedent=Expr.ref(antecedent_id), consequent=Expr.ref(consequent_id))


def _beer_symbols() -> tuple[SymbolDecl, ...]:
    return (
        SymbolDecl(symbol_id="a", name="At least 21", sort=BOOL, description="21 or over"),
        SymbolDecl(symbol_id="m", name="At least $3", sort=BOOL, description="has $3"),
        SymbolDecl(symbol_id="b", name="Can buy beer", sort=BOOL, description="may buy beer"),
    )


def _beer_module_full_encoding() -> PolicyModule:
    """The CORRECT beer policy: b → (a ∧ m), split into the two necessity
    atoms necessity_implies() actually emits (b → a, b → m), plus the
    assumed sufficiency rule (a ∧ m) → b.
    """
    return PolicyModule(
        module_id="beer",
        declarations=_beer_symbols(),
        rules=(
            Rule(rule_id="r-necessity-a", name="buying requires 21+", assertion=_necessity("a", "b")),
            Rule(rule_id="r-necessity-m", name="buying requires $3", assertion=_necessity("m", "b")),
            Rule(
                rule_id="r-sufficiency",
                name="21+ and $3 suffice",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.AND, args=(Expr.ref("a"), Expr.ref("m"))),
                    consequent=Expr.ref("b"),
                ),
            ),
        ),
    )


def _beer_module_broken_over_strong_enables() -> PolicyModule:
    """The BROKEN variant this feature exists to catch: the sufficiency
    rule wrongly says $3 ALONE suffices (m → b), omitting the age
    requirement, while the (correct) necessity rule b → a is still
    present. Rules ∧ {m} then entails b via the broken rule, and b → a
    then looks like it entails a too -- even though the scenario never
    established age.
    """
    return PolicyModule(
        module_id="beer-broken",
        declarations=_beer_symbols(),
        rules=(
            Rule(rule_id="r-necessity-a", name="buying requires 21+", assertion=_necessity("a", "b")),
            Rule(
                rule_id="r-broken-sufficiency",
                name="[BROKEN] $3 alone suffices",
                assertion=_direct_implies("m", "b"),
            ),
        ),
    )


def _beer_claim(premise: Expr) -> Claim:
    return Claim(
        claim_id="beer-claim",
        premise=premise,
        conclusion=Expr.ref("b"),
        source_text="Can I buy the beer?",
    )


# ---------------------------------------------------------------------------
# Pure verifier-level beer example: the full, correct encoding
# ---------------------------------------------------------------------------


def test_beer_full_encoding_is_satisfiable_but_not_entailed() -> None:
    """With the full, correct encoding and only "m" as a fact, the primary
    check alone already gets this right: buying is possible but not
    entailed. Guard discharge is never reached for this module.
    """
    module = _beer_module_full_encoding()
    claim = _beer_claim(premise=Expr.ref("m"))
    result = verify_claim(module, claim)
    assert result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED


def test_beer_full_encoding_witnesses_match_worked_example() -> None:
    """F ∧ b is satisfied by a=T, m=T, b=T ("can buy" is possible);
    F ∧ ¬b is satisfied by a=F, m=T, b=F ("must buy" is not entailed) --
    exactly the two witnesses given in the worked example.
    """
    module = _beer_module_full_encoding()
    claim = _beer_claim(premise=Expr.ref("m"))
    result = verify_claim(module, claim)
    assert dict(result.evidence.supports_conclusion) == {"a": True, "m": True, "b": True}
    assert dict(result.evidence.refutes_conclusion) == {"a": False, "m": True, "b": False}


# ---------------------------------------------------------------------------
# collect_necessary_guards_for_conclusion
# ---------------------------------------------------------------------------


def test_collect_necessary_guards_finds_both_beer_guards(arc) -> None:
    module = _beer_module_full_encoding()
    pairs = arc.collect_necessary_guards_for_conclusion(module, Expr.ref("b"))
    guard_ids = sorted(arc._guard_label(g) for g, _rid in pairs)
    assert guard_ids == ["a", "m"]


def test_collect_necessary_guards_ignores_the_sufficiency_rule(arc) -> None:
    """(a ∧ m) → b is sufficiency, not necessity -- it must not be reported
    as a guard (and its compound antecedent wouldn't match anyway)."""
    module = _beer_module_full_encoding()
    pairs = arc.collect_necessary_guards_for_conclusion(module, Expr.ref("b"))
    rule_ids = {rid for _g, rid in pairs}
    assert "r-sufficiency" not in rule_ids


# ---------------------------------------------------------------------------
# discharge_necessary_guards_with_scenario -- the beer soundness gate
# ---------------------------------------------------------------------------


def test_discharge_fails_on_broken_over_strong_enables_rule(arc) -> None:
    """The motivating bug: a broken "$3 alone suffices" rule makes the
    primary check VALID, but the necessary guard "21+" is not established
    by the scenario alone -- discharge must fail and name the guard.
    """
    module = _beer_module_broken_over_strong_enables()
    premise = Expr.ref("m")
    claim = _beer_claim(premise=premise)
    result = verify_claim(module, claim)
    assert result.finding == Finding.VALID  # the broken primary check is fooled

    guards_ok, guard_failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=claim.conclusion,
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5_000,
    )
    assert guards_ok is False
    assert any("a" in failure for failure in guard_failures)


def test_discharge_succeeds_when_scenario_independently_establishes_guards(arc) -> None:
    """Same broken module, but the scenario states BOTH facts directly
    (age is independently established, not derived through b) -- discharge
    must not block a case where the guard genuinely holds.
    """
    module = _beer_module_broken_over_strong_enables()
    premise = Expr(op=ExprOp.AND, args=(Expr.ref("a"), Expr.ref("m")))
    claim = _beer_claim(premise=premise)
    result = verify_claim(module, claim)
    assert result.finding == Finding.VALID

    guards_ok, guard_failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=claim.conclusion,
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5_000,
    )
    assert guards_ok is True
    assert guard_failures == []


def test_discharge_is_a_no_op_when_no_necessity_rules_govern_the_conclusion(arc) -> None:
    module = PolicyModule(
        module_id="plain",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description=""),
            SymbolDecl(symbol_id="q", name="Q", sort=BOOL, description=""),
        ),
        rules=(Rule(rule_id="r1", name="p implies q", assertion=_direct_implies("p", "q")),),
    )
    guards_ok, guard_failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=Expr.ref("p"),
        conclusion_expr=Expr.ref("q"),
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5_000,
    )
    assert (guards_ok, guard_failures) == (True, [])


# ---------------------------------------------------------------------------
# _necessity_components -- the fixed detector
# ---------------------------------------------------------------------------


def test_necessity_components_recognizes_double_negated_shape(arc) -> None:
    assertion = _necessity("a", "b")
    assert arc._necessity_components(assertion) == (Expr.ref("a"), Expr.ref("b"))


def test_necessity_components_does_not_recognize_direct_implication(arc) -> None:
    """Regression test for the removed "Shape 2": a plain implies(ref(P),
    ref(Q)) -- indistinguishable from an ordinary sufficiency/obligation
    rule -- must NOT be treated as necessity.
    """
    assertion = _direct_implies("b", "a")
    assert arc._necessity_components(assertion) is None


def test_necessity_components_returns_none_for_compound_consequent(arc) -> None:
    assertion = Expr(
        op=ExprOp.IMPLIES,
        antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("a")),
        consequent=Expr(op=ExprOp.AND, args=(Expr.ref("b"), Expr.ref("c"))),
    )
    assert arc._necessity_components(assertion) is None


def test_necessity_components_returns_none_for_non_implies(arc) -> None:
    assert arc._necessity_components(Expr.ref("b")) is None


# ---------------------------------------------------------------------------
# Regression: the shape-2 false-positive bug that was found and fixed
# ---------------------------------------------------------------------------


def test_shape2_regression_downstream_corollary_is_not_misdetected(arc) -> None:
    """"may_vote IMPLIES must_be_recorded" is an ordinary downstream
    consequence of having voting permission, not a prerequisite for it.
    Confirmed live before the fix: the removed direct-implication detector
    misidentified this as "must_be_recorded is a necessary guard for
    may_vote", and discharge then wrongly forced an abstain on an
    otherwise sound VALID answer. After the fix, no guard is detected and
    discharge is a clean no-op.
    """
    module = PolicyModule(
        module_id="vote",
        declarations=(
            SymbolDecl(symbol_id="is_registered", name="Registered", sort=BOOL, description=""),
            SymbolDecl(symbol_id="may_vote", name="May vote", sort=BOOL, description=""),
            SymbolDecl(symbol_id="must_be_recorded", name="Must be recorded", sort=BOOL, description=""),
        ),
        rules=(
            Rule(
                rule_id="r-grant",
                name="registration grants voting",
                assertion=_direct_implies("is_registered", "may_vote"),
            ),
            Rule(
                rule_id="r-corollary",
                name="voting implies roll record",
                assertion=_direct_implies("may_vote", "must_be_recorded"),
            ),
        ),
    )
    premise = Expr.ref("is_registered")
    claim = Claim(
        claim_id="vote-claim",
        premise=premise,
        conclusion=Expr.ref("may_vote"),
        source_text="May I vote?",
    )
    result = verify_claim(module, claim)
    assert result.finding == Finding.VALID

    pairs = arc.collect_necessary_guards_for_conclusion(module, claim.conclusion)
    assert pairs == []

    guards_ok, guard_failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=claim.conclusion,
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5_000,
    )
    assert (guards_ok, guard_failures) == (True, [])


# ---------------------------------------------------------------------------
# Call-site soundness: fail-closed + dual-side (documented in arc_bench main)
# ---------------------------------------------------------------------------


def test_discharge_inner_exception_counts_as_guard_failure(arc) -> None:
    """Per-guard verify errors are recorded as failures, not success."""
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="a", sort=BOOL, description="a"),
            SymbolDecl(symbol_id="b", name="b", sort=BOOL, description="b"),
        ),
        rules=(
            Rule(
                rule_id="nec",
                name="b requires a",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("a")),
                    consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("b")),
                ),
            ),
        ),
    )

    def boom(**kwargs):
        raise RuntimeError("solver exploded")

    ok, failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=Expr.ref("a"),
        conclusion_expr=Expr.ref("b"),
        group_instantiations=(),
        verify_claim_fn=boom,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=1000,
    )
    assert ok is False
    assert failures and "error" in failures[0]


def test_collect_necessary_guards_for_negated_conclusion(arc) -> None:
    """Dual-side: necessity rules targeting ¬C / must_not sinks are collectable."""
    # ¬G → ¬(¬ban) is not the shape we emit; necessity for a ban sink
    # uses ¬G → ¬must_not_X? Actually necessity_implies emits ¬X→¬Y for
    # "X necessary for Y". For conclusion must_not_X, components are
    # (guard, must_not_X).
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="has_age", name="age", sort=BOOL, description="a"),
            SymbolDecl(
                symbol_id="must_not_buy", name="must not buy", sort=BOOL, description="ban"
            ),
        ),
        rules=(
            Rule(
                rule_id="nec",
                name="ban requires age",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("has_age")),
                    consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("must_not_buy")),
                ),
            ),
        ),
    )
    pairs = arc.collect_necessary_guards_for_conclusion(
        module, Expr.ref("must_not_buy")
    )
    assert len(pairs) == 1
    assert pairs[0][1] == "nec"


def test_discharge_skips_necessity_rule_with_false_guard(arc) -> None:
    """Inapplicable necessity (guard proven false) must not demand its G."""
    # Rules: under H, b requires a. Scenario has ¬H and m, broken enables m→b.
    # Without applicability check, discharge would demand a and abstain.
    # With check, rule is inapplicable → discharge OK.
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="age", sort=BOOL, description="a"),
            SymbolDecl(symbol_id="b", name="buy", sort=BOOL, description="b"),
            SymbolDecl(symbol_id="m", name="money", sort=BOOL, description="m"),
            SymbolDecl(symbol_id="h", name="weekday", sort=BOOL, description="h"),
        ),
        rules=(
            Rule(
                rule_id="nec",
                name="on weekdays buy requires age",
                guard=Expr.ref("h"),
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("a")),
                    consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("b")),
                ),
            ),
            Rule(
                rule_id="en",
                name="money enables buy",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr.ref("m"),
                    consequent=Expr.ref("b"),
                ),
            ),
        ),
    )
    # Scenario: money, not weekday (necessity rule inapplicable)
    premise = Expr(
        op=ExprOp.AND,
        args=(
            Expr.ref("m"),
            Expr(op=ExprOp.NOT, arg=Expr.ref("h")),
        ),
    )
    ok, failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=Expr.ref("b"),
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5000,
    )
    assert ok is True, failures
    assert failures == []


def test_discharge_skips_necessity_rule_with_triggered_exception(arc) -> None:
    """Exception proven by scenario makes the necessity rule inapplicable."""
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="age", sort=BOOL, description="a"),
            SymbolDecl(symbol_id="b", name="buy", sort=BOOL, description="b"),
            SymbolDecl(symbol_id="m", name="money", sort=BOOL, description="m"),
            SymbolDecl(symbol_id="ex", name="holiday", sort=BOOL, description="ex"),
        ),
        rules=(
            Rule(
                rule_id="nec",
                name="buy requires age except holiday",
                exceptions=(Expr.ref("ex"),),
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("a")),
                    consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("b")),
                ),
            ),
            Rule(
                rule_id="en",
                name="money enables buy",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr.ref("m"),
                    consequent=Expr.ref("b"),
                ),
            ),
        ),
    )
    premise = Expr(
        op=ExprOp.AND,
        args=(Expr.ref("m"), Expr.ref("ex")),
    )
    ok, failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=Expr.ref("b"),
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5000,
    )
    assert ok is True, failures


def test_discharge_still_demands_guard_when_rule_guard_holds(arc) -> None:
    """When the necessity rule's guard is true, G is still required."""
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="age", sort=BOOL, description="a"),
            SymbolDecl(symbol_id="b", name="buy", sort=BOOL, description="b"),
            SymbolDecl(symbol_id="m", name="money", sort=BOOL, description="m"),
            SymbolDecl(symbol_id="h", name="weekday", sort=BOOL, description="h"),
        ),
        rules=(
            Rule(
                rule_id="nec",
                name="on weekdays buy requires age",
                guard=Expr.ref("h"),
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref("a")),
                    consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("b")),
                ),
            ),
            Rule(
                rule_id="en",
                name="money enables buy",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr.ref("m"),
                    consequent=Expr.ref("b"),
                ),
            ),
        ),
    )
    # Scenario: money + weekday, no age → must fail discharge on age
    premise = Expr(
        op=ExprOp.AND,
        args=(Expr.ref("m"), Expr.ref("h")),
    )
    ok, failures = arc.discharge_necessary_guards_with_scenario(
        module=module,
        premise_expr=premise,
        conclusion_expr=Expr.ref("b"),
        group_instantiations=(),
        verify_claim_fn=verify_claim,
        finding_cls=Finding,
        claim_cls=Claim,
        expr_cls=Expr,
        timeout_ms=5000,
    )
    assert ok is False
    assert failures


def test_tagged_direct_necessity_is_recognized(arc) -> None:
    """nec- rule_id + Y→X is accepted; untagged Y→X is still rejected."""
    # Untagged direct form: still None (false-positive protection)
    untagged = Rule(
        rule_id="r-001",
        name="downstream",
        assertion=Expr(
            op=ExprOp.IMPLIES,
            antecedent=Expr.ref("b"),
            consequent=Expr.ref("a"),
        ),
    )
    assert arc._necessity_components_for_rule(untagged) is None
    assert arc._necessity_components(untagged.assertion) is None

    tagged = Rule(
        rule_id="nec-001",
        name="b requires a",
        assertion=Expr(
            op=ExprOp.IMPLIES,
            antecedent=Expr.ref("b"),
            consequent=Expr.ref("a"),
        ),
    )
    assert arc._necessity_components_for_rule(tagged) == (Expr.ref("a"), Expr.ref("b"))


def test_collect_finds_tagged_direct_necessity(arc) -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="a", sort=BOOL, description="a"),
            SymbolDecl(symbol_id="b", name="b", sort=BOOL, description="b"),
        ),
        rules=(
            Rule(
                rule_id="nec-001",
                name="b requires a",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr.ref("b"),
                    consequent=Expr.ref("a"),
                ),
            ),
        ),
    )
    pairs = arc.collect_necessary_guards_for_conclusion(module, Expr.ref("b"))
    assert len(pairs) == 1
    assert pairs[0][1] == "nec-001"
