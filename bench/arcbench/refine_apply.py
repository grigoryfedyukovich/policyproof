"""Applying refinement fills and maintaining refinement history."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from . import (
    action_identity_review,
    bench_errors,
    console,
    core_check,
    frontier_bundle,
    frontier_diagnostics,
    phase_fills,
    refine_bundle,
    workfiles,
)

_REFINEMENT_HISTORY_DIR = "refinement_history"
_REFINEMENT_PREVIEW_DIR = ".refinement_preview"
_REFINEMENT_IDENTITY_KEYS = {
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
}


def _canonical_json_value(value: Any) -> Any:
    """Return a deterministic JSON-compatible value for semantic comparisons."""
    if isinstance(value, dict):
        return {k: _canonical_json_value(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        return [_canonical_json_value(v) for v in value]
    return value


def _refinement_semantic_view(phase: str, payload: Any) -> Any:
    """Project a refinement/base payload onto the fields that affect meaning.

    Phase-2 identity/provenance fields change whenever the policy is rebuilt and
    therefore are deliberately excluded.  CAR atom order is not logical order,
    so compare the atom list as a multiset of canonical JSON values.  Other
    phase lists are kept in their emitted order because they may carry ordered
    group/diagnostic content even when the solver formula is equivalent.
    """
    if not isinstance(payload, dict):
        return _canonical_json_value(payload)
    if phase == "car":
        atoms = payload.get("atoms")
        if not isinstance(atoms, list):
            return _canonical_json_value(payload)
        encoded = [
            json.dumps(
                _canonical_json_value(atom),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            for atom in atoms
        ]
        atom_view = tuple(sorted(encoded))
        if payload.get("scope_definitions"):
            scope_view = tuple(sorted(json.dumps(d, sort_keys=True, separators=(",", ":"))
                                      for d in payload["scope_definitions"]))
            return {"atoms": atom_view, "scope_definitions": scope_view}
        return atom_view
    if phase in {"scenario", "question"}:
        return _canonical_json_value({
            k: v for k, v in payload.items() if k not in _REFINEMENT_IDENTITY_KEYS
        })
    return _canonical_json_value(payload)


def _refinement_semantically_equal(phase: str, refined: Any, original: Any) -> bool:
    return _refinement_semantic_view(phase, refined) == _refinement_semantic_view(phase, original)


def _refinement_preview_dir(bundle_dir: Path) -> Path:
    return Path(bundle_dir) / _REFINEMENT_PREVIEW_DIR


def _next_refinement_history_dir(bundle_dir: Path) -> Path:
    root = Path(bundle_dir) / _REFINEMENT_HISTORY_DIR
    root.mkdir(parents=True, exist_ok=True)
    used: set[int] = set()
    for child in root.iterdir():
        m = re.fullmatch(r"round-(\d{4})", child.name)
        if m:
            used.add(int(m.group(1)))
    n = 1
    while n in used:
        n += 1
    out = root / f"round-{n:04d}"
    out.mkdir(parents=True, exist_ok=False)
    return out


def _archive_file_if_present(src: Path, dst_dir: Path) -> None:
    if not src.exists() or not src.is_file():
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst_dir / src.name)


def _move_top_level_refinement_artifacts(bundle_dir: Path, dst_dir: Path) -> None:
    """Retire every currently visible refine_* artifact into nested history.

    This is what gives --apply-refine-all its freshness guarantee: after this
    helper returns there are no old top-level refine_* prompt/JSON files that a
    subsequent --refine-bundle pass could be mistaken for.  History is nested
    and no refinement discovery code recurses into it.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(Path(bundle_dir).glob("refine_*")):
        if path.is_file():
            shutil.move(str(path), str(dst_dir / path.name))
    # Isolated zips are written next to the bundle rather than inside it.
    # Retire the known refinement zips as part of the same generation so an
    # old upload pack cannot masquerade as output from the fresh round.
    for phase in ("refine_car", core_check.ACTION_IDENTITY_PHASE, core_check.SCENARIO_GROUNDING_PHASE, core_check.POLICY_MATERIALITY_PHASE, core_check.PROOF_TRUST_PHASE, core_check.TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question"):
        zip_path = frontier_bundle._isolated_zip_path(Path(bundle_dir), phase)
        if zip_path.exists() and zip_path.is_file():
            shutil.move(str(zip_path), str(dst_dir / zip_path.name))
    for preview_name in (
        "action_identity_preview.json",
        "scenario_grounding_preview.json",
        "policy_materiality_preview.json",
        "proof_trust_preview.json",
        "target_fidelity_preview.json",
    ):
        preview_path = Path(bundle_dir) / preview_name
        if preview_path.exists() and preview_path.is_file():
            shutil.move(str(preview_path), str(dst_dir / preview_path.name))


def _move_scenario_grounding_commit_artifacts(bundle_dir: Path, dst_dir: Path) -> None:
    """Retire exactly the auxiliary grounding generation used by one commit."""
    bundle_dir = Path(bundle_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in (
        f"{core_check.SCENARIO_GROUNDING_PHASE}.json",
        f"{core_check.SCENARIO_GROUNDING_PHASE}.prompt.txt",
        "scenario_grounding_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst_dir / path.name))
    zip_path = frontier_bundle._isolated_zip_path(bundle_dir, core_check.SCENARIO_GROUNDING_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst_dir / zip_path.name))


def apply_scenario_grounding_bundle(
    bundle_dir: Path,
    *,
    scenario_text: str,
) -> dict[str, Any]:
    """Commit one reviewed scenario-grounding generation transactionally.

    The commit criterion is source evidence only. Every current review decision
    classified as ``entailed`` or ``contradicted`` and backed by an exact
    scenario substring contributes its explicit literal. ``not_stated`` and
    ``uncertain`` are reviewed no-ops. The dry-run verifier transition is
    recorded for analysis but is deliberately *not* an acceptance criterion.

    A Step-20 preview binds the review to the exact CAR/scenario/question base
    files. Any phase drift, changed review, stale candidate set, or premise
    conflict aborts before mutation. The full live base generation is archived
    so ``bench/restore_refinement_round.py`` can restore it.
    """
    bundle_dir = Path(bundle_dir)
    grounding_json = bundle_dir / f"{core_check.SCENARIO_GROUNDING_PHASE}.json"
    preview_json = bundle_dir / "scenario_grounding_preview.json"

    if not frontier_bundle._phase_filled(grounding_json):
        print("  No filled refine_scenario_grounding.json; nothing to commit.")
        return {"stage": "no_scenario_grounding", "reason": "no_filled_review"}
    if not preview_json.exists():
        raise bench_errors.BenchConfigError(
            "ERROR: --apply-scenario-grounding requires a fresh "
            "scenario_grounding_preview.json. Re-run --refine-bundle with the filled "
            "review before applying it."
        )

    preview = workfiles._read_json_maybe_fenced(preview_json)
    if not isinstance(preview, dict) or preview.get("schema_version") != "0.2":
        raise bench_errors.BenchConfigError(
            "ERROR: scenario grounding preview predates the controlled Step-20 commit "
            "contract. Re-run --refine-bundle with the filled grounding review first."
        )
    if preview.get("committed") is True:
        raise bench_errors.BenchConfigError(
            "ERROR: scenario grounding preview is already marked committed; refusing "
            "to apply the same review twice."
        )
    if frontier_bundle._sha256_text(scenario_text) != str(preview.get("scenario_text_sha256") or ""):
        raise bench_errors.BenchConfigError(
            "ERROR: source scenario changed after the grounding review; re-run "
            "--refine-bundle before applying it."
        )

    expected_phase_hashes = preview.get("base_phase_sha256")
    if not isinstance(expected_phase_hashes, dict):
        raise bench_errors.BenchConfigError("ERROR: grounding preview is missing base phase fingerprints.")
    for phase, filename in (
        ("car", "formalize_car.json"),
        ("scenario", "scenario.json"),
        ("question", "question.json"),
    ):
        path = bundle_dir / filename
        if not frontier_bundle._phase_filled(path):
            raise bench_errors.BenchConfigError(
                f"ERROR: live {filename} is missing or a placeholder; grounding commit aborted."
            )
        current = frontier_bundle._sha256_file(path)
        if current != str(expected_phase_hashes.get(phase) or ""):
            raise bench_errors.BenchConfigError(
                f"ERROR: {filename} changed after the grounding dry-run; no files were "
                "modified. Re-run --refine-bundle to rebuild the grounding frontier."
            )
    if frontier_bundle._sha256_file(grounding_json) != str(preview.get("review_sha256") or ""):
        raise bench_errors.BenchConfigError(
            "ERROR: refine_scenario_grounding.json changed after the dry-run; re-run "
            "--refine-bundle before applying it."
        )

    candidates = preview.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise bench_errors.BenchConfigError("ERROR: grounding preview contains no candidate frontier.")
    candidate_sha = frontier_bundle._sha256_text(json.dumps(
        _canonical_json_value(candidates),
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ))
    if candidate_sha != str(preview.get("candidate_sha256") or ""):
        raise bench_errors.BenchConfigError("ERROR: grounding preview candidate fingerprint is corrupt.")

    review = workfiles._read_json_maybe_fenced(grounding_json)
    decisions = frontier_diagnostics._validate_scenario_grounding_review(
        review, candidates, scenario_text=scenario_text,
    )
    # Evidence failures are fail-soft during review, but an application must not
    # silently commit a downgraded row.
    if any(d.get("validation_warning") for d in decisions):
        raise bench_errors.BenchConfigError(
            "ERROR: grounding review contains evidence-validation downgrades; re-review "
            "the affected candidates before committing."
        )

    scenario_path = bundle_dir / "scenario.json"
    scenario_payload = workfiles._read_json_maybe_fenced(scenario_path)
    if not isinstance(scenario_payload, dict) or "premise" not in scenario_payload:
        raise bench_errors.BenchConfigError("ERROR: scenario.json is not a valid premise envelope.")
    from app.dsl.ast import Expr  # noqa: PLC0415
    premise_expr = Expr.model_validate(scenario_payload["premise"])
    rebuilt = frontier_diagnostics.build_scenario_grounding_preview(
        premise_expr, decisions, expr_cls=Expr,
    )
    if rebuilt["conflicts"]:
        raise bench_errors.BenchConfigError(
            "ERROR: reviewed scenario grounding conflicts with the current explicit "
            "premise for symbol(s): " + ", ".join(rebuilt["conflicts"])
        )
    if _canonical_json_value(rebuilt["added"]) != _canonical_json_value(
        preview.get("added_literals") or []
    ):
        raise bench_errors.BenchConfigError(
            "ERROR: grounding application no longer reproduces the reviewed dry-run; "
            "no files were modified. Re-run --refine-bundle."
        )

    accepted = [
        d for d in decisions if d.get("relation") in {"entailed", "contradicted"}
    ]
    history = _next_refinement_history_dir(bundle_dir)
    originals_dir = history / "originals"
    submitted_dir = history / "submitted_refinements"
    for name in (
        "formalize_car.json", "formalize_car.prompt.txt",
        "scenario.json", "scenario.prompt.txt",
        "question.json", "question.prompt.txt",
        "manifest.json", "OPERATOR.md",
    ):
        _archive_file_if_present(bundle_dir / name, originals_dir)

    changed = bool(rebuilt["added"])
    if changed:
        scenario_payload["premise"] = rebuilt["premise"].model_dump(
            mode="json", exclude_none=True, exclude_defaults=True,
        )
        scenario_path.write_text(
            json.dumps(scenario_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    _move_scenario_grounding_commit_artifacts(bundle_dir, submitted_dir)
    if changed:
        # Every top-level refinement pack was selected against the old premise.
        # Do not allow a later command to consume that query-guided generation
        # as though it were fresh after a semantic scenario change.
        _move_top_level_refinement_artifacts(
            bundle_dir, history / "invalidated_refinements",
        )

    manifest = frontier_bundle._load_manifest(bundle_dir)
    phases = dict(manifest.get("phases") or {})
    phases.pop(core_check.SCENARIO_GROUNDING_PHASE, None)
    if changed:
        for phase in (
            "refine_car", core_check.CORE_CHECK_PHASE, core_check.ACTION_IDENTITY_PHASE,
            core_check.POLICY_MATERIALITY_PHASE, core_check.PROOF_TRUST_PHASE, core_check.TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question",
        ):
            phases.pop(phase, None)
        manifest.pop("pending_phase2_refinement", None)
        manifest.pop("pending_policy_refinement", None)
    manifest["phases"] = phases
    manifest["last_scenario_grounding_commit"] = {
        "history_round": history.name,
        "accepted_decisions": len(accepted),
        "added_literals": rebuilt["added"],
        "source_only_acceptance": True,
    }
    frontier_bundle._save_manifest(bundle_dir, manifest)

    commit = {
        "commit_type": "scenario_grounding",
        "schema_version": "0.1",
        "source_only_acceptance": True,
        "accepted_decisions": accepted,
        "added_literals": rebuilt["added"],
        "changed": changed,
        "dry_run_transition": str(preview.get("transition") or ""),
        "dry_run_old_finding": str(preview.get("old_finding") or ""),
        "dry_run_preview_finding": str(preview.get("preview_finding") or ""),
        "base_phase_sha256": expected_phase_hashes,
        "review_sha256": str(preview.get("review_sha256") or ""),
    }
    (history / "commit.json").write_text(
        json.dumps(commit, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    if changed:
        print(
            "  Scenario grounding committed: "
            f"accepted={len(accepted)}; added_literals={len(rebuilt['added'])}."
        )
    else:
        print(
            "  Scenario grounding reviewed with no new explicit literals: "
            f"accepted={len(accepted)}; added_literals=0."
        )
    print(f"  Archived grounding generation and prior base state: {history}")
    print("  Acceptance used source evidence only; dry-run verifier transition was not a gate.")
    return {
        "stage": "scenario_grounding_committed" if changed else "scenario_grounding_noop",
        "history_dir": str(history),
        "accepted_decisions": len(accepted),
        "added_literals": len(rebuilt["added"]),
        "changed": changed,
    }


def _write_refine_phase_from_preview(
    bundle_dir: Path,
    preview_bundle: Path,
    *,
    phase: str,
) -> dict[str, Any]:
    system_prompt, payload = phase_fills._split_phase_prompt_file(preview_bundle, phase)
    return frontier_bundle._write_isolated_phase_pack(
        Path(bundle_dir),
        phase=f"refine_{phase}",
        system_prompt=system_prompt,
        user_payload=payload,
        previous_prompt_sha256=None,
    )


def apply_refine_car_only(
    bundle_dir: Path,
    *,
    item_id: str,
    formalize_mode: str,
    scenario_text: str,
    question_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> dict[str, Any]:
    """Preview a filled refine_car.json and emit fresh Phase-2 rebuild packs.

    This command intentionally does *not* modify formalize_car.json,
    scenario.json, question.json, or refine_car.json.  The refined CAR is
    composed in a disposable copy of the bundle; its resulting scenario and
    question prompts are exposed as top-level refine_scenario/refine_question
    packs.  The provisional base prompts/manifest are retained only in the
    nested .refinement_preview directory for a later transactional
    --apply-refine-all commit.
    """
    frontier_bundle._require_car_monolithic(formalize_mode, "--apply-refine-car")
    bundle_dir = Path(bundle_dir)
    refine_car_path = bundle_dir / "refine_car.json"
    if not frontier_bundle._phase_filled(refine_car_path):
        # Batch-safe no-op: callers intentionally run --apply-refine-car over an
        # entire work tree, including items that never emitted a CAR refinement.
        # Absence/a placeholder is not a failed refinement and, critically, must
        # not invalidate the live Phase-2 translations.
        print("  No filled refine_car.json; nothing to preview. Live bundle left unchanged.")
        return {"stage": "no_refinement", "reason": "no_filled_refine_car"}
    # Parse now so malformed JSON fails before we touch preview state.
    refined_raw = workfiles._read_json_maybe_fenced(refine_car_path)
    frontier_bundle._parse_refinement_car_payload(refined_raw)

    live_car_path = bundle_dir / "formalize_car.json"
    if frontier_bundle._phase_filled(live_car_path):
        live_car = workfiles._read_json_maybe_fenced(live_car_path)
        if _refinement_semantically_equal("car", refined_raw, live_car):
            # A semantic CAR no-op does not require rebuilt scenario/question
            # translations. Do not manufacture refine_scenario/refine_question
            # placeholders for it; leave every live and pending artifact intact.
            print(
                "  refine_car.json is semantically identical to formalize_car.json; "
                "nothing to preview. Live bundle left unchanged."
            )
            return {"stage": "no_refinement", "reason": "semantic_car_noop"}

    preview_dir = _refinement_preview_dir(bundle_dir)
    if preview_dir.exists():
        shutil.rmtree(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True)

    # Retire any older top-level phase-2 refine artifacts before writing the new
    # generation.  They are not inspected or applied by this CAR-only command.
    retired = preview_dir / "retired_before_preview"
    for phase_name in ("refine_scenario", "refine_question", core_check.ACTION_IDENTITY_PHASE, core_check.SCENARIO_GROUNDING_PHASE, core_check.POLICY_MATERIALITY_PHASE, core_check.PROOF_TRUST_PHASE, core_check.TARGET_FIDELITY_PHASE):
        for suffix in (".json", ".prompt.txt"):
            path = bundle_dir / f"{phase_name}{suffix}"
            if path.exists() and path.is_file():
                retired.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(retired / path.name))
    for phase_name in (core_check.ACTION_IDENTITY_PHASE, core_check.SCENARIO_GROUNDING_PHASE, core_check.POLICY_MATERIALITY_PHASE, core_check.PROOF_TRUST_PHASE, core_check.TARGET_FIDELITY_PHASE):
        zip_path = frontier_bundle._isolated_zip_path(bundle_dir, phase_name)
        if zip_path.exists() and zip_path.is_file():
            retired.mkdir(parents=True, exist_ok=True)
            shutil.move(str(zip_path), str(retired / zip_path.name))
    for preview_name in ("action_identity_preview.json", "scenario_grounding_preview.json", "policy_materiality_preview.json", "proof_trust_preview.json", "target_fidelity_preview.json"):
        preview_path = bundle_dir / preview_name
        if preview_path.exists() and preview_path.is_file():
            retired.mkdir(parents=True, exist_ok=True)
            shutil.move(str(preview_path), str(retired / preview_path.name))

    with tempfile.TemporaryDirectory(prefix="policyproof-refine-car-") as tmp:
        preview_bundle = Path(tmp) / "bundle"
        shutil.copytree(
            bundle_dir,
            preview_bundle,
            ignore=shutil.ignore_patterns(_REFINEMENT_HISTORY_DIR, _REFINEMENT_PREVIEW_DIR),
        )
        (preview_bundle / "formalize_car.json").write_text(
            json.dumps(refined_raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        frontier_bundle.advance_frontier_bundle(
            preview_bundle,
            item_id=item_id,
            formalize_mode=formalize_mode,
            scenario_text=scenario_text,
            question_text=question_text,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )

        # Preserve the provisional *base* state needed for the later atomic
        # commit.  It is nested and therefore never discovered as a live phase.
        for name in (
            "formalize_car.json", "scenario.prompt.txt", "question.prompt.txt", "manifest.json"
        ):
            shutil.copy2(preview_bundle / name, preview_dir / name)

        packs = {
            phase: _write_refine_phase_from_preview(bundle_dir, preview_bundle, phase=phase)
            for phase in ("scenario", "question")
        }

        # The temporary advance_frontier_bundle call above also prints its own
        # bundle_scenario.zip / bundle_question.zip paths inside the temporary
        # directory. Those files disappear when this context exits. The real
        # operator artifacts are the persistent isolated refine_* packs written
        # next to the live bundle by _write_refine_phase_from_preview. Validate
        # both phases before reporting preview success so a half-written preview
        # cannot later fail mysteriously in --apply-refine-all.
        missing_artifacts: list[str] = []
        for phase in ("scenario", "question"):
            pack = packs.get(phase) or {}
            prompt_path = bundle_dir / f"refine_{phase}.prompt.txt"
            json_path = bundle_dir / f"refine_{phase}.json"
            zip_path = Path(str(pack.get("zip") or frontier_bundle._isolated_zip_path(bundle_dir, f"refine_{phase}")))
            for label, path in (
                (f"refine_{phase}.prompt.txt", prompt_path),
                (f"refine_{phase}.json", json_path),
                (f"{bundle_dir.name}_refine_{phase}.zip", zip_path),
            ):
                if not path.exists() or not path.is_file():
                    missing_artifacts.append(f"{label} ({path})")
        if missing_artifacts:
            raise bench_errors.BenchConfigError(
                "ERROR: --apply-refine-car failed to persist the complete Phase-2 "
                "preview; missing: " + ", ".join(missing_artifacts)
            )

    car_bytes = json.dumps(refined_raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    (preview_dir / "preview_meta.json").write_text(
        json.dumps({
            "refine_car_sha256": frontier_bundle._sha256_text(car_bytes),
            "created_from": "refine_car.json",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("  CAR refinement previewed; live base files were not changed.")
    print("  refine_car.json was left intact.")
    for phase in ("scenario", "question"):
        print(f"  Refine-{phase} zip: {packs[phase]['zip']}")
        print(f"  Fill:             refine_{phase}.json")
    print("  Then run --apply-refine-all to commit the batch and start a fresh refine round.")
    return {"stage": "car_preview", "packs": packs, "preview_dir": str(preview_dir)}


def _load_refinement_preview_meta(bundle_dir: Path) -> dict[str, Any]:
    path = _refinement_preview_dir(bundle_dir) / "preview_meta.json"
    if not path.exists():
        return {}
    raw = workfiles._read_json_maybe_fenced(path)
    return raw if isinstance(raw, dict) else {}


def apply_refine_all_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Transactionally promote the current top-level filled refine_*.json batch.

    Every filled CAR/scenario/question refinement is compared to its live
    original while ignoring only Phase-2 identity metadata. Auxiliary
    action-identity reviews are verifier diagnostics, not promotable base phases;
    any top-level generation left from the preceding dry-run is archived before
    batch validation. Semantic no-op submissions are also successful outcomes:
    they are archived as reviewed-but-unchanged and the caller may continue with
    a fresh verifier round. If at least one promotable phase differs, every
    filled promotable refinement in the batch is promoted atomically.
    """
    bundle_dir = Path(bundle_dir)
    submitted_car = bundle_dir / "refine_car.json"
    if frontier_bundle._phase_filled(submitted_car):
        frontier_bundle._parse_refinement_car_payload(workfiles._read_json_maybe_fenced(submitted_car))

    # Action-identity review is consumed by its own verifier dry-run and must not
    # block the later CAR/scenario/question commit merely because its filled JSON
    # remains visible at top level. Retire the complete generation first.
    identity_artifacts = [
        bundle_dir / f"{core_check.ACTION_IDENTITY_PHASE}.json",
        bundle_dir / f"{core_check.ACTION_IDENTITY_PHASE}.prompt.txt",
        bundle_dir / "action_identity_preview.json",
        frontier_bundle._isolated_zip_path(bundle_dir, core_check.ACTION_IDENTITY_PHASE),
    ]
    if any(path.exists() for path in identity_artifacts):
        print("  Retiring auxiliary action-identity review before refinement commit.")
        action_identity_review._archive_action_identity_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    grounding_artifacts = [
        bundle_dir / f"{core_check.SCENARIO_GROUNDING_PHASE}.json",
        bundle_dir / f"{core_check.SCENARIO_GROUNDING_PHASE}.prompt.txt",
        bundle_dir / "scenario_grounding_preview.json",
        frontier_bundle._isolated_zip_path(bundle_dir, core_check.SCENARIO_GROUNDING_PHASE),
    ]
    if any(path.exists() for path in grounding_artifacts):
        print("  Retiring auxiliary scenario-grounding review before refinement commit.")
        action_identity_review._archive_scenario_grounding_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    materiality_artifacts = [
        bundle_dir / f"{core_check.POLICY_MATERIALITY_PHASE}.json",
        bundle_dir / f"{core_check.POLICY_MATERIALITY_PHASE}.prompt.txt",
        bundle_dir / "policy_materiality_preview.json",
        frontier_bundle._isolated_zip_path(bundle_dir, core_check.POLICY_MATERIALITY_PHASE),
    ]
    if any(path.exists() for path in materiality_artifacts):
        print("  Retiring auxiliary policy-materiality review before refinement commit.")
        action_identity_review._archive_policy_materiality_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    proof_trust_artifacts = [
        bundle_dir / f"{core_check.PROOF_TRUST_PHASE}.json",
        bundle_dir / f"{core_check.PROOF_TRUST_PHASE}.prompt.txt",
        bundle_dir / "proof_trust_preview.json",
        frontier_bundle._isolated_zip_path(bundle_dir, core_check.PROOF_TRUST_PHASE),
    ]
    if any(path.exists() for path in proof_trust_artifacts):
        print("  Retiring auxiliary proof-trust review before refinement commit.")
        action_identity_review._archive_proof_trust_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    target_fidelity_artifacts = [
        bundle_dir / f"{core_check.TARGET_FIDELITY_PHASE}.json",
        bundle_dir / f"{core_check.TARGET_FIDELITY_PHASE}.prompt.txt",
        bundle_dir / "target_fidelity_preview.json",
        frontier_bundle._isolated_zip_path(bundle_dir, core_check.TARGET_FIDELITY_PHASE),
    ]
    if any(path.exists() for path in target_fidelity_artifacts):
        print("  Retiring auxiliary target-fidelity review before refinement commit.")
        action_identity_review._archive_target_fidelity_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    known = {
        "car": (bundle_dir / "refine_car.json", bundle_dir / "formalize_car.json"),
        "scenario": (bundle_dir / "refine_scenario.json", bundle_dir / "scenario.json"),
        "question": (bundle_dir / "refine_question.json", bundle_dir / "question.json"),
    }
    unknown_filled = []
    for path in bundle_dir.glob("refine_*.json"):
        stem = path.stem.removeprefix("refine_")
        if stem not in known and frontier_bundle._phase_filled(path):
            unknown_filled.append(path.name)
    if unknown_filled:
        raise bench_errors.BenchConfigError(
            "ERROR: --apply-refine-all found unsupported filled refinement file(s): "
            + ", ".join(sorted(unknown_filled))
        )

    filled: dict[str, tuple[Path, Path, Any, Any]] = {}
    comparisons: dict[str, bool] = {}
    for phase, (refined_path, original_path) in known.items():
        if not frontier_bundle._phase_filled(refined_path):
            continue
        if not frontier_bundle._phase_filled(original_path):
            raise bench_errors.BenchConfigError(
                f"ERROR: cannot compare {refined_path.name}: original {original_path.name} "
                "is missing or still a placeholder."
            )
        refined = workfiles._read_json_maybe_fenced(refined_path)
        original = workfiles._read_json_maybe_fenced(original_path)
        same = _refinement_semantically_equal(phase, refined, original)
        filled[phase] = (refined_path, original_path, refined, original)
        comparisons[phase] = same

    if not filled:
        # Batch-safe no-op. --apply-refine-all is expected to be runnable over
        # every bundle after any refinement generation; most bundles may have
        # no refinement at all. In that case it must not touch the base JSONs,
        # manifests, preview state, or refinement namespace, and it must not
        # fall through into an automatic fresh --refine-bundle run.
        print("  No filled top-level refine_*.json files; nothing to commit. Live bundle left unchanged.")
        return {"stage": "no_refinement", "reason": "no_filled_refinement"}
    if all(comparisons.values()):
        # A reviewer deciding that the current encoding is already faithful is a
        # valid refinement result, not a pipeline failure. Preserve that result
        # in history, retire the submitted top-level generation, and let the CLI
        # continue with an ordinary fresh verifier/refinement round.
        history = _next_refinement_history_dir(bundle_dir)
        originals_dir = history / "originals"
        submitted_dir = history / "submitted_refinements"
        for name in (
            "formalize_car.json", "formalize_car.prompt.txt",
            "scenario.json", "scenario.prompt.txt",
            "question.json", "question.prompt.txt",
            "manifest.json", "OPERATOR.md",
        ):
            _archive_file_if_present(bundle_dir / name, originals_dir)
        _move_top_level_refinement_artifacts(bundle_dir, submitted_dir)
        preview_dir = _refinement_preview_dir(bundle_dir)
        if preview_dir.exists():
            shutil.move(str(preview_dir), str(history / "preview_state"))
        (history / "commit.json").write_text(
            json.dumps({
                "semantic_equal": comparisons,
                "promoted_phases": [],
                "car_changed": False,
                "noop": True,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        detail = ", ".join(f"refine_{p}.json" for p in filled)
        print(f"  Refinement reviewed with no semantic changes: {detail}.")
        print(f"  Archived no-op refinement batch: {history}")
        return {
            "stage": "refinement_noop",
            "history_dir": str(history),
            "semantic_equal": comparisons,
            "car_changed": False,
        }

    # A commit may only start from a complete live generation. In particular,
    # never let a question-only refinement commit on top of scenario/question
    # placeholders left by an interrupted or legacy workflow and then discover
    # the damage only when the automatic fresh verifier round starts. This is a
    # pure preflight check: no files have been changed yet.
    live_required = {
        "car": bundle_dir / "formalize_car.json",
        "scenario": bundle_dir / "scenario.json",
        "question": bundle_dir / "question.json",
    }
    incomplete_live = [name for name, path in live_required.items() if not frontier_bundle._phase_filled(path)]
    if incomplete_live:
        raise bench_errors.BenchConfigError(
            "ERROR: live bundle is incomplete before refinement commit; no files were changed. "
            "Missing/placeholder base phase(s): " + ", ".join(incomplete_live)
        )

    car_changed = "car" in filled and not comparisons["car"]
    preview_dir = _refinement_preview_dir(bundle_dir)
    if car_changed:
        missing_phase2 = [p for p in ("scenario", "question") if p not in filled]
        if missing_phase2:
            raise bench_errors.BenchConfigError(
                "ERROR: refined CAR changes policy semantics, so --apply-refine-all requires "
                "both filled refine_scenario.json and refine_question.json generated by "
                "--apply-refine-car; missing: " + ", ".join(missing_phase2)
            )
        meta = _load_refinement_preview_meta(bundle_dir)
        car_bytes = json.dumps(
            filled["car"][2], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if meta.get("refine_car_sha256") != frontier_bundle._sha256_text(car_bytes):
            raise bench_errors.BenchConfigError(
                "ERROR: refine_car.json changed after --apply-refine-car (or preview state is "
                "missing). Re-run --apply-refine-car before --apply-refine-all."
            )
        required_preview = [
            preview_dir / "scenario.prompt.txt",
            preview_dir / "question.prompt.txt",
            preview_dir / "manifest.json",
        ]
        if any(not p.exists() for p in required_preview):
            raise bench_errors.BenchConfigError(
                "ERROR: incomplete CAR preview state. Re-run --apply-refine-car before "
                "--apply-refine-all."
            )

    history = _next_refinement_history_dir(bundle_dir)
    originals_dir = history / "originals"
    submitted_dir = history / "submitted_refinements"
    # Snapshot the whole live base generation that can affect reuse/debugging.
    for name in (
        "formalize_car.json", "formalize_car.prompt.txt",
        "scenario.json", "scenario.prompt.txt",
        "question.json", "question.prompt.txt",
        "manifest.json", "OPERATOR.md",
    ):
        _archive_file_if_present(bundle_dir / name, originals_dir)

    # Install the provisional base prompts/manifest first when the CAR changed;
    # the submitted Phase-2 JSONs were generated against exactly this state.
    if car_changed:
        shutil.copy2(preview_dir / "scenario.prompt.txt", bundle_dir / "scenario.prompt.txt")
        shutil.copy2(preview_dir / "question.prompt.txt", bundle_dir / "question.prompt.txt")
        shutil.copy2(preview_dir / "manifest.json", bundle_dir / "manifest.json")

    target_names = {
        "car": "formalize_car.json",
        "scenario": "scenario.json",
        "question": "question.json",
    }
    for phase, (_refined_path, _original_path, refined, _original) in filled.items():
        (bundle_dir / target_names[phase]).write_text(
            json.dumps(refined, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        state = "unchanged" if comparisons[phase] else "changed"
        print(f"  Promoted refine_{phase}.json -> {target_names[phase]} ({state} semantically).")

    # Archive every old top-level refine_* artifact, including placeholders and
    # prompts for phases that were not filled.  Fresh refinement generation that
    # follows this commit starts from a clean namespace.
    _move_top_level_refinement_artifacts(bundle_dir, submitted_dir)
    if preview_dir.exists():
        shutil.move(str(preview_dir), str(history / "preview_state"))

    (history / "commit.json").write_text(
        json.dumps({
            "semantic_equal": comparisons,
            "promoted_phases": list(filled),
            "car_changed": car_changed,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  Archived previous generation: {history}")
    print("  Consumed top-level refine_* artifacts were retired; fresh refinement starts clean.")
    return {
        "stage": "refinement_committed",
        "history_dir": str(history),
        "semantic_equal": comparisons,
        "car_changed": car_changed,
    }


def apply_refine_bundle(
    bundle_dir: Path,
    *,
    item_id: str,
    formalize_mode: str,
    scenario_text: str,
    question_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> dict[str, Any]:
    """Legacy internal helper for the pre-split sequential refine workflow.

    The public CLI now uses --apply-refine-car / --apply-refine-all.

    Exactly one Stage-1 fill is applied per call: refine_car.json (a symptom
    was diagnosed) or core_check.json (the rules behind a yes/no were
    audited). --refine-bundle only ever writes one of them per round, and
    retires a fill it did not regenerate; a directory where both are filled
    is refused rather than guessed at.

    refine_car.json:
      1. Rules are checked first: does its atom list differ from
         formalize_car.json's?
      2a. Different (rules were revised): overwrite formalize_car.json
          (backing up the previous version to formalize_car.prev.json),
          then UNCONDITIONALLY reset scenario.json/question.json to
          placeholders and re-run advance_frontier_bundle to recompose the
          module and regenerate fresh scenario/question prompts — even if
          the regenerated prompts would happen to hash identically to the
          old ones. A rule revision can change the module's vocabulary
          (symbol_ids, outcome_candidates, policy_vocabulary) in ways a
          person filling refine_car.json may not realize, and a stale
          scenario/question fill against the OLD vocabulary is never safe
          to reuse regardless of whether this particular edit happened to
          change the resulting prompt text.
      2b. Identical (rules were NOT revised): the rules were not the
          problem. Write refine_scenario.prompt.txt and
          refine_question.prompt.txt (Stage 2, symmetric with refine_car),
          carrying the SAME refine_targets diagnostic recovered from
          refine_car.prompt.txt, so scenario and question can each be
          independently reconsidered as the actual source of the problem.

    core_check.json: changed atoms take branch 2a above. If the audited core
    is unchanged and the verifier-first run stored phase-2 diagnostics, only
    those implicated scenario/question translations are emitted next.

    refine_scenario.json / refine_question.json: copied over their corresponding
    phase JSON (with a .prev.json backup), then consumed on the next
    --refine-bundle run.

    Branch 2a consumes the fill it applied (reset to a placeholder), so
    running the legacy helper again cannot re-apply it or, worse, compare it
    against the already-updated atoms and misread that as "rules unchanged".
    """
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    refine_path = bundle_dir / "refine_car.json"
    core_path = bundle_dir / f"{core_check.CORE_CHECK_PHASE}.json"
    refine_scenario_path = bundle_dir / "refine_scenario.json"
    refine_question_path = bundle_dir / "refine_question.json"
    car_filled = frontier_bundle._phase_filled(refine_path)
    core_filled = frontier_bundle._phase_filled(core_path)
    scenario_refine_filled = frontier_bundle._phase_filled(refine_scenario_path)
    question_refine_filled = frontier_bundle._phase_filled(refine_question_path)
    phase2_filled = scenario_refine_filled or question_refine_filled

    if car_filled and core_filled:
        raise bench_errors.BenchConfigError(
            f"ERROR: both {refine_path.name} and {core_path.name} are filled. They are "
            "alternative edits of the same formalize_car.json. Reset the one you do not "
            "want to apply (or re-run --refine-bundle, which retires the stale one)."
        )
    if phase2_filled and (car_filled or core_filled):
        raise bench_errors.BenchConfigError(
            "ERROR: a policy refinement fill and a phase-2 refinement fill are both "
            "present. Apply one refinement stage at a time; re-run --refine-bundle to "
            "retire stale packs if needed."
        )

    if phase2_filled:
        changed_phases: list[str] = []
        for phase, refined_path in (("scenario", refine_scenario_path), ("question", refine_question_path)):
            if not frontier_bundle._phase_filled(refined_path):
                continue
            target_path = bundle_dir / f"{phase}.json"
            backup_path = bundle_dir / f"{phase}.prev.json"
            if target_path.exists():
                backup_path.write_text(target_path.read_text(encoding="utf-8"), encoding="utf-8")
            # Parse once so malformed/missing JSON is caught here; semantic/schema
            # validation still belongs to the next consume/refine run.
            refined_payload = workfiles._read_json_maybe_fenced(refined_path)
            target_path.write_text(
                json.dumps(refined_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            frontier_bundle._write_phase_placeholder(refined_path, force=True)
            changed_phases.append(phase)
            print(f"  Applied refine_{phase}.json -> {phase}.json (backup: {backup_path.name}).")
        refine_bundle._clear_pending_phase2_refinement(bundle_dir)
        refine_bundle._clear_pending_policy_refinement(bundle_dir)
        print(
            "  Phase-2 refinement applied. Re-run --refine-bundle so the revised typed "
            "claim reaches the verifier and yields fresh solver evidence."
        )
        return {"stage": "phase2_changed", "phases": changed_phases}

    if not car_filled and not core_filled:
        raise bench_errors.BenchConfigError(
            "ERROR: no filled refinement result found. Fill refine_car.json, "
            f"{core_check.CORE_CHECK_PHASE}.json, refine_scenario.json, or refine_question.json "
            "from the prompt pack emitted by --refine-bundle."
        )
    existing_raw = workfiles._read_json_maybe_fenced(fc_path)
    existing_atoms = existing_raw.get("atoms") if isinstance(existing_raw, dict) else None

    def apply_changed(refined_atoms: list[Any], source_phase: str) -> dict[str, Any]:
        print(
            f"  Rules WERE changed by {source_phase}.json "
            f"({len(existing_atoms or [])} -> {len(refined_atoms)} atom(s))."
        )
        backup_path = bundle_dir / "formalize_car.prev.json"
        if backup_path.exists():
            console.warn(f"Overwriting existing backup {backup_path.name} from a prior refine cycle.")
        if fc_path.exists():
            backup_path.write_text(fc_path.read_text(encoding="utf-8"), encoding="utf-8")
        candidate = workfiles._read_json_maybe_fenced(bundle_dir / f"{source_phase}.json")
        if existing_raw.get("scope_definitions") and "scope_definitions" not in candidate:
            raise bench_errors.BenchConfigError("refined CAR must explicitly preserve/revise scope_definitions")
        full_car = {"atoms": refined_atoms}
        if "scope_definitions" in candidate:
            full_car["scope_definitions"] = candidate["scope_definitions"]
        fc_path.write_text(
            json.dumps(full_car, ensure_ascii=False, indent=2), encoding="utf-8",
        )

        # Unconditionally reset BEFORE re-advancing: the staleness check inside
        # _write_isolated_phase_pack only resets when the regenerated prompt
        # happens to hash differently from before, which is not a strong
        # enough guarantee here (see docstring above).
        frontier_bundle._write_phase_placeholder(bundle_dir / "scenario.json", force=True)
        frontier_bundle._write_phase_placeholder(bundle_dir / "question.json", force=True)

        frontier_bundle.advance_frontier_bundle(
            bundle_dir,
            item_id=item_id,
            formalize_mode=formalize_mode,
            scenario_text=scenario_text,
            question_text=question_text,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )
        # The fill is consumed: it is now formalize_car.json.
        frontier_bundle._write_phase_placeholder(bundle_dir / f"{source_phase}.json", force=True)
        refine_bundle._clear_pending_phase2_refinement(bundle_dir)
        refine_bundle._clear_pending_policy_refinement(bundle_dir)
        print("  Rules were refined — vocabulary may have changed.")
        print("  scenario.json and question.json have been reset; refill them from")
        print("  the newly-written scenario.prompt.txt / question.prompt.txt, then")
        print(f"  re-run --consume-bundle {bundle_dir} (or --refine-bundle).")
        return {"stage": "rules_changed", "backup": str(backup_path)}

    if core_filled:
        core_result = core_check._apply_core_check(
            bundle_dir, existing_atoms=existing_atoms, apply_changed=apply_changed,
        )
        if core_result.get("stage") == "core_confirmed":
            pending_policy = refine_bundle._load_pending_policy_refinement(bundle_dir)
            if pending_policy:
                pack = refine_bundle.maybe_write_refine_bundle(
                    bundle_dir,
                    proposal_id=proposal_id,
                    unsupported_fragment_texts=pending_policy,
                    policy_text=refine_bundle._policy_text_from_formalize_pack(bundle_dir),
                )
                refine_bundle._clear_pending_policy_refinement(bundle_dir)
                if pack is not None:
                    print(
                        "  Core rules were kept unchanged; advancing to the pending "
                        "query-relevant unsupported policy fragment(s) before Phase 2."
                    )
                    return {
                        **core_result,
                        "stage": "policy_unsupported",
                        "source": core_check.CORE_CHECK_PHASE,
                        "refine_car_pack": pack,
                    }
            pending = refine_bundle._load_pending_phase2_refinement(bundle_dir)
            if pending:
                packs: dict[str, Any] = {}
                print(
                    "  Core rules were kept unchanged; moving only to the phase-2 "
                    "translations that already carried diagnostics."
                )
                for phase, diagnostics in pending.items():
                    packs[phase] = phase_fills.write_refine_bundle_for_phase(
                        bundle_dir, phase=phase, targets=diagnostics, proposal_id=proposal_id,
                    )
                    print(f"  Refine-{phase} zip:  {packs[phase]['zip']}")
                refine_bundle._clear_pending_phase2_refinement(bundle_dir)
                return {
                    **core_result,
                    "stage": "scenario_question",
                    "source": core_check.CORE_CHECK_PHASE,
                    "phase2_packs": packs,
                }
        return core_result

    refined_raw = workfiles._read_json_maybe_fenced(refine_path)
    frontier_bundle._parse_refinement_car_payload(refined_raw)
    refined_atoms = refined_raw.get("atoms") if isinstance(refined_raw, dict) else None
    if refined_atoms is None:
        raise bench_errors.BenchConfigError(f"ERROR: {refine_path} has no 'atoms' list.")

    if _refinement_semantically_equal("car", refined_raw, existing_raw):
        print(
            "  Rules were NOT changed by refine_car.json (identical to "
            "formalize_car.json's atoms)."
        )
        pending_policy = refine_bundle._load_pending_policy_refinement(bundle_dir)
        if pending_policy:
            pack = refine_bundle.maybe_write_refine_bundle(
                bundle_dir,
                proposal_id=proposal_id,
                unsupported_fragment_texts=pending_policy,
                policy_text=refine_bundle._policy_text_from_formalize_pack(bundle_dir),
            )
            refine_bundle._clear_pending_policy_refinement(bundle_dir)
            if pack is not None:
                print(
                    "  Stage 2 policy fallback: solver-targeted atoms were unchanged; "
                    "advancing to pending query-relevant unsupported policy text."
                )
                return {
                    "stage": "policy_unsupported",
                    "source": "refine_car",
                    "refine_car_pack": pack,
                }
        pending = refine_bundle._load_pending_phase2_refinement(bundle_dir)
        if pending:
            phase_targets = pending
            print(
                "  Stage 2: writing only the phase-2 refinement prompt(s) that "
                "already carried translation diagnostics."
            )
        else:
            _, refine_car_input = phase_fills._split_phase_prompt_file(bundle_dir, "refine_car")
            inherited = refine_car_input.get("refine_targets") or []
            phase_targets = {"scenario": inherited, "question": inherited}
            print(
                "  Stage 2: no phase-local diagnostics were stored; falling back to "
                "symmetric refine_scenario / refine_question prompts."
            )
        packs: dict[str, Any] = {}
        for phase, targets in phase_targets.items():
            packs[phase] = phase_fills.write_refine_bundle_for_phase(
                bundle_dir, phase=phase, targets=targets, proposal_id=proposal_id,
            )
            print(f"  Refine-{phase} zip:  {packs[phase]['zip']}")
        refine_bundle._clear_pending_phase2_refinement(bundle_dir)
        print(
            "  Fill:                 "
            + ", ".join(f"refine_{phase}.json" for phase in packs)
        )
        return {
            "stage": "scenario_question",
            "phase2_packs": packs,
            **({"scenario_pack": packs["scenario"]} if "scenario" in packs else {}),
            **({"question_pack": packs["question"]} if "question" in packs else {}),
        }

    return apply_changed(refined_atoms, "refine_car")
