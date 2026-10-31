"""Policy-materiality, proof-trust and target-fidelity reviews."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import (
    answer_gates,
    bench_errors,
    core_check,
    deontic_axioms,
    frontier_bundle,
    outcomes,
    question_match,
    workfiles,
)


def _policy_materiality_source_context(
    policy_text: str, fragment_text: str, *, radius: int = 420,
) -> str:
    """Return a bounded exact source window around one unsupported fragment.

    The materiality reviewer needs enough neighboring source wording to tell
    whether a lexical overlap concerns the queried action or merely another
    stage/object with the same topic noun.  This helper is diagnostic only and
    never changes policy semantics.
    """
    source = str(policy_text or "")
    fragment = str(fragment_text or "").strip()
    if not source or not fragment:
        return fragment
    idx = source.find(fragment)
    if idx < 0:
        return fragment
    start = max(0, idx - radius)
    end = min(len(source), idx + len(fragment) + radius)
    return source[start:end].strip()


def policy_materiality_review_candidates(
    fragments: Any,
    overlapping_texts: Any,
    *,
    policy_text: str,
    query_proposition: str,
    conclusion_expr: Any,
) -> list[dict[str, Any]]:
    """Build the exact unsupported-fragment frontier for query materiality review.

    Only fragments already selected by the existing fail-closed overlap gate are
    eligible.  Duplicate text is collapsed.  The reviewer receives the resolved
    proposition, never the benchmark gold answer or desired verdict.
    """
    wanted = {str(x or "").strip() for x in (overlapping_texts or ()) if str(x or "").strip()}
    if not wanted:
        return []
    by_text: dict[str, dict[str, Any]] = {}
    for fragment in fragments or ():
        if isinstance(fragment, dict):
            text_value = str(fragment.get("text", "") or "").strip()
            reason = str(fragment.get("reason", "") or "").strip()
        else:
            text_value = str(getattr(fragment, "text", "") or "").strip()
            reason = str(getattr(fragment, "reason", "") or "").strip()
        if not text_value or text_value not in wanted or text_value in by_text:
            continue
        by_text[text_value] = {
            "candidate_id": "pm-" + frontier_bundle._sha256_text(text_value)[:16],
            "fragment_text": text_value,
            "fragment_reason": reason,
            "source_context": _policy_materiality_source_context(policy_text, text_value),
            "query_proposition": str(query_proposition or ""),
            "query_symbol_ids": sorted(answer_gates._conclusion_symbol_ids(conclusion_expr)),
        }
    return list(by_text.values())


def build_refine_policy_materiality_prompt() -> str:
    return """You review whether retained UNSUPPORTED policy source text is material to one already-resolved query proposition.

This is a query-local source-faithfulness review, not an answer-generation task. You are not given the benchmark gold answer or desired verdict. The current solver result must not influence your classification. INPUT.candidates were selected mechanically because their unsupported source text has strong lexical overlap with the resolved proposition and therefore currently triggers a fail-closed answer gate.

For every candidate classify relation as exactly one of:
  - affects_query: the fragment governs, restricts, enables, prohibits, qualifies, excepts, or supplies a necessary condition for the same queried action/outcome, so omitting it could change the query answer.
  - unrelated: despite lexical/topic overlap, the fragment clearly governs a different action, object, actor, procedural stage, document/certificate, timing event, or other outcome and cannot change the queried proposition.
  - representable_missing_rule: the fragment is material to the query and contains policy content that should be representable in the CAR schema but was retained unsupported; it should be routed to targeted CAR repair rather than ignored.
  - uncertain: the source does not justify a safe materiality decision.

Be fail-closed. Shared nouns such as registration, application, payment, claim, account, or permit do not establish materiality by themselves. Conversely, do not call a restriction unrelated merely because its wording differs from the query. Preserve actor, object, modality, threshold, date/duration, exception, eligibility, and procedural-stage distinctions.

For affects_query, unrelated, or representable_missing_rule, evidence MUST be copied exactly from INPUT candidate.source_context (normally the unsupported fragment itself or a neighboring sentence). For uncertain, evidence may be empty.

Return JSON only with this exact shape:
{"schema_version":"0.1","decisions":[{"candidate_id":"<copy>","relation":"affects_query|unrelated|representable_missing_rule|uncertain","evidence":"<exact source substring or empty>","reason":"<brief source-based explanation>"}]}

Requirements:
- Return exactly one decision for every INPUT candidate and no extras.
- Copy candidate_id exactly.
- Judge materiality only to candidate.query_proposition.
- unrelated is query-local only: it never means the source fragment should be deleted from the policy.
- representable_missing_rule remains fail-closed and is a repair-routing signal, not permission to ignore the source.
- Never use or infer a benchmark answer; none is supplied.
"""


def write_refine_policy_materiality_bundle(
    bundle_dir: Path,
    *,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated query-local unsupported-policy materiality review."""
    if not candidates:
        raise bench_errors.BenchConfigError("ERROR: policy-materiality pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=core_check.POLICY_MATERIALITY_PHASE,
        system_prompt=build_refine_policy_materiality_prompt(),
        user_payload={
            "proposal_id": proposal_id,
            "candidates": candidates,
        },
        previous_prompt_sha256=(prev_phases.get(core_check.POLICY_MATERIALITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, core_check.POLICY_MATERIALITY_PHASE: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _validate_policy_materiality_review(
    payload: Any,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate one materiality review against the exact current fragment set.

    Evidence mistakes are downgraded to ``uncertain``. Candidate-set mismatch is
    a hard freshness error.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise bench_errors.BenchConfigError(
            "ERROR: refine_policy_materiality.json must have schema_version='0.1'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise bench_errors.BenchConfigError(
            "ERROR: refine_policy_materiality.json must contain a decisions array."
        )
    by_id = {str(c.get("candidate_id") or ""): c for c in candidates}
    expected = set(by_id)
    if len(expected) != len(candidates):
        raise bench_errors.BenchConfigError("ERROR: duplicate internal policy-materiality candidate ids.")
    allowed = {"affects_query", "unrelated", "representable_missing_rule", "uncertain"}
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise bench_errors.BenchConfigError(
                f"ERROR: policy-materiality decision #{index + 1} must be an object."
            )
        cid = str(item.get("candidate_id") or "")
        if cid not in expected:
            raise bench_errors.BenchConfigError(f"ERROR: stale/unknown policy-materiality candidate_id {cid!r}.")
        if cid in seen:
            raise bench_errors.BenchConfigError(f"ERROR: duplicate policy-materiality decision for {cid!r}.")
        seen.add(cid)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise bench_errors.BenchConfigError(f"ERROR: invalid policy-materiality relation {relation!r} for {cid}.")
        evidence = str(item.get("evidence") or "").strip()
        candidate = by_id[cid]
        context = str(candidate.get("source_context") or "")
        warning = ""
        if relation != "uncertain":
            if not evidence:
                warning = f"{relation} requires exact source evidence"
            elif evidence not in context:
                warning = f"{relation} evidence is not an exact substring of source context"
        if warning:
            relation = "uncertain"
        out.append({
            "candidate_id": cid,
            "fragment_text": str(candidate.get("fragment_text") or ""),
            "relation": relation,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(expected - seen)
    if missing:
        raise bench_errors.BenchConfigError(
            "ERROR: policy-materiality review omitted candidate(s): " + ", ".join(missing)
        )
    return out


def build_policy_materiality_preview(
    overlapping_texts: Any,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Preview query-local gate suppression without changing policy or solver state."""
    original = [str(x or "").strip() for x in (overlapping_texts or ()) if str(x or "").strip()]
    unrelated = {
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "unrelated"
    }
    remaining = [text for text in original if text not in unrelated]
    missing_rule = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "representable_missing_rule"
    ]
    affects = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "affects_query"
    ]
    uncertain = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "uncertain"
    ]
    return {
        "ignored_unrelated": sorted(unrelated),
        "remaining_matches": remaining,
        "representable_missing_rule": missing_rule,
        "affects_query": affects,
        "uncertain": uncertain,
        "gate_released": bool(original) and not remaining,
        "changed": len(remaining) != len(original),
    }


def _proof_trust_target_support(
    conclusion_expr: Any,
    *,
    source_candidates: Any,
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Describe whether each query symbol is direct source output or a modal sibling.

    This is diagnostic context for Step 22.  A modal sibling is not rejected
    automatically: permission questions can legitimately query ``may_X`` when
    the source-backed sink is ``must_not_X`` and deontic coherence decides the
    answer.  The semantic reviewer, not this helper, judges fidelity.
    """
    source_set = {str(x) for x in (source_candidates or ()) if x}
    out: list[dict[str, Any]] = []
    for sid in answer_gates._conclusion_symbol_ids(conclusion_expr):
        split = deontic_axioms._deontic_split(sid)
        family: list[str] = []
        if split is not None:
            _modality, stem = split
            family = sorted(
                candidate
                for candidate in source_set
                if (candidate_split := deontic_axioms._deontic_split(candidate)) is not None
                and candidate_split[1] == stem
            )
        out.append({
            "symbol_id": sid,
            "display": (name_map or {}).get(sid, sid),
            "source_status": (
                "direct_source_sink" if sid in source_set
                else "modal_sibling" if family
                else "not_source_backed"
            ),
            "source_family": [
                {"symbol_id": candidate, "display": (name_map or {}).get(candidate, candidate)}
                for candidate in family
            ],
        })
    return out


def build_proof_trust_input(
    *,
    module: Any,
    conclusion_expr: Any,
    question_text: str,
    scenario_text: str,
    policy_text: str,
    question_kind: str,
    name_map: dict[str, str] | None,
    source_candidates: Any,
    core_rule_ids: Any,
    lexical_relevance_ok: bool,
    lexical_irrelevant_sids: Any,
) -> dict[str, Any]:
    """Build the exact source/target/core packet for Step-22 trust review."""
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    # Split policy rules from verification-only deontic axioms directly so the
    # review payload never needs the solver's yes/no verdict.
    ids = [str(rid) for rid in dict.fromkeys(core_rule_ids or ()) if rid]
    policy_rule_ids = [rid for rid in ids if not rid.startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)]
    axiom_ids = [rid for rid in ids if rid.startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)]

    # The caller fills core_rules from the live bundle so rule-to-CAR mapping
    # uses the exact current formalize_car.json.
    core_rules: list[dict[str, Any]] = []
    return {
        "question_text": str(question_text or ""),
        "scenario_text": str(scenario_text or ""),
        "policy_text": str(policy_text or ""),
        "question_kind": str(question_kind or ""),
        "target": {
            "proposition": render_expr(conclusion_expr, name_map=name_map),
            "symbol_ids": list(answer_gates._conclusion_symbol_ids(conclusion_expr)),
            "source_support": _proof_trust_target_support(
                conclusion_expr, source_candidates=source_candidates, name_map=name_map,
            ),
            "lexical_relevance_ok": bool(lexical_relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (lexical_irrelevant_sids or ())],
        },
        "policy_rule_ids": policy_rule_ids,
        "background_axiom_ids": axiom_ids,
        "core_rules": core_rules,
    }


def _proof_trust_core_entries_from_bundle(
    bundle_dir: Path,
    *,
    module: Any,
    core_rule_ids: Any,
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Resolve load-bearing policy rules back to exact CAR atoms when possible."""
    raw_payload = workfiles._read_json_maybe_fenced(Path(bundle_dir) / "formalize_car.json")
    raw_atoms = raw_payload.get("atoms") if isinstance(raw_payload, dict) else None
    if not isinstance(raw_atoms, list):
        raw_atoms = []
    ids = [
        str(rid) for rid in dict.fromkeys(core_rule_ids or ())
        if rid and not str(rid).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)
    ]
    rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
    return core_check.build_core_rule_entries(
        core_rule_ids=ids,
        rules_by_id=rules_by_id,
        raw_atoms=raw_atoms,
        name_map=name_map,
    )


def build_refine_proof_trust_prompt() -> str:
    return """You independently audit whether one definite formal policy answer is trustworthy enough to expose after a separate source-completeness gate was reviewed.

This is NOT an answer-generation task. You are not given the benchmark gold answer or desired verdict. Do not infer whether the benchmark answer should be yes or no. Judge only two source-faithfulness questions:

1. TARGET FIDELITY: Does INPUT.question_text, interpreted in the supplied scenario context when necessary, actually ask the proposition in INPUT.target? Preserve actor, object, action identity, modality, temporal/amount/eligibility qualifiers, and explicit alternatives. A modal sibling may be faithful (for example a permission query about an action whose source rule is a prohibition), but only if it denotes the same governed action. Lexical mismatch alone is not failure; genuine paraphrases are allowed.

2. CORE FAITHFULNESS: For every INPUT.core_rules entry, does the compiled rule faithfully encode INPUT.policy_text? Check relation direction, complete conditions, polarity, modality, guards/exceptions, actor/object, thresholds/dates, and scope. If atom is null, use compiled_rule plus policy_text and be conservative.

Classifications:
- target.verdict: faithful | mismatch | uncertain
- each core rule verdict: faithful | unfaithful | uncertain

Evidence requirements:
- For target faithful/mismatch, copy an exact substring from question_text or scenario_text that bears on the mapping.
- For a core faithful/unfaithful verdict, copy an exact substring from policy_text that bears on that rule.
- uncertain may use empty evidence.

Return exactly:
{"schema_version":"0.1","target":{"verdict":"faithful|mismatch|uncertain","evidence":"<exact substring or empty>","reason":"<brief>"},"core_reviews":[{"rule_id":"<copy>","verdict":"faithful|unfaithful|uncertain","evidence":"<exact policy substring or empty>","reason":"<brief>"}]}

Return one core review for every INPUT.core_rules entry and no extras. Never change the policy, target, or rules. Never use the materiality classification to infer trust: source completeness and proof trust are independent."""


def write_refine_proof_trust_bundle(
    bundle_dir: Path,
    *,
    review_input: dict[str, Any],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated Step-22 target/core trust audit pack."""
    if not review_input.get("core_rules"):
        raise bench_errors.BenchConfigError("ERROR: proof-trust pack requested with no load-bearing policy rules")
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=core_check.PROOF_TRUST_PHASE,
        system_prompt=build_refine_proof_trust_prompt(),
        user_payload={"proposal_id": proposal_id, **review_input},
        previous_prompt_sha256=(prev_phases.get(core_check.PROOF_TRUST_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, core_check.PROOF_TRUST_PHASE: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _validate_proof_trust_review(
    payload: Any,
    *,
    review_input: dict[str, Any],
) -> dict[str, Any]:
    """Validate target/core trust review; bad evidence downgrades to uncertain."""
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise bench_errors.BenchConfigError("ERROR: refine_proof_trust.json must have schema_version='0.1'.")
    target = payload.get("target")
    if not isinstance(target, dict):
        raise bench_errors.BenchConfigError("ERROR: refine_proof_trust.json must contain target object.")
    target_verdict = str(target.get("verdict") or "")
    if target_verdict not in {"faithful", "mismatch", "uncertain"}:
        raise bench_errors.BenchConfigError(f"ERROR: invalid proof-trust target verdict {target_verdict!r}.")
    target_evidence = str(target.get("evidence") or "").strip()
    target_warning = ""
    target_context = str(review_input.get("question_text") or "") + "\n" + str(review_input.get("scenario_text") or "")
    if target_verdict != "uncertain":
        if not target_evidence:
            target_warning = f"{target_verdict} target verdict requires exact question/scenario evidence"
        elif target_evidence not in target_context:
            target_warning = f"{target_verdict} target evidence is not an exact question/scenario substring"
    if target_warning:
        target_verdict = "uncertain"

    expected_rules = {str(x.get("rule_id") or ""): x for x in review_input.get("core_rules") or []}
    raw_reviews = payload.get("core_reviews")
    if not isinstance(raw_reviews, list):
        raise bench_errors.BenchConfigError("ERROR: refine_proof_trust.json must contain core_reviews array.")
    seen: set[str] = set()
    rules: list[dict[str, Any]] = []
    policy_text = str(review_input.get("policy_text") or "")
    for index, item in enumerate(raw_reviews):
        if not isinstance(item, dict):
            raise bench_errors.BenchConfigError(f"ERROR: proof-trust core review #{index + 1} must be an object.")
        rid = str(item.get("rule_id") or "")
        if rid not in expected_rules:
            raise bench_errors.BenchConfigError(f"ERROR: stale/unknown proof-trust rule_id {rid!r}.")
        if rid in seen:
            raise bench_errors.BenchConfigError(f"ERROR: duplicate proof-trust review for {rid!r}.")
        seen.add(rid)
        verdict = str(item.get("verdict") or "")
        if verdict not in {"faithful", "unfaithful", "uncertain"}:
            raise bench_errors.BenchConfigError(f"ERROR: invalid proof-trust core verdict {verdict!r} for {rid}.")
        evidence = str(item.get("evidence") or "").strip()
        warning = ""
        if verdict != "uncertain":
            if not evidence:
                warning = f"{verdict} core verdict requires exact policy evidence"
            elif evidence not in policy_text:
                warning = f"{verdict} core evidence is not an exact policy substring"
        if warning:
            verdict = "uncertain"
        rules.append({
            "rule_id": rid,
            "verdict": verdict,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(set(expected_rules) - seen)
    if missing:
        raise bench_errors.BenchConfigError("ERROR: proof-trust review omitted rule(s): " + ", ".join(missing))
    return {
        "target": {
            "verdict": target_verdict,
            "evidence": target_evidence,
            "reason": str(target.get("reason") or "").strip(),
            "validation_warning": target_warning,
        },
        "core_reviews": rules,
    }


def build_proof_trust_preview(review: dict[str, Any]) -> dict[str, Any]:
    target = review.get("target") or {}
    core = list(review.get("core_reviews") or [])
    counts = Counter(str(x.get("verdict") or "") for x in core)
    trusted = (
        target.get("verdict") == "faithful"
        and bool(core)
        and all(x.get("verdict") == "faithful" for x in core)
    )
    downgraded = int(bool(target.get("validation_warning"))) + sum(
        1 for x in core if x.get("validation_warning")
    )
    return {
        "target_verdict": str(target.get("verdict") or "uncertain"),
        "core_faithful": counts.get("faithful", 0),
        "core_unfaithful": counts.get("unfaithful", 0),
        "core_uncertain": counts.get("uncertain", 0),
        "downgraded": downgraded,
        "trusted": bool(trusted),
    }


def _normalize_lineage_relation(relation: Any) -> str:
    """Return the relation class the CAR compiler records on Rule.source_relation."""
    return "necessary" if str(relation or "") == "necessary" else "enables"


def _model_dump_jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    return value


def build_core_provenance_lineage(
    *,
    core_rules: list[dict[str, Any]],
    rules_by_id: dict[str, Any],
    name_map: dict[str, str] | None,
    policy_text: str = "",
) -> dict[str, Any]:
    """Deterministically audit verifier-core lineage back to the CAR atoms.

    This is a compiler-lineage check, not a semantic faithfulness judgment.
    A rule is lineage-trusted only when the compiler records the exact CAR atom,
    exact source quote/span, and deterministic transformation, and those records
    agree with the current bundle/source. Semantic faithfulness is checked
    separately by core_check.
    """
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    rows: list[dict[str, Any]] = []
    for entry in core_rules:
        rid = str(entry.get("rule_id") or "")
        rule = rules_by_id.get(rid)
        atom = entry.get("atom")
        atom_index = entry.get("atom_index")
        failures: list[str] = []

        if rule is None:
            failures.append("compiled rule is missing")
        if not isinstance(atom, dict) or atom_index is None:
            failures.append("raw CAR atom is not deterministically mapped")

        expected_name = core_check._expected_rule_name(atom) if isinstance(atom, dict) else None
        actual_name = str(getattr(rule, "name", "") or "") if rule is not None else ""
        name_match = bool(expected_name) and expected_name == actual_name
        if rule is not None and isinstance(atom, dict) and not name_match:
            failures.append("CAR atom name does not match compiled rule name")

        atom_relation = _normalize_lineage_relation(atom.get("relation")) if isinstance(atom, dict) else ""
        compiled_relation = str(getattr(rule, "source_relation", "") or "") if rule is not None else ""
        relation_match = bool(atom_relation) and atom_relation == compiled_relation
        if rule is not None and isinstance(atom, dict) and not relation_match:
            failures.append("CAR relation does not match compiler source_relation")

        outcome_ids = sorted(question_match._collect_symbol_ids(getattr(rule, "source_outcome", None))) if rule is not None else []
        outcome_modalities = sorted({
            split[0]
            for sid in outcome_ids
            if (split := deontic_axioms._deontic_split(sid)) is not None
        })
        atom_action = atom.get("action") if isinstance(atom, dict) else None
        atom_modality = str((atom_action or {}).get("modality") or "") if isinstance(atom_action, dict) else ""
        modality_match = bool(atom_modality) and outcome_modalities == [atom_modality]
        if rule is not None and isinstance(atom, dict) and not modality_match:
            failures.append("CAR action modality does not match compiler source_outcome")

        provenance = [
            _model_dump_jsonable(ref)
            for ref in (getattr(rule, "provenance", ()) or ())
        ] if rule is not None else []
        if rule is not None and not provenance:
            failures.append("compiled rule has no source provenance")

        compiler_atom_index = getattr(rule, "source_atom_index", None) if rule is not None else None
        if compiler_atom_index is None or atom_index is None or compiler_atom_index != atom_index:
            failures.append("compiler source_atom_index does not match current CAR atom")
        source_quote = str(getattr(rule, "source_quote", "") or "") if rule is not None else ""
        source_transform = str(getattr(rule, "source_transform", "") or "") if rule is not None else ""
        if not source_quote:
            failures.append("compiled rule has no exact source quote")
        elif policy_text and source_quote not in policy_text:
            failures.append("compiled source quote is not an exact substring of current policy text")
        if not source_transform:
            failures.append("compiled rule has no source transformation lineage")
        if provenance and source_quote and policy_text:
            ref0 = provenance[0] if isinstance(provenance[0], dict) else {}
            start, end = ref0.get("start"), ref0.get("end")
            if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start:
                failures.append("compiled source span is invalid")
            elif end >= len(policy_text) or policy_text[start:end + 1] != source_quote:
                failures.append("compiled source span does not reproduce source quote")

        rows.append({
            "rule_id": rid,
            "atom_index": atom_index,
            "mapping_status": "exact" if not failures else "untrusted",
            "expected_rule_name": expected_name,
            "compiled_rule_name": actual_name,
            "name_match": name_match,
            "atom_relation": atom_relation,
            "compiled_source_relation": compiled_relation,
            "relation_match": relation_match,
            "atom_action": atom_action,
            "source_outcome_symbol_ids": outcome_ids,
            "source_outcome": (
                render_expr(getattr(rule, "source_outcome", None), name_map=name_map)
                if rule is not None and getattr(rule, "source_outcome", None) is not None else ""
            ),
            "source_condition": (
                render_expr(getattr(rule, "source_condition", None), name_map=name_map)
                if rule is not None and getattr(rule, "source_condition", None) is not None else ""
            ),
            "atom_modality": atom_modality,
            "source_outcome_modalities": outcome_modalities,
            "modality_match": modality_match,
            "source_provenance": provenance,
            "compiler_source_atom_index": compiler_atom_index,
            "source_quote": source_quote,
            "source_transform": source_transform,
            "failures": failures,
            "trusted": not failures,
        })

    return {
        "core_rules": rows,
        "mapped": sum(1 for row in rows if row["atom_index"] is not None),
        "trusted_rules": sum(1 for row in rows if row["trusted"]),
        "failures": sum(len(row["failures"]) for row in rows),
        "trusted": bool(rows) and all(row["trusted"] for row in rows),
    }


_TARGET_SCOPE_CUE_RE = re.compile(
    r"(?:\s[-–—:;]\s|\b(?:only|unless|except|provided\s+that|subject\s+to|"
    r"because|if|when|until|before|after|where|who)\b)",
    re.I,
)


def _strip_modal_display(display: str) -> str:
    text = re.sub(r"\s+", " ", str(display or "")).strip()
    return re.sub(r"^(?:may|must\s+not|must_not|must)\s+", "", text, flags=re.I).strip()


def _target_scope_cues(action_text: str) -> list[str]:
    text = str(action_text or "")
    cues: list[str] = []
    for match in _TARGET_SCOPE_CUE_RE.finditer(text):
        cue = match.group(0).strip()
        if cue and cue not in cues:
            cues.append(cue)
    return cues


def build_target_fidelity_input(
    *,
    module: Any,
    conclusion_expr: Any,
    question_text: str,
    scenario_text: str,
    policy_text: str,
    question_kind: str,
    name_map: dict[str, str] | None,
    source_candidates: Any,
    lexical_relevance_ok: bool,
    lexical_irrelevant_sids: Any,
) -> dict[str, Any]:
    """Build Step-23 target-only semantic review input.

    Unlike Step 22, this packet contains no proof verdict and asks no model to
    judge compiler provenance.  It exposes the base action and source-backed
    modal family explicitly so actor/object/scope drift can be audited.
    """
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    support = _proof_trust_target_support(
        conclusion_expr, source_candidates=source_candidates, name_map=name_map,
    )
    source_family_ids = list(dict.fromkeys(
        family["symbol_id"]
        for item in support
        for family in (item.get("source_family") or [])
        if family.get("symbol_id")
    ))
    direct_ids = [
        item["symbol_id"] for item in support
        if item.get("source_status") == "direct_source_sink"
    ]
    context_ids = list(dict.fromkeys(direct_ids + source_family_ids))
    rule_context = outcomes.outcome_candidate_context(module, context_ids) if context_ids else {}

    target_symbols: list[dict[str, Any]] = []
    for item in support:
        display = str(item.get("display") or item.get("symbol_id") or "")
        base_action = _strip_modal_display(display)
        families = []
        for family in item.get("source_family") or []:
            family_display = str(family.get("display") or family.get("symbol_id") or "")
            families.append({
                **family,
                "base_action": _strip_modal_display(family_display),
                "scope_cues": _target_scope_cues(_strip_modal_display(family_display)),
                "governing_rules": rule_context.get(str(family.get("symbol_id") or ""), []),
            })
        if item.get("source_status") == "direct_source_sink":
            families.append({
                "symbol_id": item.get("symbol_id"),
                "display": display,
                "base_action": base_action,
                "scope_cues": _target_scope_cues(base_action),
                "governing_rules": rule_context.get(str(item.get("symbol_id") or ""), []),
            })
        target_symbols.append({
            **item,
            "base_action": base_action,
            "scope_cues": _target_scope_cues(base_action),
            "source_family_details": families,
        })

    return {
        "question_text": str(question_text or ""),
        "scenario_text": str(scenario_text or ""),
        "policy_text": str(policy_text or ""),
        "question_kind": str(question_kind or ""),
        "target": {
            "proposition": render_expr(conclusion_expr, name_map=name_map),
            "symbols": target_symbols,
            "lexical_relevance_ok": bool(lexical_relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (lexical_irrelevant_sids or ())],
        },
    }


def build_refine_target_fidelity_prompt() -> str:
    return """You independently audit whether INPUT.question_text asks exactly INPUT.target.

This is a TARGET-FIDELITY task only. You are not given the benchmark gold answer or desired verdict. Do not judge whether the solver's answer is correct. Do not judge whether unsupported policy fragments are material. Do not audit compiler provenance.

Compare these dimensions explicitly:
- actor / decision-maker;
- governed action predicate;
- object, recipient, beneficiary, or counterparty;
- temporal, amount, eligibility, procedural-stage, and other qualifiers;
- exception / restriction scope;
- modality or speech act actually asked by the question.

For a generated modal sibling, compare the BASE ACTION to its source-backed modal family. A permission question may legitimately target may_X when the source-backed rule is must_not_X, but only when X is exactly the same governed action. Do not let a prohibition or obligation about a narrower, broader, differently scoped, or differently acted-on proposition answer the question merely because the words overlap.

Pay special attention to INPUT.target.symbols[*].scope_cues and source_family_details. Clauses introduced by punctuation or words such as only, unless, except, because, if, when, before, after, subject to, or provided that can be conditions, explanations, actor restrictions, or other scope that should not be swallowed into the base action. A scope cue is diagnostic, not an automatic mismatch: decide whether the question actually asks that same qualified action.

Return exactly:
{"schema_version":"0.1","verdict":"faithful|mismatch|uncertain","question_evidence":"<exact substring or empty>","policy_evidence":"<exact substring or empty>","reason":"<brief>","dimensions":{"actor":"<brief>","action":"<brief>","object":"<brief>","qualifiers":"<brief>","modality":"<brief>"}}

For faithful or mismatch, both evidence fields must be exact substrings of the corresponding INPUT text. If the mapping cannot be established source-faithfully, return uncertain. Return JSON only."""


def write_refine_target_fidelity_bundle(
    bundle_dir: Path,
    *,
    review_input: dict[str, Any],
    proposal_id: str,
) -> dict[str, Any]:
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=core_check.TARGET_FIDELITY_PHASE,
        system_prompt=build_refine_target_fidelity_prompt(),
        user_payload={"proposal_id": proposal_id, **review_input},
        previous_prompt_sha256=(prev_phases.get(core_check.TARGET_FIDELITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, core_check.TARGET_FIDELITY_PHASE: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _validate_target_fidelity_review(
    payload: Any,
    *,
    review_input: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise bench_errors.BenchConfigError("ERROR: refine_target_fidelity.json must have schema_version='0.1'.")
    verdict = str(payload.get("verdict") or "")
    if verdict not in {"faithful", "mismatch", "uncertain"}:
        raise bench_errors.BenchConfigError(f"ERROR: invalid target-fidelity verdict {verdict!r}.")
    question_evidence = str(payload.get("question_evidence") or "").strip()
    policy_evidence = str(payload.get("policy_evidence") or "").strip()
    warnings: list[str] = []
    if verdict != "uncertain":
        if not question_evidence or question_evidence not in str(review_input.get("question_text") or ""):
            warnings.append("question_evidence is not an exact question substring")
        if not policy_evidence or policy_evidence not in str(review_input.get("policy_text") or ""):
            warnings.append("policy_evidence is not an exact policy substring")
    if warnings:
        verdict = "uncertain"
    dimensions = payload.get("dimensions") if isinstance(payload.get("dimensions"), dict) else {}
    return {
        "verdict": verdict,
        "question_evidence": question_evidence,
        "policy_evidence": policy_evidence,
        "reason": str(payload.get("reason") or "").strip(),
        "dimensions": {
            key: str(dimensions.get(key) or "").strip()
            for key in ("actor", "action", "object", "qualifiers", "modality")
        },
        "validation_warnings": warnings,
    }


def build_step23_release_preview(
    *,
    materiality_gate_released: bool,
    provenance: dict[str, Any],
    target_review: dict[str, Any] | None = None,
    target_structural_trusted: bool | None = None,
    core_semantic_trusted: bool | None = None,
) -> dict[str, Any]:
    """Consolidated Step-24 release preview.

    ``target_review`` remains accepted for archived Step-23 tests/artifacts, but
    current runtime uses the deterministic structural target gate.  Source
    semantic core faithfulness is load-bearing again.
    """
    target_verdict = str((target_review or {}).get("verdict") or "uncertain")
    provenance_trusted = bool(provenance.get("trusted"))
    if target_structural_trusted is None:
        target_trusted = target_verdict == "faithful"
    else:
        target_trusted = bool(target_structural_trusted)
        target_verdict = "faithful" if target_trusted else "mismatch"
    core_trusted = (True if core_semantic_trusted is None else bool(core_semantic_trusted))
    release_allowed = bool(
        materiality_gate_released
        and provenance_trusted
        and target_trusted
        and core_trusted
    )
    return {
        "provenance_trusted": provenance_trusted,
        "target_verdict": target_verdict,
        "target_structural_trusted": target_trusted,
        "core_semantic_trusted": core_trusted,
        "release_allowed": release_allowed,
    }


def deterministic_target_structure_audit(
    *, module: Any, conclusion_expr: Any, source_candidates: Any, name_map: dict[str, str] | None,
) -> dict[str, Any]:
    """Fail closed on malformed action identities before query-local release.

    This does not compare benchmark labels and does not attempt general NL
    equivalence. It rejects action identities that still contain condition,
    exception, explanation, or restriction syntax that belongs outside the
    action atom. Such symbols should be repaired upstream rather than trusted
    via a modal sibling.
    """
    support = _proof_trust_target_support(
        conclusion_expr, source_candidates=source_candidates, name_map=name_map,
    )
    bad: list[str] = []
    restrictive = re.compile(
        r"\b(?:apart\s+from|other\s+than|only|unless|except|because|if|when|"
        r"before|after|provided\s+that|subject\s+to)\b|\s[-–—:;]\s", re.I
    )
    for item in support:
        display = _strip_modal_display(str(item.get("display") or item.get("symbol_id") or ""))
        if restrictive.search(display):
            bad.append(f"{item.get('symbol_id')}: action identity contains embedded scope/restriction text")
        if item.get("source_status") not in {"direct_source_sink", "modal_sibling"}:
            bad.append(f"{item.get('symbol_id')}: target is not tied to a source-backed action family")
    return {"trusted": bool(support) and not bad, "reasons": bad, "symbols": support}


def core_semantic_faithfulness_from_bundle(
    bundle_dir: Path, *, required_rule_ids: list[str] | tuple[str, ...], policy_text: str,
) -> dict[str, Any]:
    """Read the existing core_check artifact as a source-semantic trust gate.

    A core is trusted only when every current load-bearing rule has a faithful
    review with exact source evidence and the reviewer returned the current CAR
    atoms unchanged. Missing/uncertain/revise reviews fail closed.
    """
    path = Path(bundle_dir) / f"{core_check.CORE_CHECK_PHASE}.json"
    if not frontier_bundle._phase_filled(path):
        return {"trusted": False, "reason": "core_check review missing", "reviewed": 0}
    raw = workfiles._read_json_maybe_fenced(path)
    reviews = raw.get("reviews") if isinstance(raw, dict) else None
    atoms = raw.get("atoms") if isinstance(raw, dict) else None
    current = workfiles._read_json_maybe_fenced(Path(bundle_dir) / "formalize_car.json")
    current_atoms = current.get("atoms") if isinstance(current, dict) else None
    if (not isinstance(reviews, list) or not isinstance(atoms, list) or atoms != current_atoms
            or raw.get("scope_definitions", []) != current.get("scope_definitions", [])):
        return {"trusted": False, "reason": "core_check changed/malformed CAR atoms", "reviewed": 0}
    by_rule = {str(r.get("rule_id") or ""): r for r in reviews if isinstance(r, dict)}
    failures: list[str] = []
    for rid in dict.fromkeys(str(x) for x in required_rule_ids if x and not str(x).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)):
        review = by_rule.get(rid)
        if review is None:
            failures.append(f"{rid}: no semantic review")
            continue
        verdict = str(review.get("verdict") or "")
        evidence = str(review.get("evidence") or "").strip()
        if verdict != "faithful":
            failures.append(f"{rid}: semantic verdict {verdict or 'missing'}")
        if not evidence or evidence not in policy_text:
            failures.append(f"{rid}: evidence is not an exact policy substring")
    return {"trusted": not failures, "reason": "; ".join(failures), "reviewed": len(by_rule)}
