"""Progressive-frontier bundles: manifests, isolated phase packs, emit/advance."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from . import (
    atom_coercion,
    bench_errors,
    console,
    leakguard,
    llm_calls,
    outcomes,
    phase_fills,
    prompts,
    state,
    workfiles,
)

# ── Frontier bundle: isolated phases, compose between waves ─────────────────
#
# Protocol (not one zip of three prompts):
#   1. --emit-bundle DIR     → formalize_car.prompt.txt ONLY (+ isolated zip)
#   2. fill formalize_car.json
#   3. --advance-bundle DIR  → compose atoms → write scenario + question packs
#                              (separate zips; real vocabulary / sinks)
#   4. fill scenario.json and question.json in ISOLATED model sessions
#   5. --consume-bundle DIR  → parse + deterministic gates + SMT
#
# Isolation is which files go in the upload zip, not INSTRUCTIONS.md.

_BUNDLE_PROTOCOL = "conditionalqa-frontier-phased-v1"
_BUNDLE_CORE_PHASES = ("formalize_car", "scenario", "question")
_PHASE_PLACEHOLDER = {
    "_fill_me": True,
    "_instruction": (
        "Replace this whole file with the model's JSON object for this phase. "
        "JSON only — no markdown fences."
    ),
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    """Return a stable SHA-256 for one on-disk artifact."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _car_contract_metadata() -> dict[str, str]:
    """Fingerprints that separate prompt/schema changes from model changes."""
    from app.llm.services import CAR_LIST_PROMPT, render_car_atom_list_json_schema  # noqa: PLC0415
    return {
        "car_prompt_sha256": _sha256_text(CAR_LIST_PROMPT),
        "car_schema_sha256": _sha256_text(render_car_atom_list_json_schema()),
    }


def _combined_live_message(system_prompt: str, user_payload: dict[str, Any]) -> str:
    return f"{system_prompt}\n\nINPUT:\n{json.dumps(user_payload, ensure_ascii=False)}"


def _manifest_path(bundle_dir: Path) -> Path:
    return Path(bundle_dir) / "manifest.json"


def _load_manifest(bundle_dir: Path) -> dict[str, Any]:
    path = _manifest_path(bundle_dir)
    if not path.exists():
        raise bench_errors.BenchConfigError(
            f"ERROR: missing {path} — run --emit-bundle {bundle_dir} first."
        )
    raw = workfiles._read_json_maybe_fenced(path)
    if not isinstance(raw, dict):
        raise bench_errors.BenchConfigError(f"ERROR: {path} is not a JSON object")
    return raw


def _save_manifest(bundle_dir: Path, data: dict[str, Any]) -> None:
    path = _manifest_path(bundle_dir)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _phase_filled(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        raw = workfiles._read_json_maybe_fenced(path)
    except bench_errors.BenchConfigError:
        return False
    return not workfiles._is_unfilled_placeholder(raw)


def _write_phase_placeholder(path: Path, *, force: bool = False) -> None:
    if path.exists() and not force:
        try:
            raw = workfiles._read_json_maybe_fenced(path)
        except bench_errors.BenchConfigError:
            return
        if not workfiles._is_unfilled_placeholder(raw):
            return
    path.write_text(
        json.dumps(_PHASE_PLACEHOLDER, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _isolated_zip_path(bundle_dir: Path, phase: str) -> Path:
    return Path(bundle_dir).parent / f"{Path(bundle_dir).name}_{phase}.zip"


def _write_isolated_phase_pack(
    bundle_dir: Path,
    *,
    phase: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    invalidate_if_prompt_changed: bool = True,
    previous_prompt_sha256: str | None = None,
) -> dict[str, Any]:
    """Write one prompt + placeholder JSON + a zip that contains ONLY that pair.

    Leak-checks the payload before writing. Does not put item ids or URLs in
    the prompt. Does not include sibling phase files in the zip.
    """
    import zipfile

    leakguard.assert_no_benchmark_leak(user_payload, trace_label=phase)
    if (state._ACTIVE_REFINEMENT_RUNTIME is not None
            and Path(bundle_dir).resolve() == state._ACTIVE_REFINEMENT_RUNTIME.bundle):
        state._ACTIVE_REFINEMENT_RUNTIME.issue(phase, user_payload)
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    combined = _combined_live_message(system_prompt, user_payload)
    prompt_path = bundle_dir / f"{phase}.prompt.txt"
    json_path = bundle_dir / f"{phase}.json"
    file_text = (
        f"# Phase: {phase}\n"
        f"# Isolated pack: send THIS FILE ONLY. Do not open other *.prompt.txt files.\n"
        f"# Write JSON only into {phase}.json (no markdown fences).\n"
        f"{'=' * 72}\n\n"
        f"{combined}\n"
    )
    new_sha = _sha256_text(file_text)
    combined_sha = _sha256_text(combined)
    stale = (
        invalidate_if_prompt_changed
        and previous_prompt_sha256 is not None
        and previous_prompt_sha256 != new_sha
        and _phase_filled(json_path)
    )
    prompt_path.write_text(file_text, encoding="utf-8")
    if stale:
        console.warn(
            f"Resetting {json_path.name}: prompt changed since the last fill "
            f"(sha {previous_prompt_sha256[:12]}… → {new_sha[:12]}…)"
        )
        _write_phase_placeholder(json_path, force=True)
    else:
        _write_phase_placeholder(json_path, force=False)

    # Zip always contains a placeholder so a re-emit cannot leak a prior fill
    # into the upload. The on-disk JSON is left as-is (never overwrite a fill
    # unless the prompt hash changed above).
    zip_path = _isolated_zip_path(bundle_dir, phase)
    placeholder_bytes = json.dumps(_PHASE_PLACEHOLDER, ensure_ascii=False, indent=2).encode("utf-8")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(prompt_path, arcname=prompt_path.name)
        zf.writestr(json_path.name, placeholder_bytes)
        names = set(zf.namelist())
    expected = {prompt_path.name, json_path.name}
    if names != expected:
        raise bench_errors.BenchConfigError(
            f"isolated zip for {phase} must contain only {sorted(expected)}, got {sorted(names)}"
        )
    return {
        "phase": phase,
        "prompt_file": prompt_path.name,
        "output_file": json_path.name,
        "prompt_sha256": new_sha,
        "combined_sha256": combined_sha,
        "payload_sha256": _sha256_text(
            json.dumps(user_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        ),
        "zip": str(zip_path),
        "status": "awaiting_fill" if not _phase_filled(json_path) else "filled",
    }


def _write_operator_md(bundle_dir: Path, body: str) -> None:
    (Path(bundle_dir) / "OPERATOR.md").write_text(body, encoding="utf-8")


def _require_car_monolithic(mode: str, flag: str) -> None:
    if mode != "car_monolithic":
        raise bench_errors.BenchConfigError(
            f"{flag} requires --formalize-mode car_monolithic "
            f"(got {mode!r}). Isolated packs only exist for the one-call CAR path."
        )


def _note_query_guided_refinement(
    *,
    refine_bundle: Any = None,
    apply_refine_car: Any = None,
    apply_refine_all: Any = None,
    apply_scenario_grounding: Any = None,
    apply_refine: Any = None,
) -> None:
    """Warn, but do not block, the optional query-guided refinement workflow.

    ``--refine-bundle`` is intentionally a strict superset of ``--consume-bundle``:
    it computes the ordinary verdict first and only then emits refinement packs
    derived from verifier/question signals.  That does not change the verdict of
    the current run.  Once a refinement is *applied*, however, later scores are
    adaptive to that benchmark item and must be reported separately from the
    leak-free one-pass score.
    """
    # Backward-compatible keyword for older tests/tools that still name the
    # pre-split application flag. It has the semantics of the final commit.
    if apply_refine and not apply_refine_all:
        apply_refine_all = apply_refine

    if refine_bundle:
        console.warn(
            "--refine-bundle runs the full --consume-bundle pipeline and then emits "
            "query-guided refinement prompts. The verdict printed in this run is the "
            "ordinary pre-refinement verdict; scores obtained after committed refinement are "
            "adaptive to this benchmark item and are not one-pass comparable."
        )
    if apply_refine_car:
        console.warn(
            "--apply-refine-car previews query-guided CAR feedback and emits fresh "
            "refine_scenario/refine_question rebuild packs. Live base JSONs are not "
            "committed yet; the eventual refined score is adaptive to this item."
        )
    if apply_refine_all:
        console.warn(
            "--apply-refine-all commits query-guided refinement feedback and immediately "
            "runs a fresh verifier/refinement round. Subsequent benchmark scores are "
            "adaptive to this item; report them separately from the one-pass score."
        )
    if apply_scenario_grounding:
        console.warn(
            "--apply-scenario-grounding commits only evidence-validated explicit scenario "
            "literals from the current grounding review, archives the prior generation, "
            "and immediately runs a fresh ordinary verifier pass. The refined score is "
            "adaptive to this item and must be reported separately from the one-pass score."
        )


def _resolve_frontier_bundle_args(
    args: argparse.Namespace,
) -> tuple[str | None, Path | None]:
    """Map CLI flags onto exactly one isolated-frontier bundle action."""
    emit_bundle = getattr(args, "emit_bundle", None)
    emit_phase = getattr(args, "emit_phase", None)
    bundle_dir = getattr(args, "bundle_dir", None)
    advance_bundle = getattr(args, "advance_bundle", None)
    consume_bundle = getattr(args, "consume_bundle", None)
    refine_bundle = getattr(args, "refine_bundle", None)
    apply_refine_car = getattr(args, "apply_refine_car", None)
    apply_refine_all = getattr(args, "apply_refine_all", None)
    apply_scenario_grounding = getattr(args, "apply_scenario_grounding", None)

    actions: list[tuple[str, Path]] = []
    if emit_bundle:
        actions.append(("emit", Path(emit_bundle)))
    if emit_phase or bundle_dir:
        if not emit_phase or not bundle_dir:
            raise bench_errors.BenchConfigError(
                "--emit-phase and --bundle-dir must be used together "
                "(or pass --emit-bundle DIR)."
            )
        if emit_phase != "formalize_car":
            raise bench_errors.BenchConfigError(
                f"--emit-phase {emit_phase!r} is not valid at emit time. "
                "Wave 1 can only emit formalize_car. Scenario and question "
                "packs are written by --advance-bundle after composition."
            )
        actions.append(("emit", Path(bundle_dir)))
    if advance_bundle:
        actions.append(("advance", Path(advance_bundle)))
    if consume_bundle:
        actions.append(("consume", Path(consume_bundle)))
    if refine_bundle:
        actions.append(("consume", Path(refine_bundle)))
    if apply_refine_car:
        actions.append(("apply_refine_car", Path(apply_refine_car)))
    if apply_refine_all:
        actions.append(("apply_refine_all", Path(apply_refine_all)))
    if apply_scenario_grounding:
        actions.append(("apply_scenario_grounding", Path(apply_scenario_grounding)))

    if len(actions) > 1:
        labels = [a[0] for a in actions]
        if labels == ["emit", "emit"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "emit", actions[0][1]
        if labels == ["consume", "consume"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "consume", actions[0][1]
        raise bench_errors.BenchConfigError(
            "ERROR: use only one of --emit-bundle / --emit-phase, --advance-bundle, "
            "--consume-bundle, --refine-bundle, --apply-refine-car, --apply-refine-all, "
            "--apply-scenario-grounding"
        )
    if not actions:
        return None, None
    return actions[0]


def prepare_consume_bundle(bundle_dir: Path, *, formalize_mode: str) -> dict[str, Any]:
    """Hard-gate consume: filled JSON, CAR prompt integrity, car_monolithic only.

    Scenario/question prompt-byte drift is checked semantically later, once the
    current composed module and Phase-2 payloads are available.
    """
    _require_car_monolithic(formalize_mode, "--consume-bundle")
    assert_consume_ready(bundle_dir)
    return _load_manifest(bundle_dir)


def emit_formalize_bundle(
    bundle_dir: Path,
    *,
    item_id: str,
    document_title: str,
    document_url: str,
    evidence_text: str,
    formalize_mode: str,
    proposal_id: str,
    external_model: str | None = None,
    known_labels: dict[str, list[str]] | None = None,
) -> Path:
    """Wave 1: write formalize_car pack only. No scenario/question prompts."""
    from app.llm.services import CAR_LIST_PROMPT, render_car_atom_list_json_schema  # noqa: PLC0415

    _require_car_monolithic(formalize_mode, "--emit-bundle")
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    # Never leave a one-shot INSTRUCTIONS.md (it listed the QA pair). Isolation
    # is which files exist in the upload, not what a master instruction file
    # asks the model to ignore.
    leftover_instructions = bundle_dir / "INSTRUCTIONS.md"
    if leftover_instructions.exists():
        leftover_instructions.unlink()
    prev = {}
    if _manifest_path(bundle_dir).exists():
        try:
            prev = _load_manifest(bundle_dir)
        except bench_errors.BenchConfigError:
            prev = {}
    prev_sha = ((prev.get("phases") or {}).get("formalize_car") or {}).get("prompt_sha256")
    from app.documents.normalization import normalize_text
    payload = {"text": normalize_text(evidence_text), "known_labels": known_labels or {"conditions": [], "actions": []}}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="formalize_car",
        system_prompt=CAR_LIST_PROMPT + "\n\n" + render_car_atom_list_json_schema(),
        user_payload=payload,
        previous_prompt_sha256=prev_sha,
    )
    manifest = {
        "protocol": _BUNDLE_PROTOCOL,
        "item_id": item_id,
        "formalize_mode": formalize_mode,
        "proposal_id": proposal_id,
        "document_title": document_title,
        "document_url": document_url,
        "llm_audit": "skipped_on_consume",
        "car_contract": _car_contract_metadata(),
        "external_model": external_model,
        "external_model_recorded": bool(external_model),
        "phases": {"formalize_car": pack},
    }
    _save_manifest(bundle_dir, manifest)
    zip_path = pack["zip"]
    _write_operator_md(
        bundle_dir,
        (
            "# Operator — wave 1 (formalize only)\n\n"
            "**Upload the zip, not this folder.** The zip contains only\n"
            "`formalize_car.prompt.txt` and `formalize_car.json`.\n"
            "A model that sees `scenario.prompt.txt` or `question.prompt.txt`\n"
            "in the same session breaks the evaluation protocol.\n\n"
            f"- **upload:** `{zip_path}`\n"
            "- Open `formalize_car.prompt.txt` (system prompt + INPUT).\n"
            "- Write **JSON only** into `formalize_car.json` (replace placeholder).\n"
            "- **No markdown fences, no commentary.**\n"
            "- Expected shape: `{\"atoms\": [{\"condition\": ..., \"action\": ..., \"relation\": ...}, ...]}`\n"
            "- The prompt contains the exact live AtomListEnvelope JSON Schema; follow it exactly.\n"
            "- For comparable experiments, pass `--model <external-model-id>` when emitting the bundle; the manifest records it separately from prompt/schema hashes.\n"
            "- Atoms must be self-contained CAR atoms: condition/action/relation grounded in policy text. Do not emit symbol_id fields.\n"
            "- A prohibition ('must not', 'may not', 'cannot', 'is not allowed') is an ACTION atom with `modality=must_not` as a first-class sink. Do not drop it as procedure/unsupported and do not rewrite it as NOT may_*. Phase 2b cannot invent a ban symbol Wave 1 never emitted.\n"
            "- Reuse supplied known_labels for the same policy fact/action; labels do not assert facts.\n"
            "- Copy no gold answer, keep policy text as-is.\n\n"
            "Then compose and emit Phase 2 packs:\n\n"
            "```bash\n"
            f"python bench/arc_bench.py --item {item_id} "
            f"--formalize-mode car_monolithic --advance-bundle {bundle_dir}\n"
            "```\n"
        ),
    )
    print(f"  Bundle dir:     {bundle_dir}")
    print(f"  Upload zip:     {zip_path}")
    print("  Prompt:         formalize_car.prompt.txt  (send this file ONLY)")
    print("  Fill:           formalize_car.json")
    print(f"  Operator notes: {bundle_dir / 'OPERATOR.md'}")
    return bundle_dir


def _car_reply_source(bundle: Path | None, active_source: str) -> str:
    from app.documents.normalization import normalize_text
    if bundle is None or not (Path(bundle) / "formalize_car.prompt.txt").exists():
        return active_source
    _, payload = phase_fills._split_phase_prompt_file(Path(bundle), "formalize_car")
    supplied = payload.get("text")
    if not isinstance(supplied, str) or normalize_text(supplied) != normalize_text(active_source):
        raise ValueError("saved CAR prompt source differs from the active policy")
    return supplied


def _parse_formalize_car_payload(raw: Any) -> Any:
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    candidate: Any = raw
    if isinstance(raw, str):
        candidate = llm_calls._extract_json_value(raw)
        if candidate is None:
            candidate = json.loads(raw)
    try:
        if isinstance(candidate, dict):
            return AtomListEnvelope.model_validate(candidate)
    except ValidationError:
        pass
    if isinstance(candidate, (dict, list)):
        coerced = atom_coercion._coerce_atom_list_envelope(candidate)
        try:
            return AtomListEnvelope.model_validate(coerced)
        except ValidationError:
            kept, dropped = atom_coercion._partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
            if kept:
                if dropped:
                    console.warn(f"Dropped {dropped} invalid atom(s) during coerce")
                return AtomListEnvelope(atoms=kept)
    raise bench_errors.BenchConfigError(
        "formalize_car.json could not be parsed as {\"atoms\": [...]} "
        "even after coerce. Re-fill it with a JSON object, no markdown."
    )


def _parse_refinement_car_payload(raw: Any) -> Any:
    """A submitted CAR repair must validate whole; compatibility salvage is unsafe.

    Coercing a malformed supported record into unsupported can lose a governing
    condition or restriction while retaining its grants. Keep legacy first-pass
    parsing separate from acceptance of a newly submitted policy refinement.
    """
    from app.llm.schemas import AtomListEnvelope
    from pydantic import ValidationError

    try:
        return AtomListEnvelope.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(
            ".".join(map(str, error["loc"])) + ": " + error["msg"]
            for error in exc.errors()
        )
        raise bench_errors.BenchConfigError(
            "refine_car.json failed raw CAR schema validation; no compatibility "
            "coercion or partial atom salvage is allowed for policy repairs. " + details
        ) from exc


def _report_unsupported_atom_rate(atom_list: Any) -> tuple[int, int, float]:
    """Print, persist, and return the CAR extraction unsupported rate."""
    atoms = list(getattr(atom_list, "atoms", ()) or ())
    total = len(atoms)
    unsupported = sum(1 for atom in atoms if getattr(atom, "unsupported", None) is not None)
    rate = (unsupported / total) if total else 0.0
    state._CAR_EXTRACTION_STATS.clear()
    state._CAR_EXTRACTION_STATS.update({
        "car_atom_count": total,
        "car_unsupported_atom_count": unsupported,
        "car_unsupported_atom_rate": rate,
    })
    console.field("Unsupported CAR atoms", f"{unsupported}/{total} ({rate:.1%})")
    return unsupported, total, rate


def _compose_module_from_atoms(
    atom_list: Any,
    *,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> tuple[Any, Any]:
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import atom_to_answer_dict  # noqa: PLC0415
    from app.policy_builder.intake import diagnose_policy_unit  # noqa: PLC0415
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415

    atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
    source_text = None
    try:
        source_text = norm_doc.span_map()[span_id].text
    except Exception:
        source_text = None
    composed = compose_envelope_from_atoms(
        atoms,
        scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
        proposal_id=proposal_id,
        document_id=document_id,
        span_id=span_id,
        proposer_id="arc_bench",
        source_text=source_text,
    )
    envelope = PolicyUnitEnvelope.model_validate(composed)
    _envelope_out, diagnostics, module = diagnose_policy_unit(
        envelope.model_dump_json(), norm_doc
    )
    errors = [d for d in diagnostics if getattr(d, "severity", None) and d.severity.name == "ERROR"]
    if not errors:
        try:
            from app.policy_builder.intake import DiagnosticSeverity  # noqa: PLC0415
            errors = [d for d in diagnostics if d.severity == DiagnosticSeverity.ERROR]
        except Exception:
            errors = []
    if module is None:
        msgs = "; ".join(getattr(d, "message", str(d)) for d in errors) or "no module"
        raise bench_errors.BenchConfigError(
            f"Phase 1 composition produced no valid PolicyModule ({msgs}). "
            "Fix formalize_car.json before --advance-bundle."
        )
    if errors:
        console.warn(
            f"Phase 1 composition has {len(errors)} ERROR diagnostic(s); "
            "writing Phase 2 prompts anyway (same as live: later consume may abstain)."
        )
    return envelope, module


def advance_frontier_bundle(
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
    car_preflight: str = "report",
) -> Path:
    """Wave 2: preflight CAR, compose, then emit isolated Phase 2 packs."""
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import (  # noqa: PLC0415
        apply_initial_car_safeguards, policy_vocabulary,
        retain_quantitative_coverage_gaps,
    )

    _require_car_monolithic(formalize_mode, "--advance-bundle")
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    if manifest.get("protocol") != _BUNDLE_PROTOCOL:
        console.warn(
            f"manifest protocol {manifest.get('protocol')!r} != {_BUNDLE_PROTOCOL}; continuing"
        )
    fc_path = bundle_dir / "formalize_car.json"
    if not _phase_filled(fc_path):
        raise bench_errors.BenchConfigError(
            f"ERROR: {fc_path} is missing or still a placeholder. "
            "Fill it from formalize_car.prompt.txt, then re-run --advance-bundle."
        )
    rec = (manifest.get("phases") or {}).get("formalize_car") or {}
    prompt_path = bundle_dir / "formalize_car.prompt.txt"
    if rec.get("prompt_sha256") and prompt_path.exists():
        actual = _sha256_text(prompt_path.read_text(encoding="utf-8"))
        if actual != rec["prompt_sha256"]:
            raise bench_errors.BenchConfigError(
                "ERROR: formalize_car.prompt.txt hash mismatch "
                "(prompt edited after emit). Re-run --emit-bundle or restore the prompt."
            )

    raw = workfiles._read_json_maybe_fenced(fc_path)
    atom_list = _parse_formalize_car_payload(raw)
    source_span = norm_doc.span_map().get(span_id)
    source_text = getattr(source_span, "text", "")
    from app.llm.source_alignment import align_car_source
    atom_list, alignment = align_car_source(
        atom_list, supplied_source=_car_reply_source(bundle_dir, source_text),
        canonical_source=source_text,
    )
    (bundle_dir / "car_source_alignment.json").write_text(
        json.dumps(alignment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if car_preflight not in {"off", "report", "strict"}:
        raise bench_errors.BenchConfigError("invalid CAR preflight mode")
    if car_preflight != "off":
        from app.llm.frontend_review import audit_car
        if car_preflight == "strict":
            from app.llm.schemas import AtomListEnvelope
            AtomListEnvelope.model_validate(raw)
        review = audit_car(source_text, [a.model_dump(exclude_none=True) for a in atom_list.atoms],
                           scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions])
        (bundle_dir / "car_preflight.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        console.field("CAR citation preflight", f"{review['citation_errors']} citation error(s); "
              "scope/meaning still require source review")
        if car_preflight == "strict" and review["citation_errors"]:
            raise bench_errors.BenchConfigError("CAR citation preflight failed; inspect car_preflight.json "
                                   "and repair source coverage before Phase 2")
    atom_list, quantitative_gaps = retain_quantitative_coverage_gaps(
        atom_list, source_text
    )
    atom_list, safeguard_diagnostics = apply_initial_car_safeguards(
        atom_list, source_text
    )
    _report_unsupported_atom_rate(atom_list)
    state._CAR_EXTRACTION_STATS["car_quantitative_gap_count"] = len(quantitative_gaps)
    state._CAR_EXTRACTION_STATS["car_safeguard_gap_count"] = len(safeguard_diagnostics)
    if quantitative_gaps:
        console.warn(
            f"Retained {len(quantitative_gaps)} omitted quantitative source unit(s) "
            "as unsupported diagnostics before composition."
        )
    if safeguard_diagnostics:
        console.warn(
            f"CAR safeguards retained/downgraded {len(safeguard_diagnostics)} source "
            "unit(s) as unsupported diagnostics before composition."
        )
    stored_pid = str(manifest.get("proposal_id") or proposal_id)
    envelope, module = _compose_module_from_atoms(
        atom_list,
        proposal_id=stored_pid,
        document_id=document_id,
        span_id=span_id,
        norm_doc=norm_doc,
    )
    _ = envelope
    outcome_candidates = outcomes.infer_initial_outcome_symbols(module)
    if not outcome_candidates:
        raise bench_errors.BenchConfigError(
            "ERROR: composed module has no outcome sink symbols. "
            "The question pack cannot be built. Re-fill formalize_car.json "
            "so at least one atom names a governed action."
        )
    vocab = policy_vocabulary(module)
    scenario_vocab = outcomes.initial_scenario_vocabulary(module, vocab)
    question_vocab = outcomes.initial_question_vocabulary(vocab, outcome_candidates)
    modal_families = outcomes.initial_modal_families(module, outcome_candidates)
    policy_hash = module_semantic_hash(module)
    translator_id = "arc_bench_t0"
    rules_ctx = outcomes.outcome_candidate_context(module, outcome_candidates)

    scenario_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "scenario": scenario_text,
        "policy_vocabulary": scenario_vocab,
    }
    question_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "question": question_text,
        "outcome_candidates": outcome_candidates,
        "outcome_modal_families": modal_families,
        "outcome_candidate_rules": rules_ctx,
        "policy_vocabulary": question_vocab,
    }
    has_groups = bool(vocab.get("groups"))
    prev_phases = manifest.get("phases") or {}
    scenario_pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="scenario",
        system_prompt=prompts.build_premise_prompt(has_groups=has_groups),
        user_payload=scenario_payload,
        previous_prompt_sha256=(prev_phases.get("scenario") or {}).get("prompt_sha256"),
    )
    question_pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="question",
        system_prompt=prompts.build_question_prompt(has_groups=has_groups),
        user_payload=question_payload,
        previous_prompt_sha256=(prev_phases.get("question") or {}).get("prompt_sha256"),
    )
    fc_pack = dict(prev_phases.get("formalize_car") or {})
    fc_pack["status"] = "filled"
    manifest["proposal_id"] = stored_pid
    manifest["policy_semantic_hash"] = policy_hash
    manifest["outcome_candidates"] = list(outcome_candidates)
    manifest["initial_translation"] = {
        "strategy": "progressive_source_backed",
        "scenario_symbol_count": len(scenario_vocab.get("symbols", [])),
        "question_candidate_count": len(outcome_candidates),
        "question_modal_family_count": len(modal_families),
        "question_symbol_count": len(question_vocab.get("symbols", [])),
    }
    manifest["car_extraction"] = {
        **state._CAR_EXTRACTION_STATS,
        "policy_unsupported_fragment_count": len(getattr(envelope, "unsupported_fragments", ()) or ()),
    }
    manifest["phases"] = {
        "formalize_car": fc_pack,
        "scenario": scenario_pack,
        "question": question_pack,
    }
    _save_manifest(bundle_dir, manifest)
    _write_operator_md(
        bundle_dir,
        (
            "# Operator — wave 2 (scenario + question, isolated)\n\n"
            "Composition succeeded. **Two separate model sessions (isolation required):**\n\n"
            f"1. Upload `{scenario_pack['zip']}` only → fill `scenario.json` (session A — scenario only)\n"
            f"2. Upload `{question_pack['zip']}` only → fill `question.json` (session B — question only)\n\n"
            "Do **not** upload this folder or both zips to the same chat.\n"
            "The scenario pack must not see the question; the question pack\n"
            "must not see the scenario. Vocabulary in each prompt is the\n"
            "compiled module from `formalize_car.json`.\n\n"
            "**For scenario.json:**\n"
            "- Open `scenario.prompt.txt` — system prompt + INPUT (translator_id, policy_model_id, policy_semantic_hash, scenario, policy_vocabulary).\n"
            "- Write **JSON only** (no markdown fences) into `scenario.json`.\n"
            "- Copy identity fields from INPUT: schema_version, translator_id, policy_model_id, policy_semantic_hash.\n"
            "- Expected shape: `{\"premise\": Expr, \"group_instantiations\": [], \"ambiguities\": [], \"unsupported_fragments\": []}` (+ identity).\n"
            "- Translate **only facts explicitly stated** in scenario text — lexical match/intent/request is not a fact.\n"
            "- Never assert `may_*/must_*` outcome sinks as bare facts unless scenario explicitly states permission holds/denied.\n"
            "- Use `bool true` for zero-fact case, `ref/not/and/or` for facts, handle groups via STAGE 4B if vocab has groups.\n\n"
            "**For question.json:**\n"
            "- Open `question.prompt.txt` — system prompt + INPUT (translator_id, policy_model_id, policy_semantic_hash, question, outcome_candidates, outcome_modal_families, outcome_candidate_rules, policy_vocabulary).\n"
            "- Write **JSON only** (no markdown fences) into `question.json`.\n"
            "- Copy identity fields from INPUT.\n"
            "- Expected shape: `{\"question_kind\": ..., \"matched\": bool, \"conclusion\": Expr, \"ambiguities\": [], \"unsupported_fragments\": []}` (+ identity).\n"
            "- If no declared candidate is about the asked action or status, set `matched=false` and conclusion to `bool false` placeholder — harness abstains. Match is same *claim* (action AND speech act), not whether a YES would affirm the ASSERT's polarity.\n"
            "- A topical neighbor (same subject, different asserted action/status) is not a match; do not take the closest sink. A more general/specific name of the same asserted claim still matches.\n"
            "- Claim-restricting qualifiers (time bound, rate/amount, unpaid vs paid, only/solely, legal form, means/eligibility) ARE the asked claim: if the sink's symbol/ASSERT/WHEN omits them, unmatched. Who the applicant is, and \"in this case\", stay scenario conditions.\n"
            "- Do not invert speech acts: proving must_X is not a yes to \"is X not required?\"; proving must_Z is not a yes to \"may they refuse Z?\"; proving must_two_Y is not a yes to \"is only one Y OK?\". When uncertain, unmatched.\n"
            "- Permission vs ban: \"Can I / May I X?\" is YES_NO_PERMISSION and asks `may_X`. Use the permission query symbol from `outcome_modal_families` for that SAME source-backed action when present. The exclusion axiom (must_not_X excludes may_X) can then make a fired ban answer NO. Never use a ban literal for a permission question -- neither bare `ref(must_not_X)` nor `not(ref(must_not_X))` -- and never `not(ref(may_*))`.\n"
            "- Never invent symbol_id, never use `bool true`, never put scenario facts in conclusion. A ref must be either a direct outcome_candidate or a query symbol listed in outcome_modal_families for that same action.\n"
            "- For all/any questions over a role, build `forall/exists` over `group_id+attribute` if needed.\n\n"
            "Then verify:\n\n"
            "```bash\n"
            f"python bench/arc_bench.py --item {item_id} "
            f"--formalize-mode car_monolithic --consume-bundle {bundle_dir}\n"
            "```\n"
        ),
    )
    print(f"  Composed module: {len(getattr(module, 'rules', ()) or ())} rule(s)")
    print(f"  Outcome sinks:   {', '.join(outcome_candidates)}")
    print(f"  Policy hash:     {policy_hash}")
    print(f"  Scenario zip:    {scenario_pack['zip']}  (session A — scenario only)")
    print(f"  Question zip:    {question_pack['zip']}  (session B — question only)")
    print("  Fill:            scenario.json , question.json")
    print(f"  Operator notes:  {bundle_dir / 'OPERATOR.md'}")
    return bundle_dir


def _verify_prompt_hash(bundle_dir: Path, phase: str, manifest: dict[str, Any]) -> None:
    rec = (manifest.get("phases") or {}).get(phase) or {}
    expected = rec.get("prompt_sha256")
    path = Path(bundle_dir) / f"{phase}.prompt.txt"
    if not expected:
        raise bench_errors.BenchConfigError(
            f"ERROR: manifest has no prompt_sha256 for phase {phase!r}. "
            "Re-run --emit-bundle / --advance-bundle; refuse to consume an unhashed prompt."
        )
    if not path.exists():
        raise bench_errors.BenchConfigError(
            f"ERROR: missing {path.name} (hash was stored at emit). "
            "Re-run --emit-bundle / --advance-bundle; do not consume a pack with no prompt."
        )
    actual = _sha256_text(path.read_text(encoding="utf-8"))
    if actual != expected:
        if phase in {"scenario", "question"}:
            console.warn(
                f"{path.name} differs from the manifest hash. This is not by itself "
                "proof that the filled JSON is stale: Phase-2 prompts may change when "
                "prompt wording or non-load-bearing policy vocabulary changes. Consume "
                "will validate the saved fill against the current semantic phase input."
            )
            return
        raise bench_errors.BenchConfigError(
            f"ERROR: {path.name} hash mismatch (prompt edited after emit). "
            "Re-run --emit-bundle / --advance-bundle; do not reuse a stale fill."
        )


def assert_consume_ready(bundle_dir: Path) -> None:
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    missing: list[str] = []
    unfilled: list[str] = []
    for phase in _BUNDLE_CORE_PHASES:
        path = bundle_dir / f"{phase}.json"
        if not path.exists():
            missing.append(phase)
            continue
        if not _phase_filled(path):
            unfilled.append(phase)
        _verify_prompt_hash(bundle_dir, phase, manifest)
    if missing:
        hint = ""
        if "scenario" in missing or "question" in missing:
            hint = f" Run --advance-bundle {bundle_dir} after filling formalize_car.json."
        raise bench_errors.BenchConfigError(
            f"ERROR: consume-bundle missing {missing} under {bundle_dir}.{hint}"
        )
    if unfilled:
        raise bench_errors.BenchConfigError(
            f"ERROR: still placeholder: {unfilled} under {bundle_dir}. "
            "Fill each *.json from its isolated prompt/zip."
        )
