"""Tests for the "possibly wrong rule" identification feature.

`Evidence.suspect_rule_ids` (populated by `verification._find_suspect_rules`)
is a debugging aid surfaced under `--consume-bundle`: when a claim's premises
are satisfiable but the conclusion isn't entailed, it lists rules that share
a symbol with the conclusion but didn't fire in the SAT counterexample model
-- candidates for "this rule's condition/guard was probably formalized too
narrowly".

Two bugs are covered here:

1. Guard/exceptions were ignored. The real Z3 firing condition for a rule is
   `guard AND NOT(exceptions) AND antecedent` (see
   `app.compiler.z3_compiler.compile_policy`), but the prior check looked
   only at `assertion.antecedent`. A rule blocked by a false guard, or by a
   bare-fact assertion (no top-level `implies`) with a guard, was silently
   never reported.

2. Consequent polarity was ignored. The prior check flagged any rule that
   merely shared a symbol with the conclusion, regardless of direction --
   including a rule whose consequent asserts the OPPOSITE of what the
   conclusion needs (e.g. a denial rule), which could never have made the
   conclusion true even if it had fired.
"""

from __future__ import annotations

from app.dsl.ast import BOOL, Claim, Expr, ExprOp, PolicyModule, Rule, SymbolDecl
from app.verifier.models import Evidence, Finding
from app.verifier.verification import (
    _consequent_pin,
    _find_suspect_rules,
    _rule_fires_in_witness,
    verify_claim,
)

# ---------------------------------------------------------------------------
# _consequent_pin
# ---------------------------------------------------------------------------


def test_consequent_pin_bare_ref_pins_true() -> None:
    assert _consequent_pin(Expr.ref("c")) == ("c", True)


def test_consequent_pin_negated_ref_pins_false() -> None:
    negated = Expr(op=ExprOp.NOT, arg=Expr.ref("c"))
    assert _consequent_pin(negated) == ("c", False)


def test_consequent_pin_equality_ref_then_literal() -> None:
    eq = Expr(op=ExprOp.EQ, left=Expr.ref("fee"), right=Expr.integer(5))
    assert _consequent_pin(eq) == ("fee", 5)


def test_consequent_pin_equality_literal_then_ref() -> None:
    eq = Expr(op=ExprOp.EQ, left=Expr.integer(5), right=Expr.ref("fee"))
    assert _consequent_pin(eq) == ("fee", 5)


def test_consequent_pin_returns_none_for_conjunction() -> None:
    """A consequent this shallow heuristic can't safely pin down -- callers
    must fall back to the conservative symbol-overlap check rather than
    guess.
    """
    conjunction = Expr(op=ExprOp.AND, args=(Expr.ref("c"), Expr.ref("d")))
    assert _consequent_pin(conjunction) is None


def test_consequent_pin_returns_none_for_inequality() -> None:
    lt = Expr(op=ExprOp.LT, left=Expr.ref("fee"), right=Expr.integer(5))
    assert _consequent_pin(lt) is None


# ---------------------------------------------------------------------------
# _rule_fires_in_witness
# ---------------------------------------------------------------------------


def _implication_rule(
    rule_id: str,
    *,
    guard: Expr | None = None,
    exceptions: tuple[Expr, ...] = (),
    antecedent: Expr | None = None,
    consequent: Expr,
) -> Rule:
    assertion = consequent if antecedent is None else Expr(
        op=ExprOp.IMPLIES, antecedent=antecedent, consequent=consequent
    )
    kwargs: dict = {"rule_id": rule_id, "name": rule_id, "assertion": assertion}
    if guard is not None:
        kwargs["guard"] = guard
    if exceptions:
        kwargs["exceptions"] = exceptions
    return Rule(**kwargs)


def test_rule_fires_true_when_guard_antecedent_hold_and_no_exception() -> None:
    rule = _implication_rule(
        "r1", guard=Expr.ref("g"), antecedent=Expr.ref("p"), consequent=Expr.ref("c")
    )
    fires, reason = _rule_fires_in_witness(rule, {"g": True, "p": True, "c": False})
    assert fires is True
    assert reason == ""


def test_rule_does_not_fire_when_guard_false_even_if_antecedent_true() -> None:
    """This is the core of bug #1: a rule whose antecedent is satisfied but
    whose guard is false does NOT fire, and must be reported as such.
    """
    rule = _implication_rule(
        "r1", guard=Expr.ref("g"), antecedent=Expr.ref("p"), consequent=Expr.ref("c")
    )
    fires, reason = _rule_fires_in_witness(rule, {"g": False, "p": True, "c": False})
    assert fires is False
    assert "guard" in reason


def test_rule_does_not_fire_when_exception_triggered() -> None:
    rule = _implication_rule(
        "r1",
        antecedent=Expr.ref("p"),
        exceptions=(Expr.ref("x"),),
        consequent=Expr.ref("c"),
    )
    fires, reason = _rule_fires_in_witness(rule, {"p": True, "x": True, "c": False})
    assert fires is False
    assert "exception" in reason


def test_rule_does_not_fire_when_antecedent_false() -> None:
    rule = _implication_rule("r1", antecedent=Expr.ref("p"), consequent=Expr.ref("c"))
    fires, reason = _rule_fires_in_witness(rule, {"p": False, "c": False})
    assert fires is False
    assert "premise" in reason or "antecedent" in reason


def test_bare_fact_rule_with_true_guard_fires_unconditionally() -> None:
    """A rule with no top-level `implies` (a bare fact) has no antecedent at
    all -- its only real precondition is guard/exceptions.
    """
    rule = _implication_rule("r1", guard=Expr.ref("g"), consequent=Expr.ref("c"))
    fires, reason = _rule_fires_in_witness(rule, {"g": True, "c": True})
    assert fires is True
    assert reason == ""


def test_bare_fact_rule_gated_by_false_guard_does_not_fire() -> None:
    """This is the second half of bug #1: previously, a bare-fact assertion
    (no `implies`) was treated as having "no antecedent" and skipped
    entirely, so its guard was never checked at all.
    """
    rule = _implication_rule("r1", guard=Expr.ref("g"), consequent=Expr.ref("c"))
    fires, reason = _rule_fires_in_witness(rule, {"g": False, "c": False})
    assert fires is False
    assert "guard" in reason


# ---------------------------------------------------------------------------
# _find_suspect_rules
# ---------------------------------------------------------------------------


def test_suspect_rules_flags_rule_blocked_by_false_guard() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="g", name="G", sort=BOOL, description="gate"),
        ),
        rules=(
            _implication_rule(
                "r-guarded", guard=Expr.ref("g"), antecedent=Expr.ref("p"), consequent=Expr.ref("c")
            ),
        ),
    )
    witness = {"p": True, "c": False, "g": False}
    ids, reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ("r-guarded",)
    assert "guard" in reasons["r-guarded"]


def test_suspect_rules_flags_bare_fact_rule_gated_by_guard() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="g", name="G", sort=BOOL, description="gate"),
        ),
        rules=(_implication_rule("r-bare", guard=Expr.ref("g"), consequent=Expr.ref("c")),),
    )
    witness = {"c": False, "g": False}
    ids, reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ("r-bare",)
    assert "guard" in reasons["r-bare"]


def test_suspect_rules_excludes_wrong_polarity_denial_rule() -> None:
    """A rule that would, if fired, assert the OPPOSITE of the conclusion
    must not be flagged: firing it could never have made the conclusion
    true, so it isn't a meaningful "should have fired" candidate.
    """
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="q", name="Q", sort=BOOL, description="unrelated"),
        ),
        rules=(
            _implication_rule(
                "r-denial",
                antecedent=Expr.ref("q"),
                consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("c")),
            ),
        ),
    )
    witness = {"c": False, "q": False}
    ids, reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ()
    assert reasons == {}


def test_suspect_rules_still_flags_plain_unfired_supporting_rule() -> None:
    """Baseline regression check: a straightforward rule with no guard, no
    exceptions, whose antecedent is simply false, is still flagged exactly
    as before.
    """
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
        ),
        rules=(_implication_rule("r1", antecedent=Expr.ref("p"), consequent=Expr.ref("c")),),
    )
    witness = {"p": False, "c": False}
    ids, reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ("r1",)
    assert reasons["r1"]


def test_suspect_rules_conservative_fallback_for_complex_consequent() -> None:
    """When the consequent is too complex for `_consequent_pin` to reason
    about (here, a conjunction), the polarity check must not filter the rule
    out -- it falls back to the original symbol-overlap-only heuristic
    rather than risk a wrong guess.
    """
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="d", name="D", sort=BOOL, description="other"),
        ),
        rules=(
            _implication_rule(
                "r1",
                antecedent=Expr.ref("p"),
                consequent=Expr(op=ExprOp.AND, args=(Expr.ref("c"), Expr.ref("d"))),
            ),
        ),
    )
    witness = {"p": False, "c": False, "d": False}
    ids, _reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ("r1",)


def test_suspect_rules_ignores_rules_not_sharing_a_symbol() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="e", name="E", sort=BOOL, description="unrelated outcome"),
        ),
        rules=(_implication_rule("r-unrelated", antecedent=Expr.ref("p"), consequent=Expr.ref("e")),),
    )
    witness = {"p": False, "c": False, "e": False}
    ids, reasons = _find_suspect_rules(module, witness, Expr.ref("c"))
    assert ids == ()
    assert reasons == {}


# ---------------------------------------------------------------------------
# End-to-end through verify_claim
# ---------------------------------------------------------------------------


def test_verify_claim_reports_guard_blocked_rule_as_suspect_with_reason() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="g", name="G", sort=BOOL, description="gate"),
        ),
        rules=(
            _implication_rule(
                "r-guarded", guard=Expr.ref("g"), antecedent=Expr.ref("p"), consequent=Expr.ref("c")
            ),
        ),
    )
    claim = Claim(claim_id="claim-1", premise=Expr.ref("p"), conclusion=Expr.ref("c"), source_text="...")
    result = verify_claim(module, claim)
    assert result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    assert result.evidence.suspect_rule_ids == ("r-guarded",)
    assert "guard" in result.evidence.suspect_rule_reasons["r-guarded"]


def test_verify_claim_does_not_report_denial_rule_as_suspect() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
            SymbolDecl(symbol_id="q", name="Q", sort=BOOL, description="unrelated"),
        ),
        rules=(
            _implication_rule(
                "r-denial", antecedent=Expr.ref("q"), consequent=Expr(op=ExprOp.NOT, arg=Expr.ref("c"))
            ),
        ),
    )
    claim = Claim(claim_id="claim-1", premise=Expr.ref("p"), conclusion=Expr.ref("c"), source_text="...")
    result = verify_claim(module, claim)
    assert result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    assert result.evidence.suspect_rule_ids == ()
    assert dict(result.evidence.suspect_rule_reasons) == {}


# ---------------------------------------------------------------------------
# Evidence.suspect_rule_reasons (models.py)
# ---------------------------------------------------------------------------


def test_evidence_suspect_rule_reasons_defaults_to_empty_mapping() -> None:
    evidence = Evidence(note="no rules examined")
    assert dict(evidence.suspect_rule_reasons) == {}


def test_evidence_suspect_rule_reasons_is_frozen_and_serializes() -> None:
    evidence = Evidence(
        suspect_rule_ids=("r1",),
        suspect_rule_reasons={"r1": "guard evaluated FALSE in the SAT model"},
    )
    try:
        evidence.suspect_rule_reasons["r1"] = "tampered"  # type: ignore[index]
    except TypeError:
        pass
    else:
        raise AssertionError("suspect_rule_reasons should be immutable")
    dumped = evidence.model_dump()
    assert dumped["suspect_rule_reasons"] == {"r1": "guard evaluated FALSE in the SAT model"}
