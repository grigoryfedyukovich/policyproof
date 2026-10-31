"""Action-identity review prompts, validation, previews and archives."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import bench_errors, core_check, frontier_bundle, question_match, refine_apply


def build_refine_action_identity_prompt() -> str:
    return """You review semantic relations between pairs of already-formalized policy outcomes.

This is an identity/decomposition task only. Do not add, remove, or rewrite policy rules. Do not decide whether the policy answer should be yes or no. INPUT.candidates contains pairs selected mechanically because their current action_ids differ but their source-backed meanings may be related.

For every candidate, classify relation as exactly one of:
  - equivalent_proposition: the two symbols are interchangeable propositions: same actor, SAME modality, same governed act/object, and materially the same scope/qualifiers. Replacing one symbol with the other in a rule would preserve meaning.
  - same_action_family: same actor and governed act/object and materially the same scope, but the symbols differ in modality (for example permission versus prohibition). No extra time limit, subtype, actor restriction, object restriction, eligibility condition, or exception is embedded in only one symbol.
  - same_action_constrained: same core governed action, but at least one symbol is narrower or qualified by a time limit, subtype, actor/object restriction, eligibility condition, exception, or other condition. These are NOT interchangeable; the qualifier must remain explicit outside the core action identity.
  - distinct_action: related topic but a different governed act, direction, object, or role.
  - uncertain: source text is insufficient to decide safely.

Examples of distinctions to preserve conceptually: registering is not deregistering; applying is not appealing; viewing an account is not closing it; receiving a payment is not taking leave; paying is not claiming reimbursement. Surface paraphrases such as taking/getting time off can be equivalent_proposition only when their full scope is the same. A narrow subtype is not equivalent to its broader action (for example, appealing a parking fine is not interchangeable with appealing any decision). A phrase such as 'must not take time off after the birth' is same_action_constrained relative to a general 'may take time off', not equivalent_proposition. Before choosing equivalent_proposition, ask whether there is any source-consistent situation where one proposition could hold while the other does not; if yes, use same_action_constrained, distinct_action, or uncertain instead.

Return JSON only with this exact shape:
{"schema_version":"0.2","decisions":[{"query_symbol":"<copy>","neighbor_symbol":"<copy>","relation":"equivalent_proposition|same_action_family|same_action_constrained|distinct_action|uncertain","canonical":{"actor":"<short phrase or empty>","predicate":"<short phrase or empty>","object":"<short phrase or empty>"},"constraint_summary":"<brief qualifier difference, or empty>","reason":"<brief source-based explanation>"}]}

Requirements:
- Return exactly one decision for every INPUT candidate and no extra pairs.
- Copy query_symbol and neighbor_symbol exactly.
- canonical describes the shared core action for equivalent_proposition, same_action_family, and same_action_constrained; otherwise use empty strings.
- equivalent_proposition requires the SAME modality and no material qualifier/scope difference.
- same_action_family is for a modality difference only; if one side is narrower/qualified, use same_action_constrained.
- same_action_constrained must preserve the differing qualifier in constraint_summary.
- Conditions/restrictions belong outside canonical action identity.
- Use INPUT source excerpts when present; otherwise use the rendered query_rules / neighbor_rule text. Do not classify from symbol-name similarity alone.
- Before equivalent_proposition, actively try to construct a source-consistent case where one proposition holds and the other does not. If such a case exists, they are not equivalent.
- Do not infer a desired solver verdict.
"""


def write_refine_action_identity_bundle(
    bundle_dir: Path,
    *,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write an isolated semantic action-identity review pack."""
    if not candidates:
        raise bench_errors.BenchConfigError("ERROR: action-identity pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    payload = {
        "proposal_id": proposal_id,
        "candidates": candidates,
    }
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=core_check.ACTION_IDENTITY_PHASE,
        system_prompt=build_refine_action_identity_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(core_check.ACTION_IDENTITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, core_check.ACTION_IDENTITY_PHASE: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack


def _validate_action_identity_review(
    payload: Any,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate a v0.2 action-identity review against the current candidate set.

    v0.2 deliberately separates exact proposition equivalence from sharing a
    core action with modality/constraint differences.  Only exact equivalence
    is safe for Boolean reference substitution; same-action relations are kept
    distinct for the dry-run compiler.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.2":
        raise bench_errors.BenchConfigError(
            "ERROR: refine_action_identity.json must be an object with schema_version='0.2'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise bench_errors.BenchConfigError(
            "ERROR: refine_action_identity.json must contain a decisions array."
        )

    expected = {
        (str(row.get("query_symbol") or ""), str(row.get("neighbor_symbol") or ""))
        for row in candidates
    }
    candidate_by_pair = {
        (str(row.get("query_symbol") or ""), str(row.get("neighbor_symbol") or "")): row
        for row in candidates
    }
    if len(expected) != len(candidates):
        raise bench_errors.BenchConfigError(
            "ERROR: internal action-identity candidate set contains duplicate symbol pairs; "
            "re-run --refine-bundle with the current runner."
        )

    allowed = {
        "equivalent_proposition",
        "same_action_family",
        "same_action_constrained",
        "distinct_action",
        "uncertain",
    }
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise bench_errors.BenchConfigError(
                f"ERROR: refine_action_identity decision #{index + 1} must be an object."
            )
        pair = (
            str(item.get("query_symbol") or ""),
            str(item.get("neighbor_symbol") or ""),
        )
        if pair not in expected:
            raise bench_errors.BenchConfigError(
                "ERROR: stale/unknown action-identity decision pair: "
                f"{pair[0]!r} vs {pair[1]!r}. Re-run --refine-bundle and refill the pack."
            )
        if pair in seen:
            raise bench_errors.BenchConfigError(
                "ERROR: duplicate action-identity decision pair: "
                f"{pair[0]!r} vs {pair[1]!r}."
            )
        seen.add(pair)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise bench_errors.BenchConfigError(
                f"ERROR: invalid action-identity relation {relation!r} for {pair[0]} vs {pair[1]}."
            )
        canonical = item.get("canonical")
        if not isinstance(canonical, dict):
            raise bench_errors.BenchConfigError(
                f"ERROR: canonical must be an object for {pair[0]} vs {pair[1]}."
            )
        canon = {
            "actor": str(canonical.get("actor") or "").strip(),
            "predicate": str(canonical.get("predicate") or "").strip(),
            "object": str(canonical.get("object") or "").strip(),
        }
        semantic_relation = relation in {
            "equivalent_proposition", "same_action_family", "same_action_constrained"
        }
        constraint_summary = str(item.get("constraint_summary") or "").strip()
        candidate = candidate_by_pair[pair]
        qmod = str(candidate.get("query_modality") or "")
        nmod = str(candidate.get("neighbor_modality") or "")
        validation_warning = ""

        # Pair identity/protocol mismatches above remain hard errors.  Semantic
        # self-inconsistency inside an otherwise current review is fail-soft:
        # one bad LLM label must not drop the entire benchmark item.
        if semantic_relation and not canon["predicate"]:
            validation_warning = f"{relation} missing canonical.predicate"
        elif relation == "same_action_constrained" and not constraint_summary:
            validation_warning = "same_action_constrained missing constraint_summary"
        elif relation in {"equivalent_proposition", "same_action_family"} and constraint_summary:
            validation_warning = f"{relation} carried a scope/constraint summary"
        elif relation == "equivalent_proposition" and qmod and nmod and qmod != nmod:
            validation_warning = f"equivalent_proposition modality mismatch ({qmod} vs {nmod})"
        elif relation == "same_action_family" and qmod and nmod and qmod == nmod:
            validation_warning = "same_action_family used with identical modalities"

        if validation_warning:
            relation = "uncertain"
            canon = {"actor": "", "predicate": "", "object": ""}
            constraint_summary = ""
        elif not semantic_relation:
            # Non-semantic answers cannot carry canonicalization metadata.
            # Normalize harmless schema noise rather than aborting the item.
            canon = {"actor": "", "predicate": "", "object": ""}
            constraint_summary = ""
        elif relation != "same_action_constrained":
            # Only constrained relations may carry a scope-difference summary.
            constraint_summary = ""

        out.append({
            "query_symbol": pair[0],
            "neighbor_symbol": pair[1],
            "relation": relation,
            "canonical": canon,
            "constraint_summary": constraint_summary,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": validation_warning,
        })

    missing = sorted(expected - seen)
    if missing:
        preview = ", ".join(f"{a} vs {b}" for a, b in missing[:3])
        suffix = " ..." if len(missing) > 3 else ""
        raise bench_errors.BenchConfigError(
            "ERROR: refine_action_identity.json is incomplete; missing decision(s): "
            + preview + suffix
        )
    return out


def _archive_action_identity_generation(
    bundle_dir: Path, *, bucket: str = "stale-action-identity"
) -> None:
    """Move one top-level action-identity generation out of the live bundle.

    ``--refine-bundle`` is intended to be runnable from any prior state.  When
    candidate semantics change, stale identity prompts/answers/previews/zips
    must not remain at top level and masquerade as current work.
    """
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / refine_apply._REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{core_check.ACTION_IDENTITY_PHASE}.json",
        f"{core_check.ACTION_IDENTITY_PHASE}.prompt.txt",
        "action_identity_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.ACTION_IDENTITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_scenario_grounding_generation(
    bundle_dir: Path, *, bucket: str = "stale-scenario-grounding"
) -> None:
    """Move one top-level scenario-grounding review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / refine_apply._REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{core_check.SCENARIO_GROUNDING_PHASE}.json",
        f"{core_check.SCENARIO_GROUNDING_PHASE}.prompt.txt",
        "scenario_grounding_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.SCENARIO_GROUNDING_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_policy_materiality_generation(
    bundle_dir: Path, *, bucket: str = "stale-policy-materiality"
) -> None:
    """Move one top-level policy-materiality review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / refine_apply._REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{core_check.POLICY_MATERIALITY_PHASE}.json",
        f"{core_check.POLICY_MATERIALITY_PHASE}.prompt.txt",
        "policy_materiality_preview.json",
        "proof_trust_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.POLICY_MATERIALITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_proof_trust_generation(
    bundle_dir: Path, *, bucket: str = "stale-proof-trust"
) -> None:
    """Move one top-level Step-22 proof-trust review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / refine_apply._REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{core_check.PROOF_TRUST_PHASE}.json",
        f"{core_check.PROOF_TRUST_PHASE}.prompt.txt",
        "proof_trust_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.PROOF_TRUST_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_target_fidelity_generation(
    bundle_dir: Path, *, bucket: str = "stale-target-fidelity"
) -> None:
    """Move one top-level Step-23 target-fidelity review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / refine_apply._REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{core_check.TARGET_FIDELITY_PHASE}.json",
        f"{core_check.TARGET_FIDELITY_PHASE}.prompt.txt",
        "target_fidelity_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.TARGET_FIDELITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_legacy_action_identity_review(bundle_dir: Path) -> None:
    """Retire a pre-v0.2 identity review so a fresh v0.2 pack can be emitted."""
    _archive_action_identity_generation(
        bundle_dir, bucket="legacy-action-identity"
    )


def _rewrite_expr_symbol_refs(expr: Any, mapping: dict[str, str]) -> Any:
    """Return Expr with only REF symbol ids rewritten by ``mapping``."""
    if expr is None or not mapping:
        return expr
    from app.dsl.ast import Expr  # noqa: PLC0415

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            out = {k: walk(v) for k, v in value.items()}
            if out.get("op") == "ref":
                sid = str(out.get("symbol_id") or "")
                if sid in mapping:
                    out["symbol_id"] = mapping[sid]
            return out
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    raw = expr.model_dump(mode="json") if hasattr(expr, "model_dump") else expr
    return Expr.model_validate(walk(raw))


def build_action_identity_preview(
    module: Any,
    premise_expr: Any,
    conclusion_expr: Any,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a reversible relation-aware action-identity theory preview.

    ``equivalent_proposition`` is the only relation allowed to collapse Boolean
    symbol references. ``same_action_family`` may align action_id metadata across
    modalities but never aliases propositions. ``same_action_constrained`` is
    deliberately *not* applied to the theory: its qualifier must first be moved
    into a guard/condition/exception by a localized CAR repair.
    """
    from app.dsl.ast import SymbolDecl  # noqa: PLC0415
    from app.dsl.typecheck import validate_module  # noqa: PLC0415

    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if isinstance(d, SymbolDecl)
    }
    equivalent = [d for d in decisions if d.get("relation") == "equivalent_proposition"]
    family = [d for d in decisions if d.get("relation") == "same_action_family"]
    constrained = [d for d in decisions if d.get("relation") == "same_action_constrained"]
    merge_pairs = [*equivalent, *family]
    if not merge_pairs:
        return {
            "module": module,
            "premise": premise_expr,
            "conclusion": conclusion_expr,
            "equivalent_pairs": 0,
            "family_pairs": 0,
            "constrained_pairs": constrained,
            "components": [],
            "ref_mapping": {},
            "rewritten_refs": 0,
            "changed": False,
        }

    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for row in merge_pairs:
        a, b = row["query_symbol"], row["neighbor_symbol"]
        if a not in decl_by_sid or b not in decl_by_sid:
            raise bench_errors.BenchConfigError(
                f"ERROR: action-identity preview references undeclared symbol(s): {a}, {b}."
            )
        union(a, b)

    groups: dict[str, set[str]] = {}
    for sid in parent:
        groups.setdefault(find(sid), set()).add(sid)

    # A merge component may not contain a pair explicitly classified as
    # constrained/distinct/uncertain.  If it does, transitivity would silently
    # erase exactly the distinction that the semantic review preserved.
    non_merge = {
        frozenset((d["query_symbol"], d["neighbor_symbol"])): d["relation"]
        for d in decisions if d.get("relation") not in {
            "equivalent_proposition", "same_action_family"
        }
    }
    for members in groups.values():
        for pair, relation in non_merge.items():
            if pair.issubset(members):
                raise bench_errors.BenchConfigError(
                    "ERROR: inconsistent action-identity review: transitive merge component "
                    f"also contains an explicit {relation} pair {sorted(pair)}."
                )

    query_symbols = set(question_match._collect_symbol_ids(conclusion_expr))
    canonical_action_by_sid: dict[str, str] = {}
    component_rows: list[dict[str, Any]] = []

    for members in groups.values():
        symbols = sorted(members)
        query_members = [sid for sid in symbols if sid in query_symbols]
        action_candidates = [
            (0 if sid in query_members else 1,
             len(str(getattr(decl_by_sid[sid], "action_id", "") or "")),
             str(getattr(decl_by_sid[sid], "action_id", "") or ""), sid)
            for sid in symbols
        ]
        _, _, canonical_action_id, _ = min(action_candidates)
        if not canonical_action_id:
            raise bench_errors.BenchConfigError(
                "ERROR: action-family preview requires existing action_id metadata for "
                + ", ".join(symbols)
            )
        for sid in symbols:
            canonical_action_by_sid[sid] = canonical_action_id
        component_rows.append({
            "members": symbols,
            "query_members": sorted(query_members),
            "canonical_action_id": canonical_action_id,
        })

    # Only exact proposition equivalence can rewrite references.  Build a
    # separate equivalence relation so family-only links never collapse Bools.
    eq_parent: dict[str, str] = {}

    def eq_find(x: str) -> str:
        eq_parent.setdefault(x, x)
        while eq_parent[x] != x:
            eq_parent[x] = eq_parent[eq_parent[x]]
            x = eq_parent[x]
        return x

    def eq_union(a: str, b: str) -> None:
        ra, rb = eq_find(a), eq_find(b)
        if ra != rb:
            eq_parent[max(ra, rb)] = min(ra, rb)

    for row in equivalent:
        eq_union(row["query_symbol"], row["neighbor_symbol"])

    eq_groups: dict[str, set[str]] = {}
    for sid in eq_parent:
        eq_groups.setdefault(eq_find(sid), set()).add(sid)

    ref_mapping: dict[str, str] = {}
    for members in eq_groups.values():
        symbols = sorted(members)
        modalities = {str(getattr(decl_by_sid[sid], "modality", "") or "") for sid in symbols}
        if len(modalities) != 1:
            raise bench_errors.BenchConfigError(
                "ERROR: equivalent_proposition component spans multiple modalities: "
                + ", ".join(symbols)
            )
        qsame = sorted(sid for sid in symbols if sid in query_symbols)
        rep = qsame[0] if qsame else symbols[0]
        for sid in symbols:
            if sid != rep:
                ref_mapping[sid] = rep

    new_decls = []
    for decl in module.declarations:
        sid = str(getattr(decl, "symbol_id", "") or "")
        if sid in canonical_action_by_sid:
            decl = decl.model_copy(update={"action_id": canonical_action_by_sid[sid]})
        new_decls.append(decl)

    new_rules = []
    rewritten_refs = 0
    for rule in module.rules:
        updates: dict[str, Any] = {}
        for attr in ("guard", "assertion", "source_condition", "source_outcome"):
            old = getattr(rule, attr, None)
            if old is None:
                continue
            new = _rewrite_expr_symbol_refs(old, ref_mapping)
            if new != old:
                rewritten_refs += 1
                updates[attr] = new
        old_ex = tuple(getattr(rule, "exceptions", ()) or ())
        if old_ex:
            new_ex = tuple(_rewrite_expr_symbol_refs(x, ref_mapping) for x in old_ex)
            if new_ex != old_ex:
                rewritten_refs += 1
                updates["exceptions"] = new_ex
        new_rules.append(rule.model_copy(update=updates) if updates else rule)

    preview_module = module.model_copy(update={
        "declarations": tuple(new_decls),
        "rules": tuple(new_rules),
    })
    validate_module(preview_module)
    preview_premise = _rewrite_expr_symbol_refs(premise_expr, ref_mapping)
    preview_conclusion = _rewrite_expr_symbol_refs(conclusion_expr, ref_mapping)
    return {
        "module": preview_module,
        "premise": preview_premise,
        "conclusion": preview_conclusion,
        "equivalent_pairs": len(equivalent),
        "family_pairs": len(family),
        "constrained_pairs": constrained,
        "components": component_rows,
        "ref_mapping": ref_mapping,
        "rewritten_refs": rewritten_refs,
        "changed": True,
    }
