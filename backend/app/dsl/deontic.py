"""Deontic identity for action symbols: may / must / must_not.

Action atoms are compiled to ordinary Bool symbols whose *identity* carries
the modality as a prefix on ``symbol_id``:

    may X        → may_X
    must X       → must_X
    must not X   → must_not_X

The rest of the pipeline (permission/ban question guards, answer
interpretation, vocabulary matching, exclusion axioms) treats that prefix
as semantically authoritative. This module is the single place that:

* splits a symbol_id into ``(kind, stem)``
* rewrites a symbol_id so its prefix agrees with a given modality
* builds the verification-time exclusion axioms
  ``must_not_X → ¬may_X`` and ``must_not_X → ¬must_X``

It deliberately does **not** add ``must_X → may_X`` ("ought implies may"):
that would manufacture permission from obligation.

Coherence is unconditional background theory generated from declarations.
Explicit action_id/modality metadata is authoritative; prefixes are the legacy
fallback. Rule identifiers never suppress theory generation.
"""

from __future__ import annotations

from typing import Any

DEONTIC_AXIOM_PREFIX = "deontic_axiom_"
DEONTIC_MODALITIES = ("may", "must", "must_not")

# Longest prefix first: ``must_not_`` also starts with ``must_``.
# ``can_`` is treated as permission (same kind as ``may_``) so a legacy
# ``can_X`` still pairs with ``must_not_X``. Trailing underscore matters
# (``must_notify_x`` is a must-symbol, not a ban).
_DEONTIC_PREFIXES: tuple[tuple[str, str], ...] = (
    ("must_not_", "must_not"),
    ("must_", "must"),
    ("may_", "may"),
    ("can_", "may"),
)


def normalize_modality(modality: str | None) -> str:
    mod = (modality or "may").lower().strip()
    if mod not in DEONTIC_MODALITIES:
        raise ValueError(f"unsupported deontic modality: {modality!r}")
    return mod


def deontic_split(symbol_id: str) -> tuple[str, str] | None:
    """Return ``('may'|'must'|'must_not', stem)`` for a deontic action id.

    ``None`` when the id has no deontic prefix or the stem would be empty.
    """
    sid = str(symbol_id or "")
    for prefix, kind in _DEONTIC_PREFIXES:
        if sid.lower().startswith(prefix):
            stem = sid[len(prefix) :]
            return (kind, stem) if stem else None
    return None


def deontic_kind(symbol_id: str) -> str | None:
    parts = deontic_split(symbol_id)
    return None if parts is None else parts[0]


def apply_deontic_prefix(symbol_id: str, modality: str) -> str:
    """Rewrite ``symbol_id`` so its deontic prefix matches ``modality``.

    The stem is preserved: ``must_vote`` + ``must_not`` → ``must_not_vote``.
    A non-deontic id is treated as a bare stem: ``vote`` + ``may`` → ``may_vote``.
    """
    mod = normalize_modality(modality)
    prefix = {"must_not": "must_not_", "must": "must_", "may": "may_"}[mod]
    parts = deontic_split(symbol_id)
    stem = parts[1] if parts else str(symbol_id or "").strip("_")
    if not stem:
        stem = "action"
    return f"{prefix}{stem}"


def align_action_symbol_id(
    symbol_id: str | None,
    modality: str,
    *,
    fallback_stem: str = "action",
) -> str:
    """Force agreement between an (optional) explicit id and a modality.

    Custom / ontology / legacy ids may keep their stem, but never a
    conflicting prefix. ``symbol_id='must_vote'`` with ``modality='must_not'``
    becomes ``must_not_vote``.
    """
    mod = normalize_modality(modality)
    if symbol_id and str(symbol_id).strip():
        return apply_deontic_prefix(str(symbol_id).strip(), mod)
    return apply_deontic_prefix(fallback_stem, mod)


def coerce_action_modality_for_relation(modality: str | None, relation: str | None) -> str:
    """Prohibition is a first-class ``must_not`` action (Model A).

    ``relation='prohibits'`` always yields ``must_not``, regardless of the
    atom's stated modality. Compiling a prohibition as ``¬may_X`` or
    ``¬must_X`` is a different (and weaker) proposition.
    """
    if (relation or "").strip().lower() == "prohibits":
        return "must_not"
    return normalize_modality(modality)


def collect_deontic_symbols_by_stem(module: Any) -> dict[str, dict[str, str]]:
    """``stem → {kind: symbol_id}`` for Bool-sorted deontic declarations."""
    by_stem: dict[str, dict[str, str]] = {}
    for decl in getattr(module, "declarations", ()) or ():
        sid = getattr(decl, "symbol_id", None)
        if not sid:
            continue
        kind = getattr(getattr(decl, "sort", None), "kind", None)
        if str(getattr(kind, "value", kind)) != "Bool":
            continue
        parts = deontic_split(sid)
        if parts is None:
            continue
        by_stem.setdefault(parts[1], {})[parts[0]] = sid
    return by_stem


def build_deontic_axiom_rules(module: Any, *, rule_cls: Any, expr_cls: Any) -> list[Any]:
    """Exclusion axioms for every exact-stem pair of Bool deontic symbols.

    Pure; ``rule_cls`` / ``expr_cls`` are injected so this is testable
    without pydantic/Z3. Returns ``[]`` when nothing pairs up.
    """
    # Keep every declared atom, including legacy can_/may_ aliases. A dict
    # containing one atom per modality silently loses exclusions for aliases.
    by_stem: dict[str, dict[str, list[str]]] = {}
    for decl in getattr(module, "declarations", ()) or ():
        sort = getattr(getattr(decl, "sort", None), "kind", None)
        if str(getattr(sort, "value", sort)) != "Bool":
            continue
        sid = getattr(decl, "symbol_id", None)
        if not sid:
            continue
        action_id = getattr(decl, "action_id", None)
        modality = getattr(decl, "modality", None)
        parts = (modality, action_id) if action_id and modality else deontic_split(sid)
        if parts:
            by_stem.setdefault(parts[1], {}).setdefault(parts[0], []).append(sid)
    taken = {str(getattr(r, "rule_id", "")) for r in getattr(module, "rules", ()) or ()}
    out: list[Any] = []

    def _add(stem: str, suffix: str, name: str, ant: str, cons: str) -> None:
        rid = f"{DEONTIC_AXIOM_PREFIX}{stem}_{suffix}"
        while rid in taken:
            rid += "_"
        taken.add(rid)
        assertion = expr_cls.model_validate(
            {
                "op": "implies",
                "antecedent": {"op": "ref", "symbol_id": ant},
                "consequent": {"op": "not", "arg": {"op": "ref", "symbol_id": cons}},
            }
        )
        out.append(rule_cls(rule_id=rid, name=name, assertion=assertion))

    for stem in sorted(by_stem):
        syms = by_stem[stem]
        for ban in syms.get("must_not", ()):
            for modality in ("may", "must"):
                for positive in syms.get(modality, ()):
                    _add(stem, f"ban_excludes_{modality}",
                         f"[deontic axiom] {ban} excludes {positive}", ban, positive)
    return out


def with_deontic_axioms(module: Any, *, rule_cls: Any, expr_cls: Any) -> tuple[Any, list[str]]:
    """``(module + axioms, [axiom rule ids])``; original module and ``[]``
    when there is nothing to add.

    This compatibility helper is optional; the compiler adds coherence itself.
    """
    axioms = build_deontic_axiom_rules(module, rule_cls=rule_cls, expr_cls=expr_cls)
    if not axioms:
        return module, []
    augmented = module.model_copy(update={"rules": (*module.rules, *axioms)})
    return augmented, [a.rule_id for a in axioms]


def module_already_has_deontic_axioms(module: Any) -> bool:
    """Legacy introspection only; compilers always generate the full theory."""
    from app.dsl.ast import Expr, Rule
    required = build_deontic_axiom_rules(module, rule_cls=Rule, expr_cls=Expr)
    present = [r.assertion for r in getattr(module, "rules", ())
               if r.guard == Expr.boolean(True) and not r.exceptions]
    return bool(required) and all(r.assertion in present for r in required)
