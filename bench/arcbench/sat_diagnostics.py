"""SAT-suspect routing and antecedent-blocker diagnostics."""

from __future__ import annotations

import re
from typing import Any

from . import core_check, question_match


def _sat_rule_atom_by_id(module: Any, raw_atoms: Any) -> dict[str, dict[str, Any]]:
    """Best-effort map from composed ``r-NNN`` ids back to submitted CAR atoms.

    Refinement routing uses this only for deterministic risk evidence.  If the
    mapping cannot be verified against the composed rule name, the rule is left
    unmapped rather than guessing.
    """
    if not isinstance(raw_atoms, list):
        return {}
    mapping = core_check.map_rule_ids_to_atom_indices(raw_atoms)
    by_rule = {
        str(getattr(rule, "rule_id", "")): rule
        for rule in (getattr(module, "rules", ()) or ())
    }
    out: dict[str, dict[str, Any]] = {}
    for rid, index in mapping.items():
        if not (0 <= index < len(raw_atoms)):
            continue
        atom = raw_atoms[index]
        if not isinstance(atom, dict):
            continue
        rule = by_rule.get(rid)
        if rule is None:
            continue
        if core_check._expected_rule_name(atom) != getattr(rule, "name", None):
            continue
        out[rid] = atom
    return out


def _sat_rule_structural_risk_reason(rule: Any, atom: dict[str, Any] | None) -> str:
    """Return positive deterministic evidence that a CAR rule deserves review.

    A SAT countermodel saying a rule did not fire is *not* such evidence.  Keep
    this deliberately narrow: only representation shapes that are suspicious on
    their own are considered CAR faults here.  Ordinary guards, exceptions, and
    unmet conditions are policy semantics, not extraction bugs.
    """
    relation = None
    action_label = ""
    condition_expr: Any = None
    if isinstance(atom, dict):
        relation = atom.get("relation")
        action = atom.get("action")
        if isinstance(action, dict):
            action_label = str(action.get("label") or "")
        condition = atom.get("condition")
        if isinstance(condition, dict):
            condition_expr = condition.get("expression")
    if relation is None:
        relation = getattr(rule, "source_relation", None)

    # Necessary-direction composition has a different logical orientation and
    # has historically been a high-risk shape.  This is a risk signal, not a
    # claim that every necessary rule is wrong.
    if relation == "necessary":
        return "necessary-relation rule is a high-risk CAR shape"

    if action_label and re.search(
        r"\b(?:if|when|unless|only\s+if|provided\s+that|because)\b",
        action_label,
        re.I,
    ):
        return "action text still contains condition/exception language"

    if isinstance(condition_expr, dict) and condition_expr.get("op") == "implies":
        return "CAR condition is itself an implication"

    return ""


def _sat_suspect_refinement_route(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    suspect_rule_ids: Any,
    *,
    name_map: dict[str, str] | None = None,
    raw_atoms: Any = None,
) -> tuple[tuple[str, ...], dict[str, str], list[dict[str, str]], dict[str, str]]:
    """Route SAT near-misses to CAR, scenario, or ordinary information gaps.

    The verifier's SAT witness only establishes that a supporting rule *can fail*.
    Under open-world benchmark semantics that is usually expected: a prerequisite
    can simply be unstated.  Refinement therefore needs positive evidence and an
    owner:

      * ``refine_car`` only for a rule (or one-hop producer) with an independent
        deterministic structural-risk signal;
      * ``refine_scenario`` when an otherwise-open input is absent from the typed
        premise but strongly present in the original scenario text;
      * no refinement for ordinary silence / explicit scenario disagreement / an
        unresolved but otherwise low-risk policy chain.

    Returns ``(car_rule_ids, car_reasons, scenario_diagnostics, suppressed)``.
    This changes refinement targeting only; solver findings and existing JSONs are
    untouched.
    """
    name_map = name_map or {}
    wanted = tuple(dict.fromkeys(str(rid) for rid in (suspect_rule_ids or ()) if rid))
    if not wanted:
        return (), {}, [], {}

    premise_symbols = set(question_match._collect_symbol_ids(premise_expr))
    rules = tuple(getattr(module, "rules", ()) or ())
    by_id = {str(getattr(rule, "rule_id", "")): rule for rule in rules}
    atom_by_id = _sat_rule_atom_by_id(module, raw_atoms)

    # Which rules can produce each symbol?  We inspect one upstream hop so a
    # suspicious producer is targeted rather than blaming the downstream rule
    # that merely consumes its output.
    producers: dict[str, list[Any]] = {}
    produced_symbols: set[str] = set()
    for rule in rules:
        assertion = getattr(rule, "assertion", None)
        if assertion is None:
            continue
        op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        consequent = getattr(assertion, "consequent", None) if op_value == "implies" else assertion
        if consequent is None:
            continue
        for sid in question_match._collect_symbol_ids(consequent):
            produced_symbols.add(sid)
            producers.setdefault(sid, []).append(rule)

    car_targets: dict[str, str] = {}
    scenario_diags: list[dict[str, str]] = []
    suppressed: dict[str, str] = {}

    for rid in wanted:
        rule = by_id.get(rid)
        if rule is None:
            suppressed[rid] = "suspect rule could not be resolved; no positive CAR-fault evidence"
            continue

        own_risk = _sat_rule_structural_risk_reason(rule, atom_by_id.get(rid))
        if own_risk:
            car_targets[rid] = own_risk
            continue

        dependency_symbols: set[str] = set()
        guard = getattr(rule, "guard", None)
        if guard is not None:
            dependency_symbols.update(question_match._collect_symbol_ids(guard))
        for exc in getattr(rule, "exceptions", ()) or ():
            dependency_symbols.update(question_match._collect_symbol_ids(exc))
        assertion = getattr(rule, "assertion", None)
        if assertion is not None:
            op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
            if op_value == "implies":
                antecedent = getattr(assertion, "antecedent", None)
                if antecedent is not None:
                    dependency_symbols.update(question_match._collect_symbol_ids(antecedent))

        # Positive CAR evidence can also live one hop upstream.  If an
        # intermediate is produced by a structurally risky CAR rule, target that
        # producer rather than the innocent downstream consumer.
        upstream_risks: list[tuple[str, str, str]] = []
        for sid in sorted(dependency_symbols & produced_symbols):
            for producer in producers.get(sid, ()):  # one hop is intentional
                prid = str(getattr(producer, "rule_id", ""))
                risk = _sat_rule_structural_risk_reason(producer, atom_by_id.get(prid))
                if risk:
                    upstream_risks.append((prid, sid, risk))
        if upstream_risks:
            for prid, sid, risk in upstream_risks:
                car_targets.setdefault(
                    prid,
                    f"upstream producer for {sid} has deterministic structural risk: {risk}",
                )
            suppressed[rid] = (
                "downstream non-firing is not itself a CAR fault; structurally risky "
                "upstream producer(s) were targeted instead"
            )
            continue

        open_inputs = sorted(
            sid for sid in dependency_symbols
            if sid not in premise_symbols and sid not in produced_symbols
        )
        if open_inputs:
            near_miss_texts = question_match._unsupported_fragments_overlapping_symbol_ids(
                ({"text": scenario_text},),
                open_inputs,
                name_map=name_map,
            )
            if near_miss_texts:
                scenario_diags.append({
                    "source": "sat_near_miss",
                    "reason": (
                        f"SAT supporting rule {rid} depends on scenario input(s) "
                        f"{', '.join(open_inputs)} that are absent from scenario.json but "
                        "strongly overlap the original scenario text"
                    ),
                })
                suppressed[rid] = (
                    "likely scenario-mapping near miss, routed to refine_scenario: "
                    + ", ".join(open_inputs)
                )
                continue

            suppressed[rid] = (
                "ordinary information gap: scenario does not establish open input(s) "
                + ", ".join(open_inputs)
            )
            continue

        # All dependencies are either explicit scenario symbols or policy-derived
        # intermediates, but no independent structural fault was found.  A SAT
        # countermodel alone still cannot distinguish a genuine missing/negative
        # fact from bad CAR, so do not emit policy refinement on that basis.
        suppressed[rid] = (
            "non-firing supporting rule has no independent CAR-fault signal; "
            "treating it as an unresolved information/policy-chain gap"
        )

    # De-duplicate identical scenario diagnostics while preserving order.
    seen_diag: set[tuple[str, str]] = set()
    unique_diags: list[dict[str, str]] = []
    for diag in scenario_diags:
        key = (diag.get("source", ""), diag.get("reason", ""))
        if key in seen_diag:
            continue
        seen_diag.add(key)
        unique_diags.append(diag)

    return tuple(car_targets), car_targets, unique_diags, suppressed


def _sat_suspect_refinement_filter(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    suspect_rule_ids: Any,
    *,
    name_map: dict[str, str] | None = None,
    raw_atoms: Any = None,
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Backward-compatible CAR-only view of SAT refinement routing."""
    car_ids, _car_reasons, _scenario_diags, suppressed = _sat_suspect_refinement_route(
        module,
        premise_expr,
        scenario_text,
        suspect_rule_ids,
        name_map=name_map,
        raw_atoms=raw_atoms,
    )
    return car_ids, suppressed
