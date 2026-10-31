"""Progressive-frontier diagnostics and scenario-grounding review."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import (
    answer_gates,
    bench_errors,
    core_check,
    frontier_bundle,
    question_match,
    translate,
)

# ── Progressive-frontier diagnostics (diagnostic only; never gate verdicts) ──


def _literal_requirements(expr: Any, *, desired: bool = True) -> tuple[list[tuple[str, bool]], int]:
    """Return simple Boolean literal requirements plus a count of complex terms.

    This is deliberately conservative and diagnostic-only.  It understands ref,
    not(ref), and conjunctions exactly.  OR/comparisons/implications are counted
    as complex rather than guessed into a literal requirement.
    """
    if expr is None:
        return [], 0
    if not isinstance(expr, dict):
        try:
            expr = expr.model_dump()
        except Exception:
            return [], 1
    op = expr.get("op")
    if op == "bool":
        value = bool(expr.get("bool_value"))
        return ([], 0) if value == desired else ([], 1)
    if op == "ref":
        sid = str(expr.get("symbol_id") or "")
        return ([(sid, desired)] if sid else []), 0
    if op == "not":
        return _literal_requirements(expr.get("arg"), desired=not desired)
    if op == "and" and desired:
        out: list[tuple[str, bool]] = []
        complex_n = 0
        for child in expr.get("args") or []:
            reqs, c = _literal_requirements(child, desired=True)
            out.extend(reqs)
            complex_n += c
        return out, complex_n
    # De Morgan expansion for !(A or B) is safe and useful for exception
    # conditions, which are required false for a rule to fire.
    if op == "or" and not desired:
        out = []
        complex_n = 0
        for child in expr.get("args") or []:
            reqs, c = _literal_requirements(child, desired=False)
            out.extend(reqs)
            complex_n += c
        return out, complex_n
    return [], 1


def _premise_literal_assignments(premise_expr: Any) -> dict[str, set[bool]]:
    """Explicit ref/not(ref) assignments stated by the typed scenario premise."""
    reqs, _complex = _literal_requirements(premise_expr, desired=True)
    out: dict[str, set[bool]] = {}
    for sid, value in reqs:
        if sid:
            out.setdefault(sid, set()).add(value)
    return out


def _rule_consequent(rule: Any) -> Any:
    assertion = getattr(rule, "assertion", None)
    if assertion is None:
        return None
    op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
    return getattr(assertion, "consequent", None) if op_value == "implies" else assertion


def _rule_dependency_requirements(rule: Any) -> tuple[list[tuple[str, bool, str]], int]:
    """Simple literal requirements for a policy rule to fire.

    Each result is ``(symbol_id, desired_value, source)`` where source is one of
    antecedent / guard / exception.  Exception conditions are inverted because
    ``guard AND NOT(exception)`` is the verifier semantics.
    """
    out: list[tuple[str, bool, str]] = []
    complex_n = 0
    assertion = getattr(rule, "assertion", None)
    if assertion is not None:
        op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        if op_value == "implies":
            reqs, c = _literal_requirements(getattr(assertion, "antecedent", None), desired=True)
            out.extend((sid, val, "antecedent") for sid, val in reqs)
            complex_n += c
    guard = getattr(rule, "guard", None)
    if guard is not None:
        reqs, c = _literal_requirements(guard, desired=True)
        out.extend((sid, val, "guard") for sid, val in reqs)
        complex_n += c
    for exc in getattr(rule, "exceptions", ()) or ():
        reqs, c = _literal_requirements(exc, desired=False)
        out.extend((sid, val, "exception") for sid, val in reqs)
        complex_n += c
    return out, complex_n


def sat_antecedent_blocker_diagnostics(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    conclusion_expr: Any,
    *,
    name_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Explain why direct rules for a SAT/non-entailed target do not fire.

    This does not use the benchmark gold and never changes a solver result.  It
    distinguishes explicit contradiction, open input silence, likely scenario
    mapping near-misses, and unresolved policy-derived intermediates.
    """
    name_map = name_map or {}
    target_symbols = set(question_match._collect_symbol_ids(conclusion_expr))
    premise_values = _premise_literal_assignments(premise_expr)
    rules = tuple(getattr(module, "rules", ()) or ())

    produced_symbols: set[str] = set()
    for rule in rules:
        produced_symbols.update(question_match._collect_symbol_ids(_rule_consequent(rule)))

    counts: dict[str, int] = {
        "satisfied": 0,
        "contradicted": 0,
        "open_input": 0,
        "scenario_near_miss": 0,
        "policy_derived": 0,
        "complex": 0,
    }
    rule_records: list[dict[str, Any]] = []
    for rule in rules:
        consequence = set(question_match._collect_symbol_ids(_rule_consequent(rule)))
        if not (consequence & target_symbols):
            continue
        reqs, complex_n = _rule_dependency_requirements(rule)
        counts["complex"] += complex_n
        local: list[dict[str, Any]] = []
        for sid, desired, source in reqs:
            values = premise_values.get(sid, set())
            if desired in values:
                kind = "satisfied"
            elif (not desired) in values:
                kind = "contradicted"
            elif sid in produced_symbols:
                kind = "policy_derived"
            else:
                overlaps = question_match._unsupported_fragments_overlapping_symbol_ids(
                    ({"text": scenario_text},), (sid,), name_map=name_map,
                )
                kind = "scenario_near_miss" if overlaps else "open_input"
            counts[kind] += 1
            local.append({
                "symbol_id": sid,
                "desired": desired,
                "source": source,
                "kind": kind,
            })
        rule_records.append({
            "rule_id": str(getattr(rule, "rule_id", "")),
            "dependencies": local,
            "complex_terms": complex_n,
        })

    return {
        "target_symbols": sorted(target_symbols),
        "target_rule_count": len(rule_records),
        "counts": counts,
        "rules": rule_records,
    }


def _scenario_grounding_evidence_sentences(
    scenario_text: str,
    symbol_id: str,
    *,
    name_map: dict[str, str] | None = None,
) -> list[str]:
    """Return scenario sentences with strong lexical evidence for one symbol.

    This is candidate generation only. A sentence appearing here does *not* mean
    the proposition is true: thresholds, dates, eligibility, causation and other
    qualifiers still require semantic review.
    """
    from app.policy_builder.discourse import split_sentences  # noqa: PLC0415

    out: list[str] = []
    for sentence in split_sentences(scenario_text or ""):
        text = str(sentence or "").strip()
        if not text:
            continue
        if question_match._unsupported_fragments_overlapping_symbol_ids(
            ({"text": text},), (symbol_id,), name_map=name_map or {},
        ):
            out.append(text)
    return out


def scenario_grounding_review_candidates(
    blocker_diag: dict[str, Any],
    scenario_text: str,
    *,
    name_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Build the narrow SAT-frontier scenario-grounding review set.

    Only dependencies already classified as ``scenario_near_miss`` are reviewed.
    Plain ``open_input`` silence is intentionally excluded: the next LLM call is
    justified only when the source scenario itself contains positive lexical
    evidence for the missing antecedent. Duplicate dependencies shared by several
    target rules are collapsed into one candidate.
    """
    name_map = name_map or {}
    grouped: dict[tuple[str, bool], dict[str, Any]] = {}
    for row in blocker_diag.get("rules") or []:
        rid = str(row.get("rule_id") or "")
        for dep in row.get("dependencies") or []:
            if dep.get("kind") != "scenario_near_miss":
                continue
            sid = str(dep.get("symbol_id") or "")
            if not sid:
                continue
            desired = bool(dep.get("desired"))
            key = (sid, desired)
            rec = grouped.setdefault(key, {
                "candidate_id": f"{sid}:{'true' if desired else 'false'}",
                "symbol_id": sid,
                "desired": desired,
                "proposition": str(name_map.get(sid) or sid),
                "rule_ids": [],
                "dependency_sources": [],
                "evidence_sentences": _scenario_grounding_evidence_sentences(
                    scenario_text, sid, name_map=name_map,
                ),
            })
            if rid and rid not in rec["rule_ids"]:
                rec["rule_ids"].append(rid)
            source = str(dep.get("source") or "")
            if source and source not in rec["dependency_sources"]:
                rec["dependency_sources"].append(source)
    return list(grouped.values())


def build_refine_scenario_grounding_prompt() -> str:
    return """You review whether a scenario explicitly grounds a small set of missing Boolean policy antecedents.

This is a grounding task only. Do not answer the policy question, do not rewrite policy rules, and do not infer facts merely because they would make a rule fire. INPUT.scenario is the only authority for the factual situation. INPUT.grounding_candidates were selected mechanically because a target rule needs that literal, scenario.json did not contain it, and the scenario text has lexical overlap with the proposition. Lexical overlap is only a reason to review; it is NOT evidence that the proposition is true.

For every candidate classify relation as exactly one of:
  - entailed: the scenario explicitly states the requested literal, or states a clear paraphrase with every material qualifier preserved.
  - contradicted: the scenario explicitly states the opposite of the requested literal, again with every material qualifier preserved.
  - not_stated: the scenario is topically related but does not establish either polarity. Use this when a required threshold, date, duration, actor, object, eligibility status, causal relation, prior step, or other qualifier is missing.
  - uncertain: the wording itself is genuinely ambiguous about whether the requested literal follows.

Be conservative. Do not infer legal eligibility/status from descriptive facts. Do not infer a threshold from a merely related quantity. Do not infer a duration-qualified proposition from an event with no qualifying duration. Do not infer causation from co-occurrence. Do not infer that a prior procedural step happened merely because a later problem exists. Do not invent an unstated negative complement.

For entailed or contradicted, evidence MUST be copied exactly from INPUT.scenario (prefer one complete sentence). For not_stated or uncertain, evidence may be empty.

Return JSON only with this exact shape:
{\"schema_version\":\"0.1\",\"decisions\":[{\"candidate_id\":\"<copy>\",\"relation\":\"entailed|contradicted|not_stated|uncertain\",\"evidence\":\"<exact scenario substring or empty>\",\"reason\":\"<brief source-based explanation>\"}]}

Requirements:
- Return exactly one decision for every INPUT grounding candidate and no extras.
- Copy candidate_id exactly.
- Judge the requested polarity in candidate.desired, not just the unsigned proposition.
- Preserve all qualifiers in candidate.proposition. A partial lexical match is not enough.
- Never use the policy question or a desired solver verdict; neither is supplied.
"""


def write_refine_scenario_grounding_bundle(
    bundle_dir: Path,
    *,
    scenario_text: str,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated SAT-frontier scenario-grounding review pack."""
    if not candidates:
        raise bench_errors.BenchConfigError("ERROR: scenario-grounding pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=core_check.SCENARIO_GROUNDING_PHASE,
        system_prompt=build_refine_scenario_grounding_prompt(),
        user_payload={
            "proposal_id": proposal_id,
            "scenario": scenario_text,
            "grounding_candidates": candidates,
        },
        previous_prompt_sha256=(prev_phases.get(core_check.SCENARIO_GROUNDING_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, core_check.SCENARIO_GROUNDING_PHASE: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _validate_scenario_grounding_review(
    payload: Any,
    candidates: list[dict[str, Any]],
    *,
    scenario_text: str,
) -> list[dict[str, Any]]:
    """Validate grounding review against the exact current blocker frontier.

    Semantic/evidence mistakes are fail-soft: the affected decision is downgraded
    to ``uncertain`` so one bad review row cannot discard the benchmark item.
    Candidate-set mismatches remain hard errors because they indicate stale work.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise bench_errors.BenchConfigError(
            "ERROR: refine_scenario_grounding.json must have schema_version='0.1'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise bench_errors.BenchConfigError(
            "ERROR: refine_scenario_grounding.json must contain a decisions array."
        )
    expected = {str(c.get("candidate_id") or "") for c in candidates}
    if len(expected) != len(candidates):
        raise bench_errors.BenchConfigError("ERROR: duplicate internal scenario-grounding candidate ids.")
    by_id = {str(c.get("candidate_id") or ""): c for c in candidates}
    allowed = {"entailed", "contradicted", "not_stated", "uncertain"}
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise bench_errors.BenchConfigError(
                f"ERROR: scenario-grounding decision #{index + 1} must be an object."
            )
        cid = str(item.get("candidate_id") or "")
        if cid not in expected:
            raise bench_errors.BenchConfigError(
                f"ERROR: stale/unknown scenario-grounding candidate_id {cid!r}."
            )
        if cid in seen:
            raise bench_errors.BenchConfigError(
                f"ERROR: duplicate scenario-grounding decision for {cid!r}."
            )
        seen.add(cid)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise bench_errors.BenchConfigError(
                f"ERROR: invalid scenario-grounding relation {relation!r} for {cid}."
            )
        evidence = str(item.get("evidence") or "").strip()
        warning = ""
        if relation in {"entailed", "contradicted"}:
            if not evidence:
                warning = f"{relation} requires exact scenario evidence"
            elif evidence not in scenario_text:
                warning = f"{relation} evidence is not an exact substring of scenario"
        if warning:
            relation = "uncertain"
        candidate = by_id[cid]
        out.append({
            "candidate_id": cid,
            "symbol_id": candidate["symbol_id"],
            "desired": bool(candidate["desired"]),
            "relation": relation,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(expected - seen)
    if missing:
        raise bench_errors.BenchConfigError(
            "ERROR: scenario-grounding review omitted candidate(s): " + ", ".join(missing)
        )
    return out


def build_scenario_grounding_preview(
    premise_expr: Any,
    decisions: list[dict[str, Any]],
    *,
    expr_cls: Any,
) -> dict[str, Any]:
    """Add reviewed explicit literals to a temporary premise for dry-run only."""
    premise_dict = premise_expr.model_dump() if hasattr(premise_expr, "model_dump") else dict(premise_expr)
    existing = _premise_literal_assignments(premise_dict)
    requested: dict[str, set[bool]] = {}
    accepted: list[dict[str, Any]] = []
    for decision in decisions:
        relation = decision.get("relation")
        if relation not in {"entailed", "contradicted"}:
            continue
        sid = str(decision.get("symbol_id") or "")
        if not sid:
            continue
        desired = bool(decision.get("desired"))
        value = desired if relation == "entailed" else not desired
        requested.setdefault(sid, set()).add(value)
        accepted.append({**decision, "assignment": value})

    conflicts = sorted(
        sid for sid, values in requested.items()
        if len(values) > 1 or any((not value) in existing.get(sid, set()) for value in values)
    )
    terms = [
        term for term in _top_level_premise_terms(premise_dict)
        if not (term.get("op") == "bool" and term.get("bool_value") is True)
    ]
    added: list[dict[str, Any]] = []
    for sid, values in requested.items():
        if sid in conflicts:
            continue
        value = next(iter(values))
        if value in existing.get(sid, set()):
            continue
        literal = {"op": "ref", "symbol_id": sid}
        if not value:
            literal = {"op": "not", "arg": literal}
        terms.append(literal)
        added.append({"symbol_id": sid, "value": value})
    if not terms:
        new_dict = {"op": "bool", "bool_value": True}
    elif len(terms) == 1:
        new_dict = terms[0]
    else:
        new_dict = {"op": "and", "args": terms}
    return {
        "premise": expr_cls.model_validate(new_dict),
        "added": added,
        "accepted": accepted,
        "conflicts": conflicts,
        "changed": bool(added),
    }


def _top_level_premise_terms(premise_expr: Any) -> list[dict[str, Any]]:
    if not isinstance(premise_expr, dict):
        try:
            premise_expr = premise_expr.model_dump()
        except Exception:
            return []
    if premise_expr.get("op") == "and":
        return [x for x in (premise_expr.get("args") or []) if isinstance(x, dict)]
    return [premise_expr] if premise_expr else []


def _premise_without_term(terms: list[dict[str, Any]], index: int) -> dict[str, Any]:
    kept = [term for i, term in enumerate(terms) if i != index]
    if not kept:
        return {"op": "bool", "bool_value": True}
    if len(kept) == 1:
        return kept[0]
    return {"op": "and", "args": kept}


def premise_core_grounding_diagnostics(
    *,
    claim: Any,
    premise_expr: Any,
    scenario_text: str,
    module: Any,
    verify_module: Any,
    verify_claim_fn: Any,
    original_finding: Any,
    expr_cls: Any,
    timeout_ms: int,
) -> dict[str, Any]:
    """Counterfactually identify load-bearing scenario terms and grounding risk.

    Removing one top-level premise term and re-verifying approximates a premise
    core without changing the real verdict.  Grounding is a conservative lexical
    diagnostic only; a weak mark is a review signal, never a rejection.
    """
    terms = _top_level_premise_terms(premise_expr)
    vocab = {
        "symbols": [
            {
                "symbol_id": getattr(d, "symbol_id", ""),
                "name": getattr(d, "name", ""),
                "description": getattr(d, "description", ""),
            }
            for d in getattr(module, "declarations", ()) or ()
            if getattr(d, "symbol_id", None)
        ]
    }
    original_value = answer_gates._finding_value(original_finding)
    records: list[dict[str, Any]] = []
    for index, term in enumerate(terms):
        # A literal TRUE carries no scenario information and cannot be useful to
        # audit as a premise fact.
        if term.get("op") == "bool" and term.get("bool_value") is True:
            continue
        symbols = sorted(answer_gates._conclusion_symbol_ids(term))
        grounded_symbols = [
            sid for sid in symbols
            if translate._premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
        ]
        try:
            reduced = expr_cls.model_validate(_premise_without_term(terms, index))
            candidate_claim = claim.model_copy(update={"premise": reduced})
            candidate = verify_claim_fn(
                claim=candidate_claim,
                module=verify_module,
                timeout_ms=timeout_ms,
                smt_dump_session=None,
            )
            changed = answer_gates._finding_value(candidate.finding) != original_value
            candidate_value = answer_gates._finding_value(candidate.finding)
        except Exception as exc:  # diagnostic only
            changed = False
            candidate_value = f"ERROR:{type(exc).__name__}"
        records.append({
            "index": index,
            "symbols": symbols,
            "grounded_symbols": grounded_symbols,
            "grounded": bool(symbols) and len(grounded_symbols) == len(symbols),
            "load_bearing": changed,
            "finding_without": candidate_value,
        })
    return {
        "terms": records,
        "load_bearing": sum(1 for r in records if r["load_bearing"]),
        "load_bearing_weak_grounding": sum(
            1 for r in records if r["load_bearing"] and not r["grounded"]
        ),
    }
