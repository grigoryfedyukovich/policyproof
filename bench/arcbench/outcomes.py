"""Outcome inference and necessity-guard discharge."""

from __future__ import annotations

import json
import re
from typing import Any

from . import answer_gates, deontic_axioms, question_match


def verification_relevant_symbol_ids(
    module: Any,
    result: Any,
    conclusion_expr: Any,
) -> set[str]:
    """Symbols on the conclusion and verifier-localized policy rules.

    Used only to decide which scenario leftovers are worth refinement. It does
    not affect solver semantics or select a benchmark answer.
    """
    out = set(question_match._collect_symbol_ids(conclusion_expr))
    evidence = getattr(result, "evidence", None)
    rule_ids = set()
    if evidence is not None:
        rule_ids.update(str(x) for x in (getattr(evidence, "suspect_rule_ids", ()) or ()))
        rule_ids.update(str(x) for x in (getattr(evidence, "sufficient_rule_ids", ()) or ()))
    if not rule_ids:
        return out
    for rule in getattr(module, "rules", ()) or ():
        if str(getattr(rule, "rule_id", "") or "") not in rule_ids:
            continue
        for attr in ("guard", "assertion"):
            expr = getattr(rule, attr, None)
            if expr is not None:
                out.update(question_match._collect_symbol_ids(expr))
        for expr in getattr(rule, "exceptions", ()) or ():
            out.update(question_match._collect_symbol_ids(expr))
    return out


def infer_outcome_symbols(module: Any) -> list[str]:
    """Compatibility name: every declared Boolean atom is queryable.

    Being a rule input, a member of a cycle, or an unasserted fact does not
    remove a symbol from the paper's closed query vocabulary.
    """
    out = []
    for declaration in module.declarations:
        sid = getattr(declaration, "symbol_id", None)
        sort = getattr(getattr(declaration, "sort", None), "kind", "Bool")
        if sid and str(getattr(sort, "value", sort)) == "Bool":
            out.append(sid)
    return out


def infer_initial_outcome_symbols(module: Any) -> list[str]:
    """Initial question candidates: only source-backed rule outputs.

    This deliberately mirrors the smaller candidate shape used by the older,
    higher-precision experiments. Generated modal closure siblings are declared
    in the module but are NOT duplicated into this list. A compact modal-family
    map (``initial_modal_families``) exposes those sibling ids only for the same
    source-backed action, so deontic queries still work without turning every
    source action into three full candidates.

    Candidate construction is structural and question-blind.
    """
    declared_order: list[str] = []
    declared: set[str] = set()
    for declaration in getattr(module, "declarations", ()) or ():
        sid = getattr(declaration, "symbol_id", None)
        sort = getattr(getattr(declaration, "sort", None), "kind", "Bool")
        if sid and str(getattr(sort, "value", sort)) == "Bool":
            declared_order.append(str(sid))
            declared.add(str(sid))

    source_backed: set[str] = set()
    for rule in getattr(module, "rules", ()) or ():
        assertion = getattr(rule, "assertion", None)
        if assertion is None:
            continue
        op = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        consequent = getattr(assertion, "consequent", None) if op == "implies" else assertion
        if consequent is not None:
            source_backed.update(question_match._collect_symbol_ids(consequent))

    return [sid for sid in declared_order if sid in source_backed and sid in declared]


def initial_modal_families(module: Any, source_candidates: list[str]) -> list[dict[str, Any]]:
    """Compact modal-family metadata for source-backed action candidates.

    One entry per deontic action stem. ``source_symbols`` identifies which
    modalities were actually asserted by policy rules. ``query_symbols`` lists
    the declared sibling proposition ids the question compiler may use for the
    *same action* according to the question's speech act. No new policy rule is
    implied by this map; solver axioms determine relationships between modalities.
    """
    declared: dict[str, Any] = {
        str(getattr(d, "symbol_id")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    by_stem: dict[str, list[str]] = {}
    stem_order: list[str] = []
    for sid in source_candidates:
        split = deontic_axioms._deontic_split(sid)
        if split is None:
            continue
        _modality, stem = split
        if stem not in by_stem:
            by_stem[stem] = []
            stem_order.append(stem)
        by_stem[stem].append(sid)

    out: list[dict[str, Any]] = []
    for stem in stem_order:
        query_symbols: dict[str, str] = {}
        for modality, prefix in (
            ("permission", "may_"),
            ("obligation", "must_"),
            ("prohibition", "must_not_"),
        ):
            sid = f"{prefix}{stem}"
            if sid in declared:
                query_symbols[modality] = sid
        first_decl = declared.get(by_stem[stem][0])
        raw_name = str(getattr(first_decl, "name", "") or stem.replace("_", " ")).strip()
        neutral_name = re.sub(r"^(?:must\s+not|must|may)\s+", "", raw_name, flags=re.I).strip()
        out.append({
            "action_stem": stem,
            "action_name": neutral_name or stem.replace("_", " "),
            "source_symbols": list(by_stem[stem]),
            "query_symbols": query_symbols,
        })
    return out


def _filter_policy_vocabulary(
    vocabulary: dict[str, Any],
    symbol_ids: set[str] | list[str] | tuple[str, ...],
    *,
    keep_groups: bool = True,
) -> dict[str, Any]:
    """Return a schema-preserving vocabulary restricted to selected symbols."""
    wanted = set(symbol_ids)
    symbols = [s for s in vocabulary.get("symbols", []) if s.get("symbol_id") in wanted]
    enum_ids = {
        ((s.get("sort") or {}).get("enum_id"))
        for s in symbols
        if (s.get("sort") or {}).get("enum_id")
    }
    aliases = [
        a for a in vocabulary.get("aliases", [])
        if a.get("target_symbol_id") in wanted
    ]
    return {
        "enums": [e for e in vocabulary.get("enums", []) if e.get("enum_id") in enum_ids],
        "symbols": symbols,
        "aliases": aliases,
        "groups": list(vocabulary.get("groups", [])) if keep_groups else [],
    }


def initial_scenario_vocabulary(module: Any, vocabulary: dict[str, Any]) -> dict[str, Any]:
    """Question-blind factual vocabulary for the initial scenario pass.

    Keep non-modal facts and any symbol that actually occurs in a rule premise,
    guard, or exception.  Drop unrelated generated modal closure siblings.  A
    later refinement pass may deliberately widen this if a verifier-localized
    issue requires it.
    """
    wanted: set[str] = set()
    for symbol in vocabulary.get("symbols", []):
        sid = str(symbol.get("symbol_id") or "")
        if sid and deontic_axioms._deontic_split(sid) is None:
            wanted.add(sid)
    for rule in getattr(module, "rules", ()) or ():
        assertion = getattr(rule, "assertion", None)
        if assertion is not None:
            op = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
            if op == "implies" and getattr(assertion, "antecedent", None) is not None:
                wanted.update(question_match._collect_symbol_ids(assertion.antecedent))
        guard = getattr(rule, "guard", None)
        if guard is not None:
            wanted.update(question_match._collect_symbol_ids(guard))
        for exc in getattr(rule, "exceptions", ()) or ():
            wanted.update(question_match._collect_symbol_ids(exc))
    return _filter_policy_vocabulary(vocabulary, wanted, keep_groups=True)


def initial_question_vocabulary(
    vocabulary: dict[str, Any], outcome_candidates: list[str]
) -> dict[str, Any]:
    """Vocabulary shown to the initial question compiler."""
    return _filter_policy_vocabulary(vocabulary, set(outcome_candidates), keep_groups=True)


def _dedupe_repeated_rule_text(context: dict[str, list[str]]) -> dict[str, list[str]]:
    """When the SAME rendered rule text appears in more than one
    candidate's list, keep the full text on its FIRST occurrence only and
    replace every later occurrence with a short back-reference.

    A single rule whose consequent asserts several candidate symbols at
    once -- e.g. "(A OR B) AND (C OR D)" -- naturally produces this via
    outcome_candidate_context's per-candidate loop: the same rendered rule
    gets appended to every candidate it governs. In one observed run this
    meant a single rule duplicated across all 12 of 12 surviving
    candidates, accounting for roughly a third of the entire prompt on
    pure repetition of the exact same text.

    Preserves the exact dict[str, list[str]] shape callers/the prompt
    already expect -- this only shrinks what's INSIDE the lists, not the
    payload's structure -- so the model still sees, for every candidate,
    that a rule governs it and can follow the reference to read it where
    it first appears.
    """
    first_seen_at: dict[str, str] = {}
    deduped: dict[str, list[str]] = {}
    for candidate, rule_texts in context.items():
        new_list = []
        for text in rule_texts:
            owner = first_seen_at.get(text)
            if owner is None or owner == candidate:
                first_seen_at.setdefault(text, candidate)
                new_list.append(text)
            else:
                new_list.append(f"(same rule as for {owner!r} above)")
        deduped[candidate] = new_list
    return deduped


def outcome_candidate_context(module: Any, candidates: list[str]) -> dict[str, list[str]]:
    """For each outcome candidate, render the rule(s) that actually assert
    it -- source-derived name + structured English (WHEN/ASSERT) -- so the
    Phase 2b question compiler can judge fit from real rule context instead
    of just a bare symbol_id.

    This prevents a generic bug class where a candidate's symbol name looks
    close to the question while the governing rule has a materially narrower
    actor, condition, object, or exception. The question compiler therefore
    sees the structured rule context rather than matching on a bare id alone.

    Renders at most 3 rules per candidate to keep the prompt bounded when a
    symbol is asserted by many rules.
    """
    from app.dsl.renderer import render_rule  # noqa: PLC0415

    name_map = {
        d.symbol_id: d.name
        for d in module.declarations
        if getattr(d, "symbol_id", None)
    }
    candidate_set = set(candidates)
    context: dict[str, list[str]] = {c: [] for c in candidates}
    for rule in module.rules:
        assertion = rule.assertion
        consequent = (
            assertion.consequent if assertion.op.value == "implies" else assertion
        )
        for sid in question_match._collect_symbol_ids(consequent):
            if sid in candidate_set and len(context[sid]) < 3:
                rendered = render_rule(rule, name_map)
                quote = getattr(rule, "source_quote", None)
                if quote:
                    rendered += "\nCAR SOURCE QUOTE (translation evidence): " + json.dumps(quote, ensure_ascii=False)
                context[sid].append(rendered)

    return _dedupe_repeated_rule_text({sid: rules for sid, rules in context.items() if rules})


def _necessity_components(assertion: Any) -> tuple[Any, Any] | None:
    """Legacy structural helper for tests/diagnostics only.

    ``necessity_implies(X, Y)`` normally emits ``¬X → ¬Y`` and this helper
    recovers ``(X, Y)`` from that exact shape.  The pipeline does *not* use
    shape to decide relation identity: a Rule is treated as necessity only
    when its explicit ``source_relation/source_condition/source_outcome``
    provenance says so.  That is required for negative-polarity necessity,
    whose assertion can be ``X → ¬Y`` and is not safely identifiable by shape.
    """
    if getattr(assertion, "op", None) is None or assertion.op.value != "implies":
        return None
    ant, cons = assertion.antecedent, assertion.consequent
    if ant is None or cons is None:
        return None
    if ant.op.value != "not" or cons.op.value != "not":
        return None
    return ant.arg, cons.arg


def _necessity_components_for_rule(rule: Any) -> tuple[Any, Any] | None:
    """Return explicit necessity provenance as ``(guard, outcome)``.

    Relation identity is metadata, not a logical-shape heuristic and not a
    ``rule_id`` naming convention.  Missing provenance therefore means the
    rule is not eligible for necessity-specific diagnostics.
    """
    if getattr(rule, "source_relation", None) != "necessary":
        return None
    condition = getattr(rule, "source_condition", None)
    outcome = getattr(rule, "source_outcome", None)
    if condition is None or outcome is None:
        return None
    return condition, outcome


def _expr_is_ref_to(expr: Any, symbol_ids: set[str]) -> bool:
    """True iff expr is exactly ref(sid) for some sid in symbol_ids."""
    if expr is None or not symbol_ids:
        return False
    op = getattr(expr, "op", None)
    op_v = getattr(op, "value", op)
    if op_v != "ref":
        return False
    sid = getattr(expr, "symbol_id", None)
    return bool(sid) and str(sid) in symbol_ids


def _guard_label(expr: Any) -> str:
    try:
        sid = getattr(expr, "symbol_id", None)
        if sid:
            return str(sid)
        op = getattr(getattr(expr, "op", None), "value", None)
        if op == "not":
            arg = getattr(expr, "arg", None)
            sid = getattr(arg, "symbol_id", None)
            if sid:
                return f"not:{sid}"
        if op == "and":
            args = getattr(expr, "args", None) or ()
            parts = [_guard_label(a) for a in args]
            return " and ".join(parts)
    except Exception:
        pass
    return "guard"


def collect_necessary_guards_for_conclusion(
    module: Any,
    conclusion_expr: Any,
) -> list[tuple[Any, str]]:
    """Return (guard_expr, rule_id) for each necessity rule targeting conclusion C.

    Necessity means C → G (equivalently ¬G → ¬C). Under the beer example:
      b → a  and  b → m
    are two necessary guards for b. Sufficiency (a ∧ m) → b is a separate
    enables/iff rule and is NOT returned here.

    Guard discharge must prove each G from Scenario *without* these C→G
    rules, otherwise a partial enables rule can derive C and the necessity
    rules then "prove" unmet guards from C.

    Rule.guard / rule.exceptions are not filtered here (no scenario yet).
    ``discharge_necessary_guards_with_scenario`` skips a collected pair
    when the scenario *proves* the necessity rule inapplicable
    (scenario ⊨ ¬guard, or scenario ⊨ some exception). Unknown applicability
    stays conservative: G is still demanded.

    Only explicit source relation/condition/outcome provenance is recognized.
    Rules without that provenance are skipped; assertion shape and rule IDs
    are intentionally not used to infer relation identity.
    """
    conclusion_sids = set(answer_gates._conclusion_symbol_ids(conclusion_expr) or [])
    if not conclusion_sids:
        return []
    out: list[tuple[Any, str]] = []
    seen: set[str] = set()
    for rule in getattr(module, "rules", ()) or ():
        components = _necessity_components_for_rule(rule)
        if components is None:
            continue
        guard_expr, outcome_expr = components
        if not _expr_is_ref_to(outcome_expr, conclusion_sids):
            continue
        rid = str(getattr(rule, "rule_id", "") or "")
        key = f"{rid}:{_guard_label(guard_expr)}"
        if key in seen:
            continue
        seen.add(key)
        # Candidate carries the rule's own guard/exceptions for discharge
        # applicability (scenario-relative); collection stays scenario-free.
        out.append((guard_expr, rid))
    return out


def _rule_by_id(module: Any, rule_id: str) -> Any | None:
    if not rule_id:
        return None
    for rule in getattr(module, "rules", ()) or ():
        if str(getattr(rule, "rule_id", "") or "") == rule_id:
            return rule
    return None


def _expr_is_trivial_true(expr: Any) -> bool:
    op = getattr(expr, "op", None)
    op_v = getattr(op, "value", op)
    if op_v == "bool":
        return bool(getattr(expr, "bool_value", False)) is True
    return False


def _necessity_rule_proven_inapplicable(
    *,
    rule: Any,
    premise_expr: Any,
    thin_module: Any,
    group_instantiations: Any,
    verify_claim_fn: Any,
    finding_cls: Any,
    claim_cls: Any,
    expr_cls: Any,
    timeout_ms: int,
    smt_dump_session: Any,
    claim_prefix: str,
) -> bool:
    """True when Scenario proves the necessity rule cannot fire.

    A rule with guard H and exceptions E is inapplicable when
    Scenario ⊨ ¬H, or Scenario ⊨ E_i for some exception. If applicability
    is unknown, return False so discharge stays conservative (still demand G).
    """
    if rule is None:
        return False

    def _entailed(conclusion: Any, tag: str) -> bool:
        try:
            claim = claim_cls(
                claim_id=f"{claim_prefix}-{tag}",
                premise=premise_expr,
                conclusion=conclusion,
                source_text=f"necessity-rule applicability ({tag})",
                group_instantiations=group_instantiations or (),
            )
            result = verify_claim_fn(
                claim=claim,
                module=thin_module,
                timeout_ms=timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            return result.finding == finding_cls.VALID
        except Exception:  # noqa: BLE001
            return False

    guard = getattr(rule, "guard", None)
    if guard is not None and not _expr_is_trivial_true(guard):
        # Scenario ⊨ ¬H  →  rule does not apply
        neg_guard = None
        try:
            from app.dsl.ast import ExprOp as _EO
            neg_guard = expr_cls(op=_EO.NOT, arg=guard)
        except Exception:
            try:
                neg_guard = expr_cls.model_validate(
                    {"op": "not", "arg": guard.model_dump()}
                )
            except Exception:
                neg_guard = None
        if neg_guard is not None and _entailed(neg_guard, "not-guard"):
            return True

    for i, exc in enumerate(getattr(rule, "exceptions", ()) or ()):
        if exc is not None and _entailed(exc, f"exc-{i}"):
            return True
    return False


def discharge_necessary_guards_with_scenario(
    *,
    module: Any,
    premise_expr: Any,
    conclusion_expr: Any,
    group_instantiations: Any,
    verify_claim_fn: Any,
    finding_cls: Any,
    claim_cls: Any,
    expr_cls: Any,
    timeout_ms: int,
    smt_dump_session: Any = None,
) -> tuple[bool, list[str]]:
    """Beer-style soundness gate for PASS/yes.

    Primary already checked F ∧ ¬C is UNSAT (Rules ∧ Scenario ⊨ C).
    That is not enough when F contains an over-strong enables clause
    (e.g. m → b) plus necessity (b → a): F ∧ ¬b is UNSAT and F even
    forces a from m, yet the scenario never stated age.

    Method (matches the CNF analysis):
      For each necessary guard G of C (from C → G / ¬G → ¬C rules):
        Let F' = F without those necessity rules targeting C.
        Require F' ∧ Scenario ⊨ G  (i.e. F' ∧ Scenario ∧ ¬G is UNSAT).
      If any G fails, C is not a sound "must buy" conclusion → abstain.

    With full iff encoding (a ∧ m) ↔ b and scenario only m:
      primary already fails (F ⊭ b). Discharge is not reached.
    With broken m → b and b → a and scenario m:
      primary passes; discharge fails on a → abstain.
    """
    pairs = collect_necessary_guards_for_conclusion(module, conclusion_expr)
    if not pairs:
        return True, []

    drop_ids = {rid for _, rid in pairs if rid}
    remaining_rules = tuple(
        r for r in (getattr(module, "rules", ()) or ())
        if str(getattr(r, "rule_id", "") or "") not in drop_ids
    )
    thin_module = module.model_copy(update={"rules": remaining_rules})

    failed: list[str] = []
    for idx, (guard_expr, rid) in enumerate(pairs):
        label = _guard_label(guard_expr)
        nec_rule = _rule_by_id(module, rid)
        # Skip when scenario proves this necessity rule inapplicable
        # (guard false or an exception holds). Avoids demanding G from a
        # rule that cannot fire — pure conservatism reduction, not fail-open.
        if _necessity_rule_proven_inapplicable(
            rule=nec_rule,
            premise_expr=premise_expr,
            thin_module=thin_module,
            group_instantiations=group_instantiations,
            verify_claim_fn=verify_claim_fn,
            finding_cls=finding_cls,
            claim_cls=claim_cls,
            expr_cls=expr_cls,
            timeout_ms=timeout_ms,
            smt_dump_session=smt_dump_session,
            claim_prefix=f"c-guard-applicable-{idx + 1}",
        ):
            continue
        try:
            guard_claim = claim_cls(
                claim_id=f"c-guard-{idx + 1}",
                premise=premise_expr,
                conclusion=guard_expr,
                source_text=f"necessary-guard discharge ({rid or idx}: {label})",
                group_instantiations=group_instantiations or (),
            )
            guard_result = verify_claim_fn(
                claim=guard_claim,
                module=thin_module,
                timeout_ms=timeout_ms,
                smt_dump_session=smt_dump_session,
            )
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{label} (rule {rid or '?'}): error ({exc})")
            continue
        if guard_result.finding != finding_cls.VALID:
            failed.append(
                f"{label} (rule {rid or '?'} → {guard_result.finding.value}; "
                "scenario does not establish this necessary condition without C→G)"
            )
    return (len(failed) == 0), failed
