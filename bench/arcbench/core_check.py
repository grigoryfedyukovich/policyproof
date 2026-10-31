"""Core-check bundle construction and consumption."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import (
    action_identity_review,
    answer_gates,
    atom_coercion,
    bench_errors,
    console,
    deontic_axioms,
    frontier_bundle,
    phase_fills,
    workfiles,
)

# ── Core check: re-validate the encoding of the rules behind a yes/no ──────
#
# Extension of refine mode. The refine_car signals (suspect rules, guard
# discharge) look for encodings that are probably wrong *because the verdict
# looks wrong*. This one runs when the solver reached a DEFINITE answer, i.e.
# found an UNSAT query:
#
#   Finding.VALID      Rules ∧ P ∧ ¬C  UNSAT  -> "yes"   (core: rules entailing C)
#   Finding.INVALID    Rules ∧ P ∧  C  UNSAT  -> "no"    (core: rules excluding C)
#
# verify_claim already returns a minimized, independently rechecked unsat core
# in Evidence.sufficient_rule_ids: the exact rules the answer depends on. Those
# rules are load-bearing, so a mis-encoded one turns a sound proof into a wrong
# answer. We map each core rule back to the CAR atom that produced it and ask a
# model to audit exactly those atoms against the source text, and to fix them
# if they are unfaithful. Unlike refine_car (which is handed a symptom), this
# pack also carries the policy text, because faithfulness can only be judged
# against the source. It deliberately does NOT carry scenario, question, or the
# answer, so the audit cannot be steered toward or away from a verdict.

CORE_CHECK_PHASE = "core_check"
ACTION_IDENTITY_PHASE = "refine_action_identity"
SCENARIO_GROUNDING_PHASE = "refine_scenario_grounding"
POLICY_MATERIALITY_PHASE = "refine_policy_materiality"
PROOF_TRUST_PHASE = "refine_proof_trust"
TARGET_FIDELITY_PHASE = "refine_target_fidelity"
# Step 23 supersedes the combined Step-22 LLM proof-trust runtime.  Keep the
# old helpers/schema for history compatibility and archived reviews, but do not
# emit or consume new Step-22 packs in current refinement rounds.
_LEGACY_STEP22_PROOF_TRUST_RUNTIME = False
# Step 24 also retires the separate Step-23 target-fidelity prompt. Keep the
# archived schema/helpers readable for history compatibility, but current
# rounds use deterministic target-structure checks plus core_check instead.
_LEGACY_STEP23_TARGET_FIDELITY_RUNTIME = False
# Step 24 retires action-identity as an active refinement phase. Historical
# reviews remain readable under refinement_history, but a stale top-level fill
# must never abort a current benchmark run or influence the consolidated trust
# decision. Current runs may still print diagnostic action-neighbor candidates.
_LEGACY_ACTION_IDENTITY_RUNTIME = False


def build_core_check_prompt() -> str:
    """System prompt for the core_check phase (see block comment above)."""
    return (
        "You are an independent reviewer of a policy ENCODING. A policy text "
        "was translated into CAR atoms (condition / action / relation), which "
        "were compiled deterministically into logic rules. A solver then "
        "derived a definite answer from a small set of those rules (an "
        "unsat core). Every rule in that set is load-bearing: if one of them "
        "misstates the policy text, the answer can be wrong even though the "
        "logic is sound.\n\n"
        "Your task: for each rule in the core, decide whether it faithfully "
        "encodes what policy_text says, and fix the encoding if it does not.\n\n"
        "You will be given, in INPUT:\n"
        "  - policy_text: the source the atoms were extracted from. It is the "
        "ONLY authority on what the policy says.\n"
        "  - core_rules: the load-bearing rules. Each has rule_id, atom_index "
        "(0-based position in existing_atoms.atoms, or null if it could not "
        "be determined), atom (exactly as submitted) and compiled_rule (the "
        "logic that atom compiled to).\n"
        "  - background_axioms: possibly empty. Solver-side may/must/must_not "
        "exclusion axioms that were also used in the proof. Listed for "
        "completeness; do not review them.\n"
        "  - outcome: the outcome expression the proof decided. Context only.\n"
        "  - existing_atoms: the full CAR object. If it includes scope_definitions, "
        "return the complete scope_definitions alongside atoms; never omit governing conditions.\n\n"
        "You are NOT told the scenario, the question or the answer, and must "
        "not try to reconstruct them. Judge each rule against policy_text "
        "alone. Never change an encoding to make some outcome more or less "
        "likely; change it only when policy_text clearly contradicts or "
        "omits something the atom asserts.\n\n"
        "How a relation compiles (C = the atom's condition after polarity, "
        "A = its action):\n"
        "  - necessary:  NOT C IMPLIES NOT A. C is required for A. It does "
        "NOT by itself grant A. Use for \"only if\", \"must\", \"need\", "
        "\"required\".\n"
        "  - enables:    C IMPLIES A. C alone is enough for A; other routes to "
        "A may exist. Use for \"if\", \"can ... if\", \"eligible when\".\n"
        "  - obligation: same as enables.\n"
        "  - prohibits:  C IMPLIES NOT A. (If the action's modality is "
        "must_not the action symbol already means the ban, and it compiles to "
        "C IMPLIES that must_not symbol.)\n"
        "  - exception:  NOT C IMPLIES A. A holds unless C holds.\n"
        "  - alternative: NOT C IMPLIES A. The raw fact is always negated, "
        "whatever the stated polarity.\n"
        "  - polarity \"negative\" makes C the negation of the stated fact.\n"
        "  - Separate atoms with the same action are independent alternatives "
        "(any one suffices under enables). If the text requires ALL of several "
        "conditions together, they must be ONE atom whose condition states the "
        "conjunction.\n\n"
        "For each rule in core_rules check:\n"
        "  1. Grounding: does policy_text actually say this? Find the "
        "supporting passage.\n"
        "  2. Relation: is necessary / enables / prohibits / exception / "
        "alternative / obligation the right one for that passage? Confusing "
        "necessary with enables is the most damaging mistake: it either "
        "invents a grant or drops a requirement.\n"
        "  3. Condition: right polarity? Complete (no required conjunct "
        "dropped) and not too narrow or too broad? Alternatives merged into "
        "one, or a required conjunction split into several?\n"
        "  4. Action: right outcome, right subject, right modality "
        "(may / must / must_not), and scope qualifiers (time limits, amounts, "
        "\"only\", \"unless\") kept?\n"
        "  5. Overriding text: does policy_text state an exception, "
        "qualification or priority that restricts this rule but that no atom "
        "in existing_atoms encodes?\n\n"
        "Editing rules:\n"
        "  - Revise only atoms that fail a check above, and only with the "
        "smallest change that makes them faithful to policy_text.\n"
        "  - You may add an atom when check 5 finds text that no atom "
        "encodes. Do not add atoms for anything else.\n"
        "  - Leave every other atom EXACTLY as it was, byte-for-byte. No "
        "stylistic or speculative changes.\n"
        "  - If every core rule is faithful, return existing_atoms.atoms "
        "unchanged.\n"
        "  - When unsure, mark the rule \"uncertain\" and leave its atom "
        "unchanged.\n\n"
        "Output: ONE JSON object, no markdown fences, no text outside it:\n"
        "{\n"
        "  \"reviews\": [\n"
        "    {\"rule_id\": \"...\", \"atom_index\": 0, "
        "\"verdict\": \"faithful\" | \"revise\" | \"uncertain\",\n"
        "     \"evidence\": \"shortest quote from policy_text that bears on "
        "this rule\",\n"
        "     \"issue\": \"what is wrong, or empty string if faithful\"}\n"
        "  ],\n"
        "  \"atoms\": [ ...the FULL atom list, same shape as "
        "existing_atoms.atoms, with any fixes applied... ]\n"
        "}\n"
        "Give exactly one review per entry in core_rules. Return the full "
        "atom list, not a diff. Include the complete scope_definitions alongside atoms "
        "when present in existing_atoms; preserve or explicitly source-revise them. "
        "Write JSON only into core_check.json."
    )


def identify_core_rules(
    *,
    finding_value: str,
    core_rule_ids: tuple[str, ...] | list[str] = (),
) -> dict[str, Any] | None:
    """Decide whether an UNSAT-based yes/no was reached and, if so, which
    rules it rests on. Pure function -- no I/O.

    Returns None when the solver reached no definite answer. Otherwise
    {"decision": "yes"|"no", "rule_ids": [...], "axiom_ids": [...]}, where
    rule_ids are the unsat-core policy rules in core order and axiom_ids the
    verification-only deontic axioms that were also in the core (they are not
    atoms and cannot be mis-encoded by the formalizer).
    """
    if finding_value == "VALID":
        decision, raw_ids = "yes", core_rule_ids
    elif finding_value == "INVALID":
        decision, raw_ids = "no", core_rule_ids
    else:
        return None
    ids = [str(rid) for rid in dict.fromkeys(raw_ids) if rid]
    return {
        "decision": decision,
        "rule_ids": [rid for rid in ids if not rid.startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)],
        "axiom_ids": [rid for rid in ids if rid.startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)],
    }


def map_rule_ids_to_atom_indices(raw_atoms: list[Any]) -> dict[str, int]:
    """Map compiled rule ids back to positions in formalize_car.json's atoms.

    compose_envelope_from_atoms numbers rules r-001, r-002, ... in atom order,
    counting only atoms that carry BOTH a condition and an action (condition-
    only atoms declare a fact, action-only atoms become unsupported
    fragments; neither yields a rule). Rules later dropped (unconditional
    TRUE -> outcome) keep their number, so the numbering is stable.

    Atoms are parsed the way the consume path parses them: as submitted when
    valid, otherwise through _coerce_atom_dict, with unsalvageable atoms
    dropped. That keeps the count aligned with the module that was actually
    verified. Returned indices are positions in the ORIGINAL raw list.
    """
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    mapping: dict[str, int] = {}
    rule_n = 0
    for index, raw in enumerate(raw_atoms or []):
        try:
            atom = AtomEnvelope.model_validate(raw)
        except ValidationError:
            coerced = atom_coercion._coerce_atom_dict(raw)
            if coerced is None:
                continue
            try:
                atom = AtomEnvelope.model_validate(coerced)
            except ValidationError:
                continue
        if atom.condition is not None and atom.action is not None:
            rule_n += 1
            mapping[f"r-{rule_n:03d}"] = index
    return mapping


def _expected_rule_name(atom: Any) -> str | None:
    """The Rule.name compose_envelope_from_atoms gives a condition+action atom.

    Boolean-tree CAR conditions intentionally have no ``label`` field; the
    compiler names those rules with the literal ``Boolean condition``.  The
    old mapper returned ``None`` for exactly those atoms, which made many
    perfectly traceable core rules look unmappable and weakened downstream
    proof audits.
    """
    if not isinstance(atom, dict):
        return None
    cond, act = atom.get("condition"), atom.get("action")
    if not isinstance(cond, dict) or not isinstance(act, dict):
        return None
    label_a = act.get("label")
    if not isinstance(label_a, str):
        return None
    label_c = cond.get("label") or "Boolean condition"
    if not isinstance(label_c, str):
        return None
    # Keep this byte-for-byte aligned with compose_envelope_from_atoms().
    # The compiler stores the full rule name.  Truncating here made long but
    # otherwise perfectly traceable rules appear unmappable in proof audits.
    return label_c + " / " + label_a


def build_core_rule_entries(
    *,
    core_rule_ids: list[str],
    rules_by_id: dict[str, Any],
    raw_atoms: list[Any],
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """One INPUT.core_rules entry per core rule: id, atom position (verified
    against the rule's name, else null), the atom as submitted, and the rule
    as compiled. Rules missing from rules_by_id are skipped."""
    from app.dsl.renderer import render_rule  # noqa: PLC0415

    mapping = map_rule_ids_to_atom_indices(raw_atoms)
    entries: list[dict[str, Any]] = []
    for rid in core_rule_ids:
        rule = rules_by_id.get(rid)
        if rule is None:
            continue
        index = mapping.get(rid)
        atom = raw_atoms[index] if index is not None and index < len(raw_atoms) else None
        if atom is not None and _expected_rule_name(atom) != getattr(rule, "name", None):
            # Numbering drifted (or the atom was coerced into something
            # different): do not claim a position we cannot verify.
            index, atom = None, None
        compiled = "\n".join(
            line for line in render_rule(rule, name_map).splitlines()
            if not line.startswith("SOURCE ")
        )
        entries.append({
            "rule_id": rid,
            "atom_index": index,
            "atom": atom,
            "compiled_rule": compiled,
        })
    return entries


def write_core_check_bundle(
    bundle_dir: Path,
    *,
    existing_atoms_payload: Any,
    policy_text: str,
    outcome: str,
    core_rules: list[dict[str, Any]],
    background_axioms: list[str],
    proposal_id: str,
    decision: str,
) -> dict[str, Any]:
    """Write core_check.prompt.txt + placeholder core_check.json + an isolated
    <item>_core_check.zip and record it in manifest.json."""
    bundle_dir = Path(bundle_dir)
    manifest = frontier_bundle._load_manifest(bundle_dir)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        "policy_text": policy_text,
        "outcome": outcome,
        "core_rules": core_rules,
        "background_axioms": background_axioms,
        "existing_atoms": existing_atoms_payload,
    }
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=CORE_CHECK_PHASE,
        system_prompt=build_core_check_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(CORE_CHECK_PHASE) or {}).get("prompt_sha256"),
    )
    pack = {
        **pack,
        "decision": decision,
        "core_rule_ids": [entry["rule_id"] for entry in core_rules],
    }
    manifest["phases"] = {**prev_phases, CORE_CHECK_PHASE: pack}
    manifest["query_guided_refinement"] = {
        "enabled": True,
        "source": "verifier_unsat_core",
        "current_verdict_pre_refinement": True,
        "scores_after_apply_are_adaptive": True,
    }
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def core_check_risk_reasons(
    *,
    core_rules: list[dict[str, Any]],
    conclusion_expr: Any,
    source_candidates: Any = (),
) -> list[str]:
    """Return deterministic reasons a definite-answer core deserves LLM audit.

    Refinement is intentionally selective: a plain, mapped ``enables`` CAR
    rule with one ordinary condition and a directly source-backed query target
    is treated as low risk.  We audit shapes that have historically been more
    error-prone (necessity/other relation force, guards/exceptions, missing
    atom mapping, condition text leaking into the action, or a question that
    reached the action through a generated modal sibling).  This changes only
    whether a core-check *pack* is emitted; it never changes the solver result.
    """
    reasons: list[str] = []

    source_set = {str(x) for x in (source_candidates or ()) if x}
    for sid in answer_gates._conclusion_symbol_ids(conclusion_expr):
        if sid in source_set:
            continue
        split = deontic_axioms._deontic_split(sid)
        if split is None:
            continue
        _modality, stem = split
        if any(
            (candidate_split := deontic_axioms._deontic_split(candidate)) is not None
            and candidate_split[1] == stem
            for candidate in source_set
        ):
            reasons.append(f"query target {sid} is a modal sibling, not a source-backed sink")

    suspicious_action = re.compile(
        r"\b(?:if|when|unless|only\s+if|provided\s+that|because|"
        r"usually|normally|generally|typically)\b",
        re.I,
    )
    for entry in core_rules:
        rid = str(entry.get("rule_id") or "?")
        atom = entry.get("atom")
        if not isinstance(atom, dict):
            reasons.append(f"{rid}: core rule cannot be mapped back to its CAR atom")
            continue

        relation = atom.get("relation")
        if relation != "enables":
            reasons.append(f"{rid}: relation {relation!r} is not a plain enables rule")

        if atom.get("guard"):
            reasons.append(f"{rid}: rule has an explicit guard")
        if atom.get("exceptions"):
            reasons.append(f"{rid}: rule has explicit exception(s)")

        action = atom.get("action") or {}
        label = str(action.get("label") or "") if isinstance(action, dict) else ""
        if label and suspicious_action.search(label):
            reasons.append(f"{rid}: action text still contains condition/default language")

        condition = atom.get("condition") or {}
        if isinstance(condition, dict):
            expr = condition.get("expression")
            if isinstance(expr, dict) and expr.get("op") == "implies":
                reasons.append(f"{rid}: condition itself is an implication")

    return list(dict.fromkeys(reasons))


def maybe_write_core_check_bundle(
    bundle_dir: Path,
    *,
    module: Any,
    verify_module: Any,
    conclusion_expr: Any,
    name_map: dict[str, str] | None,
    evidence_text: str,
    proposal_id: str,
    finding_value: str,
    core_rule_ids: tuple[str, ...] | list[str] = (),
    refine_car_written: bool = False,
    source_candidates: Any = (),
    audit_all: bool = False,
) -> dict[str, Any] | None:
    """Entry point main() calls under --refine-bundle, after the verdict's
    solver work is done. Writes the core_check pack when the solver reached a
    definite yes/no; otherwise prints why not and returns None.

    refine_car_written: a refine_car pack found a concrete problem this run,
    and both packs are edits of the same formalize_car.json, so it goes first
    (rules-first ordering); after committing refinement, a fresh refine round can
    audit the core of the revised encoding.
    """
    from app.dsl.renderer import render_expr, render_rule  # noqa: PLC0415

    found = identify_core_rules(
        finding_value=finding_value,
        core_rule_ids=core_rule_ids,
    )
    if found is None:
        print("  Core check: no definite yes/no from the solver — nothing to audit.")
        return None
    if refine_car_written:
        print(
            "  Core check: deferred — refine_car already flagged rule(s) this run. "
            "Apply policy refinement with --apply-refine-car, fill the rebuilt Phase-2 packs, then --apply-refine-all."
        )
        return None
    if not found["rule_ids"]:
        print("  Core check: the unsat core contains no formalized policy rules — nothing to audit.")
        return None

    bundle_dir = Path(bundle_dir)
    existing_atoms_payload = workfiles._read_json_maybe_fenced(bundle_dir / "formalize_car.json")
    raw_atoms = (
        existing_atoms_payload.get("atoms")
        if isinstance(existing_atoms_payload, dict) else None
    )
    if not isinstance(raw_atoms, list):
        raw_atoms = []
    rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
    core_rules = build_core_rule_entries(
        core_rule_ids=found["rule_ids"],
        rules_by_id=rules_by_id,
        raw_atoms=raw_atoms,
        name_map=name_map,
    )
    if not core_rules:
        print("  Core check: no core rule could be resolved in the composed module — skipped.")
        return None

    risk_reasons = core_check_risk_reasons(
        core_rules=core_rules,
        conclusion_expr=conclusion_expr,
        source_candidates=source_candidates,
    )
    if not audit_all and not risk_reasons:
        print(
            "  Core check: skipped — definite answer rests only on low-risk, "
            "direct source-backed enables rule(s)."
        )
        return None
    if risk_reasons:
        print("  Core-check risk:")
        for reason in risk_reasons:
            print(f"    - {reason}")
    elif audit_all:
        print("  Core-check risk: none; auditing because --core-check-all was requested.")

    axiom_by_id = {rule.rule_id: rule for rule in getattr(verify_module, "rules", ()) or ()}
    background_axioms = [
        "\n".join(
            line for line in render_rule(axiom_by_id[aid], name_map).splitlines()
            if not line.startswith("SOURCE ")
        )
        for aid in found["axiom_ids"] if aid in axiom_by_id
    ]
    pack = write_core_check_bundle(
        bundle_dir,
        existing_atoms_payload=existing_atoms_payload,
        policy_text=evidence_text,
        outcome=render_expr(conclusion_expr, name_map=name_map),
        core_rules=core_rules,
        background_axioms=background_axioms,
        proposal_id=proposal_id,
        decision=found["decision"],
    )
    print(
        f"  Core check: '{found['decision']}' rests on {len(core_rules)} rule(s); "
        "writing an encoding audit for them"
    )
    for entry in core_rules:
        where = (
            f"atom #{entry['atom_index']}" if entry["atom_index"] is not None
            else "atom position unknown"
        )
        print(f"    - {entry['rule_id']} ({where})")
    print(f"  Core-check zip:  {pack['zip']}")
    print("  Fill:            core_check.json (core-check application remains a separate audit path)")
    return pack


def _retire_unwritten_refine_fills(bundle_dir: Path, written: set[str]) -> None:
    """--refine-bundle is a fresh diagnostic round. A Stage-1 pack (refine_car
    or core_check) that this round did NOT regenerate belongs to an earlier
    round, so a fill sitting in it must not be applied against today's
    atoms/verdict: reset it to a placeholder."""
    for phase in ("refine_car", CORE_CHECK_PHASE, ACTION_IDENTITY_PHASE, SCENARIO_GROUNDING_PHASE, POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question"):
        path = Path(bundle_dir) / f"{phase}.json"
        if phase in written:
            continue
        if phase == ACTION_IDENTITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "action_identity_preview.json"
            zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                console.warn(
                    "Retiring stale top-level action-identity generation; any remaining "
                    "refine_action_identity artifacts after this run are current."
                )
                action_identity_review._archive_action_identity_generation(
                    Path(bundle_dir), bucket="stale-action-identity"
                )
            continue
        if phase == SCENARIO_GROUNDING_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "scenario_grounding_preview.json"
            zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                console.warn(
                    "Retiring stale top-level scenario-grounding generation; any remaining "
                    "refine_scenario_grounding artifacts after this run are current."
                )
                action_identity_review._archive_scenario_grounding_generation(
                    Path(bundle_dir), bucket="stale-scenario-grounding"
                )
            continue
        if phase == POLICY_MATERIALITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "policy_materiality_preview.json"
            zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                console.warn(
                    "Retiring stale top-level policy-materiality generation; any remaining "
                    "refine_policy_materiality artifacts after this run are current."
                )
                action_identity_review._archive_policy_materiality_generation(
                    Path(bundle_dir), bucket="stale-policy-materiality"
                )
            continue
        if phase == PROOF_TRUST_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "proof_trust_preview.json"
            zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                console.warn(
                    "Retiring stale top-level proof-trust generation; any remaining "
                    "refine_proof_trust artifacts after this run are current."
                )
                action_identity_review._archive_proof_trust_generation(
                    Path(bundle_dir), bucket="stale-proof-trust"
                )
            continue
        if phase == TARGET_FIDELITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "target_fidelity_preview.json"
            zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                console.warn(
                    "Retiring stale top-level target-fidelity generation; any remaining "
                    "refine_target_fidelity artifacts after this run are current."
                )
                action_identity_review._archive_target_fidelity_generation(
                    Path(bundle_dir), bucket="stale-target-fidelity"
                )
            continue
        if frontier_bundle._phase_filled(path):
            console.warn(
                f"{path.name} holds a fill from an earlier round that this run did "
                "not regenerate; resetting it so a later refinement application cannot apply it."
            )
            frontier_bundle._write_phase_placeholder(path, force=True)


def _atom_diff_summary(existing: list[Any], refined: list[Any]) -> tuple[list[int], str]:
    """(indices of changed atoms when the lengths match, one-line summary)."""
    if len(existing) != len(refined):
        return [], f"atom count {len(existing)} -> {len(refined)}"
    changed = [i for i, (a, b) in enumerate(zip(existing, refined)) if a != b]
    return changed, f"atom(s) changed at index {changed}"


def _apply_core_check(
    bundle_dir: Path,
    *,
    existing_atoms: Any,
    apply_changed: Any,
) -> dict[str, Any]:
    """Apply a filled core_check.json.

    Unchanged atoms: the audit confirmed the core encoding. The caller may then
    emit phase-2 refinement packs if the verifier-first run stored question or
    scenario translation diagnostics. Changed atoms: same as refine_car Branch A
    (apply_changed callback).
    The reviews are archived to core_check.reviews.json either way.
    """
    core_path = bundle_dir / f"{CORE_CHECK_PHASE}.json"
    raw = workfiles._read_json_maybe_fenced(core_path)
    atoms = raw.get("atoms") if isinstance(raw, dict) else None
    if not isinstance(atoms, list):
        raise bench_errors.BenchConfigError(f"ERROR: {core_path} has no 'atoms' list.")
    reviews = raw.get("reviews") if isinstance(raw.get("reviews"), list) else []
    (bundle_dir / "core_check.reviews.json").write_text(
        json.dumps({"reviews": reviews}, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    print("  Core-check reviews:")
    for review in reviews:
        if not isinstance(review, dict):
            continue
        issue = str(review.get("issue") or "").strip()
        print(
            f"    - {review.get('rule_id', '?')}: {review.get('verdict', '?')}"
            + (f" — {issue}" if issue else "")
        )
    flagged = [
        r for r in reviews if isinstance(r, dict) and r.get("verdict") == "revise"
    ]

    current_car = workfiles._read_json_maybe_fenced(bundle_dir / "formalize_car.json")
    if atoms == existing_atoms and raw.get("scope_definitions", []) == current_car.get("scope_definitions", []):
        if flagged:
            console.warn(
                f"{len(flagged)} rule(s) were marked 'revise' but atoms were returned "
                "unchanged; treating the encoding as unchanged."
            )
        print("  Core encoding confirmed: atoms identical to formalize_car.json.")
        print("  Nothing to apply; the verdict's rules were audited and kept.")
        return {"stage": "core_confirmed", "reviews": reviews}

    _, summary = _atom_diff_summary(existing_atoms or [], atoms)
    print(f"  Core check revised the encoding ({summary}).")
    try:
        _, sent = phase_fills._split_phase_prompt_file(bundle_dir, CORE_CHECK_PHASE)
        audited = {
            e.get("atom_index") for e in sent.get("core_rules") or []
            if isinstance(e, dict) and e.get("atom_index") is not None
        }
    except bench_errors.BenchConfigError:
        audited = set()
    changed, _ = _atom_diff_summary(existing_atoms or [], atoms)
    outside = [i for i in changed if audited and i not in audited]
    if outside:
        console.warn(
            f"atom(s) {outside} changed but were not behind a core rule; the prompt "
            "only allows that for text no atom encodes. Review before trusting."
        )
    if not flagged:
        console.warn("atoms changed but no review has verdict 'revise'; reviewing the diff is advised.")
    result = apply_changed(atoms, CORE_CHECK_PHASE)
    return {**result, "source": CORE_CHECK_PHASE, "reviews": reviews}
