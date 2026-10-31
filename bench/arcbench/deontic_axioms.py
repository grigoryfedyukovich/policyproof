"""Deontic exclusion axioms and tautology checks."""

from __future__ import annotations

import json
from typing import Any

# ── Deontic exclusion axioms (audit finding #2) ────────────────────────────
#
# Phase 1 mints ``may_X``, ``must_X`` and ``must_not_X`` as three unrelated
# Boolean symbols (relation_rules.default_action_id). Nothing in the solver
# says "banned" excludes "permitted", so with
#     A -> must_not_apply      B -> may_apply      scenario: A and B
# Z3 happily derives may_apply (VALID -> "yes") while the same model also
# derives the ban. These axioms add the missing background theory:
#
#     must_not_X -> not may_X        a prohibition excludes the permission
#     must_not_X -> not must_X       no contradictory obligations
#
# They are deliberately EXCLUSION-ONLY: they remove models, they never
# license a positive conclusion. In particular ``must_X -> may_X`` ("ought
# implies may") is NOT added, because it would manufacture new "yes" answers.
#
# Effects on verdicts: a scenario that triggers both a ban and a permission
# for the same action now yields IMPOSSIBLE_PREMISES (-> abstain) instead of a
# confident VALID; and a triggered ban now makes ``may_X`` INVALID (-> "no")
# where it used to be an unresolved SATISFIABLE_BUT_NOT_ENTAILED.
#
# IMPORTANT: verification-time only. These rules must never be added to the
# module that infer_outcome_symbols / the semantic audit / the report see: they
# use must_not_X as an antecedent, which would demote every ban from a "sink"
# to an "input" and silently delete it from the outcome candidates.
# Scope limit: pairs are matched on the EXACT stem after the modality prefix
# (may_apply <-> must_not_apply). A ban of a differently-worded action
# (must_not_apply_directly vs may_apply) is not linked.

# Re-export shared deontic helpers (implementation lives in app.dsl.deontic).
# Lazy import so this module remains importable without pydantic for the
# pure truth-table tests in tests/test_deontic_axioms.py when backend is
# on PYTHONPATH.

def _deontic_split(symbol_id: str):
    from app.dsl.deontic import deontic_split
    return deontic_split(symbol_id)


def build_deontic_axiom_rules(module, *, rule_cls, expr_cls):
    from app.dsl.deontic import build_deontic_axiom_rules as _build
    return _build(module, rule_cls=rule_cls, expr_cls=expr_cls)


def with_deontic_axioms(module, *, rule_cls, expr_cls):
    from app.dsl.deontic import with_deontic_axioms as _with
    return _with(module, rule_cls=rule_cls, expr_cls=expr_cls)


_DEONTIC_AXIOM_PREFIX = "deontic_axiom_"


# Max distinct atoms for the exhaustive propositional check below. 2**14 = 16k
# assignments of a small tree: microseconds-to-milliseconds, so this is a
# per-item cost nobody will notice, and a conclusion with more than 14 distinct
# atoms is not a realistic question encoding.
_TAUTOLOGY_MAX_ATOMS = 14


def _prop_tree(expr: Any, _depth: int = 0) -> tuple:
    """Reduce an Expr (pydantic model or plain dict) to a nested tuple over the
    propositional connectives only:

        ("bool", v) | ("ref", sid) | ("not", t) | ("and", [t..]) |
        ("or", [t..]) | ("implies", a, c) | ("opaque", key)

    Anything else (comparisons, arithmetic, forall/exists, enum literals) is an
    *opaque atom* keyed by its canonical JSON. Treating an opaque subterm as a
    free Boolean is sound for tautology detection: if the formula is valid for
    every value of the opaque atoms it is valid for the values they can really
    take. It is incomplete (``gt(x,5) or le(x,5)`` is not caught) but never
    wrong in the unsafe direction."""

    def _get(e: Any, name: str) -> Any:
        return e.get(name) if isinstance(e, dict) else getattr(e, name, None)

    def _opaque(e: Any) -> tuple:
        dump = getattr(e, "model_dump", None)
        raw = dump() if callable(dump) else e
        return ("opaque", json.dumps(raw, sort_keys=True, default=str))

    if expr is None or _depth > 200:
        return ("opaque", "<none-or-too-deep>")
    op = _get(expr, "op")
    op = getattr(op, "value", op)
    if op == "bool":
        return ("bool", bool(_get(expr, "bool_value")))
    if op == "ref":
        return ("ref", str(_get(expr, "symbol_id") or ""))
    if op == "not":
        return ("not", _prop_tree(_get(expr, "arg"), _depth + 1))
    if op in ("and", "or"):
        return (op, [_prop_tree(a, _depth + 1) for a in (_get(expr, "args") or [])])
    if op == "implies":
        return (
            "implies",
            _prop_tree(_get(expr, "antecedent"), _depth + 1),
            _prop_tree(_get(expr, "consequent"), _depth + 1),
        )
    return _opaque(expr)


def _prop_atoms(tree: tuple, acc: set[tuple]) -> set[tuple]:
    kind = tree[0]
    if kind in ("ref", "opaque"):
        acc.add(tree)
    elif kind == "not":
        _prop_atoms(tree[1], acc)
    elif kind in ("and", "or"):
        for t in tree[1]:
            _prop_atoms(t, acc)
    elif kind == "implies":
        _prop_atoms(tree[1], acc)
        _prop_atoms(tree[2], acc)
    return acc


def _prop_eval(tree: tuple, env: dict[tuple, bool]) -> bool:
    kind = tree[0]
    if kind == "bool":
        return tree[1]
    if kind in ("ref", "opaque"):
        return env[tree]
    if kind == "not":
        return not _prop_eval(tree[1], env)
    if kind == "and":
        return all(_prop_eval(t, env) for t in tree[1])  # and() == True, as in Z3
    if kind == "or":
        return any(_prop_eval(t, env) for t in tree[1])  # or() == False, as in Z3
    return (not _prop_eval(tree[1], env)) or _prop_eval(tree[2], env)


def _is_tautology_structural(expr: Any, _depth: int = 0) -> bool:
    """Legacy shape-matching fallback (bare true / implies(_,true) /
    or(...,true,...) / not(false)). Only used when the exhaustive check in
    ``_is_tautology_true`` is skipped for having too many atoms."""
    if expr is None or _depth > 6:
        return False

    def _get(e: Any, name: str) -> Any:
        return e.get(name) if isinstance(e, dict) else getattr(e, name, None)

    op_val = getattr(_get(expr, "op"), "value", _get(expr, "op"))
    if op_val == "bool":
        return _get(expr, "bool_value") is True
    if op_val == "implies":
        return _is_tautology_structural(_get(expr, "consequent"), _depth + 1)
    if op_val == "or":
        return any(
            _is_tautology_structural(a, _depth + 1) for a in (_get(expr, "args") or [])
        )
    if op_val == "not":
        arg = _get(expr, "arg")
        arg_op = getattr(_get(arg, "op"), "value", _get(arg, "op"))
        return arg_op == "bool" and _get(arg, "bool_value") is False
    return False


def _is_tautology_true(expr: Any) -> bool:
    """True iff `expr` is a propositional tautology, i.e. entailed by ANY
    premise under ANY rule set (Rules ∧ Premise ⊨ expr holds vacuously).

    Such a conclusion has zero discriminating power for the natural-language
    question. main() still lets a typed candidate reach the verifier so the
    solver can produce diagnostic evidence, but the answer layer forces
    DEFERRED when translation diagnostics say the candidate is unusable.

    This used to be a shape matcher that recognised four syntactic forms
    (true, implies(_,true), or(..,true,..), not(false)). It missed
    ``or(a, not a)``, ``implies(a, a)``, ``and(true, true)``,
    ``not(not(true))`` and every other tautology that does not literally
    contain a ``true`` node -- and ``_compile_conclusion_atoms`` can emit
    ``or(may_X, not(may_X))`` from a two-polarity selection of one symbol.

    It is now a semantic check: exhaustive truth-table over the distinct
    atoms (refs, plus opaque non-propositional subterms -- see _prop_tree),
    which is complete for propositional structure. It is exact for the
    Boolean-only rule fragment this bench compiles; for a formula with
    more than _TAUTOLOGY_MAX_ATOMS atoms it falls back to the legacy shape
    matcher rather than spending 2**n evaluations.

    Handles both pydantic Expr objects and plain dicts."""
    if expr is None:
        return False
    tree = _prop_tree(expr)
    atoms = sorted(_prop_atoms(tree, set()))
    if len(atoms) > _TAUTOLOGY_MAX_ATOMS:
        return _is_tautology_structural(expr)
    for mask in range(1 << len(atoms)):
        env = {a: bool((mask >> i) & 1) for i, a in enumerate(atoms)}
        if not _prop_eval(tree, env):
            return False
    return True


def _is_literal_bool(expr: Any, value: bool) -> bool:
    """Return True only for the literal Bool constant ``value``.

    Unlike :func:`_is_tautology_true`, this is deliberately syntactic. The
    question protocol uses literal ``bool false`` as its unmatched placeholder;
    we still send that typed candidate through Phase 3 for diagnostics, but we
    record that the solver result is about a placeholder rather than a trusted
    translation.
    """
    if expr is None:
        return False
    if isinstance(expr, dict):
        op = expr.get("op")
        bool_value = expr.get("bool_value")
    else:
        op = getattr(getattr(expr, "op", None), "value", getattr(expr, "op", None))
        bool_value = getattr(expr, "bool_value", None)
    return op == "bool" and bool_value is value
