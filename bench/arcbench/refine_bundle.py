"""Refine bundles: target identification and bundle writing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import (
    bench_errors,
    bootstrap,
    frontier_bundle,
    phase_fills,
    unmatched_question,
    workfiles,
)

# ── Refine bundle: revise a specific rule, keep everything else ────────────
#
# --refine-bundle DIR does everything --consume-bundle DIR does, then ALSO
# uses verifier-attributed Evidence.suspect_rule_ids / suspect_rule_reasons
# (SAT-counterexample analysis in app.verifier.verification._find_suspect_rules)
# to identify rules worth re-checking. Necessity remains advisory. A failed
# load-bearing fragmentation check in --fragmentation-gate abstain mode creates
# policy-local refine_car targets for exactly the implicated rule group.


def build_refine_car_prompt() -> str:
    """System prompt for targeted CAR refinement.

    Targets are policy-local only. The selector may have been informed by a
    verifier run, but this prompt never receives benchmark gold, scenario text,
    or question text.
    """
    from app.llm.services import (
        CONDITION_SCOPE_GUIDANCE, _STRUCTURED_CAR_CONTRACT,
        render_car_atom_list_json_schema,
    )
    return (
        "You are revising an ALREADY-FORMALIZED policy encoding (CAR atoms) "
        "in response to a small set of policy-local refinement targets.\n\n"
        "INPUT contains:\n"
        "  - policy_text: the original policy source text used for formalization.\n"
        "  - existing_atoms: the exact full {\"atoms\":[...]} object previously "
        "submitted for policy formalization.\n"
        "  - refine_targets. A target is either:\n"
        "      {\"target_type\":\"rule\",\"rule_id\":...,\"reason\":...}\n"
        "    or\n"
        "      {\"target_type\":\"unsupported_fragment\",\"text\":...,\"reason\":...}.\n"
        "No scenario, question, gold answer, or desired verdict is supplied. "
        "Use policy_text as the semantic authority; existing_atoms show the current "
        "encoding and refine_targets identify where to inspect first.\n\n"
        "For a rule target, find the atom(s) responsible for that deterministic "
        "rule_id and inspect condition, guard, exceptions, relation direction, "
        "actor, and modality. SAT-countermodel targets often mean a condition was "
        "encoded too narrowly or a prerequisite was attached to the wrong outcome. "
        "A fragmentation target means several single-condition rules share one "
        "outcome and a load-bearing proof changes if those conditions are read "
        "conjunctively. Re-read the shared source/list scope and canonicalize the "
        "group into ONE compound-condition CAR atom for that outcome: use OR when "
        "the source gives genuine alternatives/independent routes, and AND when all "
        "conditions are jointly required. This removes the structural ambiguity "
        "instead of leaving several indistinguishable single-condition grants.\n\n"
        "For an unsupported_fragment target, find the exact unsupported atom. "
        "Re-read its source wording represented by text. If the CAR schema CAN "
        "faithfully express it, replace that unsupported atom with supported CAR "
        "atom(s). If it truly cannot be represented without changing meaning, "
        "leave it unsupported. Unsupported is not a convenience escape hatch.\n\n"
        "Eligibility guidance:\n"
        "  - Use the same eligibility-force contract as initial CAR extraction. "
        "Tentative language such as 'may be eligible', 'may be able to', or "
        "'could get' is not itself a definite grant. Preserve it as unsupported "
        "unless another source-backed definite clause establishes the permission "
        "and ALL its source-backed conditions are represented. A benefit section "
        "or a list of necessary eligibility criteria alone does not establish "
        "a sufficient grant.\n"
        "  - Pure speculation with no governed policy outcome remains unsupported.\n"
        "  - 'To qualify for X, C must hold' normally makes C a necessary condition "
        "for X; it is not automatically an obligation to make C true.\n"
        "  - Conditional syntax belongs in condition/guard/exceptions, never inside "
        "the action label. If a targeted action still contains if/when/unless/only-if, "
        "recover that qualifier from its retained source wording and encode the logical "
        "relation explicitly.\n"
        "  - Restore inherited list scope. For a synthetic policy sentence 'A "
        "resident may obtain a tool rebate if: trained; or supervised', the two "
        "list items are alternatives enabling the SAME outcome. When an introduction "
        "states that all listed prerequisites are required, preserve an AND condition. Do not mark a list "
        "unsupported merely because its modal force appears in the introduction.\n\n"
        "Keep the governed outcome stable across eligibility paragraphs and the "
        "permission they support. Avoid opaque actions such as 'be eligible' when "
        "the source clearly names the concrete outcome; also do not collapse "
        "genuinely different outcomes into one label.\n\n"
        "Revise ONLY targeted atom(s). Leave every other atom unchanged, except for "
        "an additional clear source-faithful error discovered while checking the target. "
        "Do not make stylistic rewrites. "
        "Return the FULL corrected atom list, not a diff. Write JSON only into "
        "refine_car.json — no markdown or commentary. "
        "Preserve/revise the full scope_definitions when present; never discard them.\n"
        + _STRUCTURED_CAR_CONTRACT
        + CONDITION_SCOPE_GUIDANCE.replace("INPUT.text", "INPUT.policy_text")
        + "\n" + render_car_atom_list_json_schema()
    )


def identify_refine_targets(
    *,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Turn verifier-attributed suspect rules into policy-local targets."""
    suspect_rule_reasons = suspect_rule_reasons or {}
    targets: dict[str, str] = {}
    for rid in suspect_rule_ids:
        reason = suspect_rule_reasons.get(rid, "")
        targets[rid] = (
            "Suspect (SAT counterexample): shares a symbol with the "
            "candidate conclusion but did not fire in a witness where the "
            "conclusion was false"
            + (f" — {reason}." if reason else ".")
        )
    return [
        {"target_type": "rule", "rule_id": rid, "reason": reason}
        for rid, reason in targets.items()
    ]


def identify_action_identity_constraint_refine_targets(
    decisions: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Turn constrained same-action reviews into localized CAR rule targets.

    These relations are deliberately not canonicalized directly: one symbol
    carries a qualifier/subtype/temporal or other scope restriction that must
    remain explicit.  The targeted CAR pass is asked to externalize that
    qualifier into condition/guard/exception structure while preserving the
    shared core action where source-faithful.
    """
    by_pair = {
        (str(c.get("query_symbol") or ""), str(c.get("neighbor_symbol") or "")): c
        for c in candidates
    }
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for decision in decisions:
        if decision.get("relation") != "same_action_constrained":
            continue
        pair = (str(decision.get("query_symbol") or ""), str(decision.get("neighbor_symbol") or ""))
        candidate = by_pair.get(pair) or {}
        if candidate.get("effect_relevant") is False:
            continue
        rid = str(candidate.get("neighbor_rule_id") or "")
        if not rid or rid in seen:
            continue
        seen.add(rid)
        query_label = str(candidate.get("query_label") or pair[0])
        neighbor_label = str(candidate.get("neighbor_label") or pair[1])
        out.append({
            "target_type": "rule",
            "rule_id": rid,
            "reason": (
                "Action-identity review classified these source-backed outcomes as sharing a core "
                "action but not as interchangeable propositions: "
                f"query={query_label!r}; neighbor={neighbor_label!r}. Re-read the exact source "
                "for this rule and preserve every time limit, subtype, actor/object restriction, "
                "eligibility condition, exception, and other qualifier explicitly in "
                "condition/guard/exceptions/necessary structure when the schema permits. "
                "Do not broaden the rule by dropping a qualifier and do not collapse distinct "
                "modalities into one Boolean."
            ),
        })
    return out


def identify_unsupported_fragment_refine_targets(
    fragment_texts: Any,
) -> list[dict[str, str]]:
    """Exact unsupported policy texts selected for a policy-only re-check."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for value in fragment_texts or ():
        text_value = str(value or "").strip()
        if not text_value or text_value in seen:
            continue
        seen.add(text_value)
        out.append({
            "target_type": "unsupported_fragment",
            "text": text_value,
            "reason": (
                "No verifier-localized policy rule was available, but this retained "
                "unsupported policy unit is strongly relevant to the unresolved "
                "query intent. Re-check whether the CAR schema can represent it "
                "faithfully; do not force it into a modality if it cannot."
            ),
        })
    return out


def identify_fragmentation_refine_targets(
    rule_ids: tuple[str, ...] | list[str],
    reasons: list[str] | tuple[str, ...] = (),
) -> list[dict[str, str]]:
    """Policy-only targets for a load-bearing fragmented-sufficiency group."""
    detail = " | ".join(str(r) for r in reasons if r)
    suffix = f" Diagnostic: {detail}" if detail else ""
    return [
        {
            "target_type": "rule",
            "rule_id": str(rid),
            "reason": (
                "Load-bearing VALID proof is sensitive to whether multiple "
                "single-condition rules for the same outcome are genuine "
                "alternatives or a conjunction fragmented during CAR extraction. "
                "Re-read their shared source scope and preserve AND versus OR "
                "faithfully." + suffix
            ),
        }
        for rid in dict.fromkeys(rule_ids)
        if rid
    ]


def write_refine_bundle(
    bundle_dir: Path,
    *,
    existing_atoms_payload: Any,
    targets: list[dict[str, str]],
    proposal_id: str,
    policy_text: str | None = None,
) -> dict[str, Any]:
    """Write an isolated policy-only refine_car pack."""
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        "policy_text": str(policy_text or ""),
        "existing_atoms": existing_atoms_payload,
        "refine_targets": targets,
    }
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase="refine_car",
        system_prompt=build_refine_car_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get("refine_car") or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, "refine_car": pack}
    target_types = sorted({str(t.get("target_type") or "rule") for t in targets})
    manifest["query_guided_refinement"] = {
        "enabled": True,
        "source": "+".join(target_types),
        "current_verdict_pre_refinement": True,
        "scores_after_apply_are_adaptive": True,
        "policy_prompt_contains_question_or_scenario": False,
    }
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def maybe_write_refine_bundle(
    bundle_dir: Path,
    *,
    proposal_id: str,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
    unsupported_fragment_texts: Any = (),
    policy_text: str | None = None,
) -> dict[str, Any] | None:
    """Emit targeted policy refinement from solver rules or retained fragments."""
    targets = identify_refine_targets(
        suspect_rule_ids=suspect_rule_ids,
        suspect_rule_reasons=suspect_rule_reasons,
    )
    if not targets:
        targets = identify_unsupported_fragment_refine_targets(
            unsupported_fragment_texts
        )
    if not targets:
        print("  Refine bundle: nothing to refine (no policy target).")
        return None
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    existing_atoms_payload = workfiles._read_json_maybe_fenced(fc_path)
    pack = write_refine_bundle(
        bundle_dir,
        existing_atoms_payload=existing_atoms_payload,
        targets=targets,
        proposal_id=proposal_id,
        policy_text=policy_text,
    )
    print(f"  Refine bundle: {len(targets)} policy target(s) flagged")
    for target in targets:
        if target.get("target_type") == "unsupported_fragment":
            text_value = str(target.get("text") or "")
            print(f"    - unsupported fragment: {text_value[:180]}")
        else:
            print(f"    - {target.get('rule_id')}: {target.get('reason')}")
    print(f"  Refine zip:      {pack['zip']}")
    print("  Fill:            refine_car.json (then --apply-refine-car)")
    return pack


def refine_unmatched_target(
    bundle_dir: Path, *, proposal_id: str, target_status: Any,
    policy_text: str, policy_fragments: Any, question_text: str,
    candidate_ids: Any, blocking_ambiguity: bool,
) -> set[str]:
    """Use the existing bounded policy-first planner before a no-target exit.

    Lexical candidates justify review only. They never create a target, a rule,
    a solver claim or a release certificate. CAR evidence must bind verbatim to
    the current policy; the CAR prompt receives no question or scenario.
    """
    from app.refinement.planner import (
        Fallback, Owner, RoutingEvidence, StopReason, plan_refinement,
    )
    from app.translation.targets import TargetStatus

    if target_status != TargetStatus.NO_TARGET:
        return set()
    policy_targets = [text for text in unmatched_question.unsupported_fragments_relevant_to_unmatched_question(
        policy_fragments, question_text
    ) if text in policy_text]
    evidence = RoutingEvidence(
        core_check_enabled=False, unsupported_policy_targets=bool(policy_targets),
        phase2_owners=(Owner.QUESTION,) if candidate_ids or blocking_ambiguity else (),
        terminal_reason=StopReason.NO_TARGET,
    )
    plan = plan_refinement(evidence)
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    manifest["unmatched_target_refinement"] = {
        "policy_candidate_texts": policy_targets,
        "question_candidate_ids": list(candidate_ids),
        "blocking_question_ambiguity": blocking_ambiguity,
        "policy_fallback": plan.policy_fallback.value,
        "verifier_ran": False,
        "candidates_are_review_signals_only": True,
    }
    frontier_bundle._save_manifest(Path(bundle_dir), manifest)
    written: set[str] = set()
    with bootstrap.RefinementRuntime.emission_guard():
        if plan.policy_fallback == Fallback.EMIT:
            pack = maybe_write_refine_bundle(
                bundle_dir, proposal_id=proposal_id,
                unsupported_fragment_texts=policy_targets, policy_text=policy_text,
            )
            if pack is not None:
                written.add("refine_car")
        elif Owner.QUESTION in plan.phase2_owners:
            write_direct_phase2_refine_bundle(
                bundle_dir, phase="question", proposal_id=proposal_id,
                diagnostics=[{"source": "target_resolution", "reason":
                    "No solver target; review the existing source-backed candidate or blocking ambiguity."}],
                verifier_ran=False,
            )
            written.add("refine_question")
    return written


def _has_explicit_blocking_ambiguity(envelope: Any) -> bool:
    """Return True only for Phase-2 ambiguities explicitly marked blocking.

    Scenario/question ``ambiguities`` are intentionally loose dictionaries so
    older filled bundles remain consumable.  Historically any non-empty list
    was treated as a veto/refinement trigger, which promoted explanatory review
    notes to correctness failures.  For Phase 2, absence of ``blocking`` is
    therefore non-blocking; only a literal boolean ``True`` is authoritative.
    """
    for ambiguity in getattr(envelope, "ambiguities", ()) or ():
        if isinstance(ambiguity, dict):
            if ambiguity.get("blocking") is True:
                return True
            continue
        if getattr(ambiguity, "blocking", None) is True:
            return True
    return False


def collect_phase2_refinement_diagnostics(
    *,
    scenario_unsupported: bool = False,
    scenario_unsupported_relevant: bool = False,
    scenario_has_ambiguity: bool = False,
    scenario_structural_reasons: list[str] | tuple[str, ...] = (),
    question_unsupported: bool = False,
    question_unsupported_relevant: bool = True,
    question_has_ambiguity: bool = False,
    question_structural_reasons: list[str] | tuple[str, ...] = (),
    audit_ok: bool = True,
    audit_reason: str = "",
    question_matched: bool = True,
    unmatched_question_actionable: bool = True,
    conclusion_is_false_placeholder: bool = False,
) -> dict[str, list[dict[str, str]]]:
    """Return phase-local translation diagnostics suitable for refinement.

    These diagnostics never decide whether Phase 3 runs. They are fallback
    refinement targets used only when the verifier did not identify a policy
    rule via a SAT countermodel or UNSAT core. This keeps refinement local:
    policy evidence wins when available; otherwise only the translation phase
    already known to be problematic is revisited.
    """
    out: dict[str, list[dict[str, str]]] = {"scenario": [], "question": []}
    if scenario_unsupported and scenario_unsupported_relevant:
        out["scenario"].append({
            "source": "translation",
            "reason": "scenario translation contains verifier-relevant unsupported fragment(s)",
        })
    if scenario_has_ambiguity:
        out["scenario"].append({
            "source": "translation",
            "reason": "scenario translation contains unresolved ambiguity",
        })
    for reason in scenario_structural_reasons:
        out["scenario"].append({"source": "structural_validation", "reason": str(reason)})

    if question_unsupported and question_unsupported_relevant:
        out["question"].append({
            "source": "translation",
            "reason": "question translation contains query-relevant unsupported fragment(s)",
        })
    if question_has_ambiguity:
        out["question"].append({
            "source": "translation",
            "reason": "question translation contains unresolved ambiguity",
        })
    if not audit_ok:
        out["question"].append({
            "source": "deterministic_semantic_audit",
            "reason": audit_reason or "question conclusion failed deterministic semantic audit",
        })
    if not question_matched and unmatched_question_actionable:
        reason = "question translator returned matched=false but a plausibly related source-backed outcome candidate exists"
        if conclusion_is_false_placeholder:
            reason += " (protocol bool-false placeholder)"
        out["question"].append({"source": "translation", "reason": reason})
    for reason in question_structural_reasons:
        out["question"].append({"source": "structural_validation", "reason": str(reason)})

    return {phase: entries for phase, entries in out.items() if entries}


def build_direct_phase2_refine_addendum(phase: str, *, verifier_ran: bool = True) -> str:
    """Addendum for verifier-first fallback refinement of scenario/question.

    Used only when Phase 3 ran but yielded no policy-rule target. It therefore
    does not claim that the policy rules were already audited or that they are
    correct; it merely says the solver could not localize a policy atom and the
    phase-local diagnostics are the narrowest actionable signal available.
    """
    if phase not in ("scenario", "question"):
        raise bench_errors.BenchConfigError(f"ERROR: unknown phase {phase!r}")
    phase_hint = (
        "Check asserted facts, polarity, group instantiations, and whether an action/outcome "
        "was incorrectly asserted as a scenario fact."
        if phase == "scenario"
        else
        "Check matched, the selected outcome, polarity/speech act, qualifiers, and whether "
        "the policy vocabulary can represent the asked claim at all."
    )
    return (
        f"\n\n{'=' * 72}\n\n"
        f"ADDENDUM — verifier-first refine {phase}\n\n" +
        (("The benchmark runner DID execute Phase 3 on the typed candidate translation, "
          "even though translation diagnostics required the final answer to abstain. "
          "That solver run did not identify a policy rule to revise via a SAT "
          "countermodel or UNSAT core. ") if verifier_ran else
         "The verifier was skipped because the unmatched constant is a protocol placeholder, "
         "not a question target. There is no solver evidence. ") +
        "Therefore refine only this translation phase, "
        "using INPUT.refine_diagnostics as the reason for review. Do not rewrite the "
        "policy and do not try to force a particular solver answer.\n\n"
        f"{phase_hint}\n\n"
        f"INPUT.existing_{phase} is the exact previous JSON. Return the FULL corrected "
        f"{phase} object in exactly the schema defined above. If it is already the most "
        "faithful representable translation, return it unchanged. Do not invent symbols "
        "or fields. Write JSON only into "
        f"refine_{phase}.json — no markdown or commentary.\n"
    )


def write_direct_phase2_refine_bundle(
    bundle_dir: Path,
    *,
    phase: str,
    diagnostics: list[dict[str, str]],
    proposal_id: str,
    verifier_ran: bool = True,
) -> dict[str, Any]:
    """Emit a direct refine_scenario/refine_question pack, with truthful solver context.

    The original phase prompt is reused verbatim, then the verifier-first
    addendum above is appended. No scenario is exposed to question refinement
    and no question is exposed to scenario refinement beyond what the original
    isolated phase prompt already contained.
    """
    if phase not in ("scenario", "question"):
        raise bench_errors.BenchConfigError(f"ERROR: unknown phase {phase!r}")
    bundle_dir = Path(bundle_dir)
    content_path = bundle_dir / f"{phase}.json"
    if not frontier_bundle._phase_filled(content_path):
        raise bench_errors.BenchConfigError(f"ERROR: {content_path} is missing or still a placeholder.")
    original_system_prompt, original_payload = phase_fills._split_phase_prompt_file(bundle_dir, phase)
    existing_content = workfiles._read_json_maybe_fenced(content_path)
    refine_phase = f"refine_{phase}"
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=refine_phase,
        system_prompt=original_system_prompt + build_direct_phase2_refine_addendum(phase, verifier_ran=verifier_ran),
        user_payload={
            **original_payload,
            "translator_id": original_payload.get("translator_id") or "arc_bench_t0",
            "proposal_id": proposal_id,
            f"existing_{phase}": existing_content,
            "refine_diagnostics": diagnostics,
        },
        previous_prompt_sha256=(prev_phases.get(refine_phase) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, refine_phase: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _store_pending_phase2_refinement(
    bundle_dir: Path, diagnostics: dict[str, list[dict[str, str]]]
) -> None:
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    if diagnostics:
        manifest["pending_phase2_refinement"] = diagnostics
    else:
        manifest.pop("pending_phase2_refinement", None)
    frontier_bundle._save_manifest(Path(bundle_dir), manifest)


def _load_pending_phase2_refinement(
    bundle_dir: Path,
) -> dict[str, list[dict[str, str]]]:
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    raw = manifest.get("pending_phase2_refinement") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[dict[str, str]]] = {}
    for phase in ("scenario", "question"):
        entries = raw.get(phase)
        if isinstance(entries, list) and entries:
            out[phase] = [e for e in entries if isinstance(e, dict)]
    return out


def _clear_pending_phase2_refinement(bundle_dir: Path) -> None:
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    if "pending_phase2_refinement" in manifest:
        manifest.pop("pending_phase2_refinement", None)
        frontier_bundle._save_manifest(Path(bundle_dir), manifest)


def _store_pending_policy_refinement(bundle_dir: Path, fragment_texts: Any) -> None:
    """Persist policy-only unsupported targets behind a higher-priority audit.

    SAT-suspect refinement and UNSAT-core audit run first. If they keep the
    current atoms unchanged, these retained policy source units are the next
    refinement stage before scenario/question translation is revisited.
    """
    texts = list(dict.fromkeys(
        str(value or "").strip() for value in (fragment_texts or ())
        if str(value or "").strip()
    ))
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    if texts:
        manifest["pending_policy_refinement"] = {
            "target_type": "unsupported_fragment",
            "texts": texts,
        }
    else:
        manifest.pop("pending_policy_refinement", None)
    frontier_bundle._save_manifest(Path(bundle_dir), manifest)


def _load_pending_policy_refinement(bundle_dir: Path) -> list[str]:
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    raw = manifest.get("pending_policy_refinement") or {}
    if not isinstance(raw, dict):
        return []
    texts = raw.get("texts") or []
    if not isinstance(texts, list):
        return []
    return list(dict.fromkeys(
        str(value or "").strip() for value in texts if str(value or "").strip()
    ))


def _clear_pending_policy_refinement(bundle_dir: Path) -> None:
    manifest = frontier_bundle._load_manifest(Path(bundle_dir))
    if "pending_policy_refinement" in manifest:
        manifest.pop("pending_policy_refinement", None)
        frontier_bundle._save_manifest(Path(bundle_dir), manifest)


def _policy_text_from_formalize_pack(bundle_dir: Path) -> str:
    """Recover only the original policy source from the isolated Phase-1 pack."""
    try:
        _system, payload = phase_fills._split_phase_prompt_file(Path(bundle_dir), "formalize_car")
    except Exception:
        return ""
    return str(payload.get("text") or "") if isinstance(payload, dict) else ""
