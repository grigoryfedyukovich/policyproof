"""Source preparation, bundle dispatch, and policy formalization."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any

from . import (
    bench_errors,
    bootstrap,
    cli_context,
    console,
    dataset,
    deferred,
    formalize,
    formalize_preprocess,
    frontier_bundle,
    leakguard,
    outcomes,
    phase_fills,
    refine_apply,
    state,
)


def prepare_source(ctx: cli_context.RunContext) -> None:
    """Resolve complete source evidence and construct its normalized document."""
    # ── PHASE 1 — Formalize policy text → PolicyModule ────────────────────────
    console.header("PHASE 1 — Formalize policy text → PolicyModule")

    raw_contents = ctx.doc_meta.get("contents", [])
    document_text = dataset.doc_plain_text(raw_contents)
    ctx.evidence_text, source_label, oracle_evidence = leakguard.resolve_evidence_source(
        evidence_source=ctx.args.evidence_source,
        evidences=ctx.evidences,
        document_text=document_text,
        max_chars=ctx.args.max_chars,
    )
    state._RUN_LEAK_META.clear()
    state._RUN_LEAK_META.update({
        "evidence_source": ctx.args.evidence_source,
        "oracle_evidence": oracle_evidence,
        "gold_shown_to_llm": False,
        "split": ctx.args.split,
        "vocab_learn": bool(ctx.args.vocab_learn),
    })

    if oracle_evidence:
        console.warn(
            "ORACLE EVIDENCE: Phase 1 is using annotator spans that support "
            "the gold answer. Results are not comparable to full-document "
            "ConditionalQA. Tag: oracle_evidence=true"
        )
        print()
        print("  EVIDENCE SPANS (oracle — sent to Phase 1)")
        for ev in ctx.evidences:
            console.wrap_print(dataset.strip_html(ev), indent="  • ")

    if not ctx.evidence_text.strip():
        console.err(
            "Evidence text is empty — cannot formalize. "
            "With --evidence-source document this means the source document "
            "was missing; the harness will not fall back to gold spans."
        )
        sys.exit(1)

    # Build a NormalizedDocument from the evidence text so diagnose_policy_unit
    # has a span map to validate against.
    ctx.norm_doc   = ctx.normalize_document(ctx.evidence_text, source_name=ctx.item["url"])
    if ctx.args.formalize_mode == "car_monolithic":
        from app.llm.car_document import whole_policy_document
        ctx.norm_doc = whole_policy_document(ctx.norm_doc)
    bench_span = ctx.norm_doc.spans[0]
    ctx.span_id    = bench_span.span_id

    print()
    console.field("Source", source_label)
    console.field("Oracle evidence", "yes" if oracle_evidence else "no")
    console.field("Chars",  str(len(ctx.evidence_text)))
    console.field("Formalize mode", ctx.args.formalize_mode)
    console.field("Formalize repair", "yes" if ctx.args.formalize_repair else "no")
    print()


def dispatch_bundle(ctx: cli_context.RunContext) -> None:
    """Apply the isolated bundle operation and prepare offline consumption."""
    # ── isolated frontier protocol: emit / advance / consume ──────────────────
    if ctx.emit_bundle is not None:
        ctx.proposal_id = str(uuid.uuid4())
        frontier_bundle.emit_formalize_bundle(
            Path(ctx.emit_bundle),
            item_id=ctx.args.item,
            document_title=str(ctx.doc_meta.get("title", "")),
            document_url=str(ctx.item.get("url", "")),
            evidence_text=ctx.evidence_text,
            formalize_mode=ctx.args.formalize_mode,
            proposal_id=ctx.proposal_id,
            external_model=ctx.args.model,
        )
        print()
        console.ok(
            "Wave 1 done. Upload the formalize_car zip only, fill "
            f"formalize_car.json, then --advance-bundle {ctx.emit_bundle}"
        )
        raise SystemExit(0)

    if ctx.advance_bundle is not None:
        ctx.proposal_id = str(uuid.uuid4())
        try:
            prev_man = frontier_bundle._load_manifest(Path(ctx.advance_bundle))
            if prev_man.get("proposal_id"):
                ctx.proposal_id = str(prev_man["proposal_id"])
        except bench_errors.BenchConfigError:
            pass
        frontier_bundle.advance_frontier_bundle(
            Path(ctx.advance_bundle),
            item_id=ctx.args.item,
            formalize_mode=ctx.args.formalize_mode,
            scenario_text=ctx.item["scenario"],
            question_text=ctx.item["question"],
            proposal_id=ctx.proposal_id,
            document_id=ctx.norm_doc.document_id,
            span_id=ctx.span_id,
            norm_doc=ctx.norm_doc,
            car_preflight=ctx.args.car_preflight,
        )
        print()
        console.ok(
            "Wave 2 done. Fill scenario.json and question.json in isolated "
            f"sessions, then --consume-bundle {ctx.advance_bundle}"
        )
        raise SystemExit(0)

    controller_bundle = (ctx.apply_refine_car_arg or ctx.apply_refine_all_arg
                         or ctx.apply_scenario_grounding_arg or getattr(ctx.args, "refine_bundle", None))
    if controller_bundle is not None:
        from functools import partial
        validator = partial(deferred._validate_refinement_candidate, norm_doc=ctx.norm_doc,
            span_id=ctx.span_id, document_id=ctx.norm_doc.document_id,
            proposal_id=str(frontier_bundle._load_manifest(Path(controller_bundle)).get("proposal_id") or "refinement"),
            source_text=ctx.evidence_text)
        try:
            state._ACTIVE_REFINEMENT_RUNTIME = bootstrap.RefinementRuntime(Path(controller_bundle),
                policy=ctx.evidence_text, scenario=ctx.item["scenario"], question=ctx.item["question"],
                semantic_view=refine_apply._refinement_semantic_view, split_prompt=phase_fills._split_phase_prompt_file,
                validate_generation=validator, total=ctx.args.refinement_max_attempts,
                per_owner=ctx.args.refinement_max_per_owner)
        except (ValueError, OSError) as exc:
            raise bench_errors.BenchConfigError(f"refinement controller: {exc}") from exc

    if ctx.apply_refine_car_arg is not None:
        ctx.proposal_id = str(uuid.uuid4())
        try:
            prev_man = frontier_bundle._load_manifest(Path(ctx.apply_refine_car_arg))
            if prev_man.get("proposal_id"):
                ctx.proposal_id = str(prev_man["proposal_id"])
        except bench_errors.BenchConfigError:
            pass
        def preview_operation(destination):
            return refine_apply.apply_refine_car_only(
                destination, item_id=ctx.read_free('args').item, formalize_mode=ctx.read_free('args').formalize_mode,
                scenario_text=ctx.read_free('item')["scenario"], question_text=ctx.read_free('item')["question"],
                proposal_id=ctx.read_free('proposal_id'), document_id=ctx.read_free('norm_doc').document_id,
                span_id=ctx.read_free('span_id'), norm_doc=ctx.read_free('norm_doc'),
            )
        state._ACTIVE_REFINEMENT_RUNTIME.preview(preview_operation)
        raise SystemExit(0)

    if ctx.apply_refine_all_arg is not None:
        apply_folder = Path(ctx.apply_refine_all_arg)
        filled_phases = tuple(p for p in ("car", "scenario", "question")
                              if frontier_bundle._phase_filled(apply_folder / f"refine_{p}.json"))
        apply_result = state._ACTIVE_REFINEMENT_RUNTIME.apply(refine_apply.apply_refine_all_bundle, filled_phases)  # noqa: F841 (original binding retained)
        # Whether the submitted batch changed the theory, was reviewed as a
        # semantic no-op, or there was simply nothing to apply, finish this bulk
        # invocation with a normal verifier/refinement pass. This keeps per-item
        # logs complete and prevents summarizers from interpreting expected
        # application-stage skips as crashed/incomplete benchmark runs.
        ctx.consume_bundle = Path(ctx.apply_refine_all_arg)
        state._REFINE_BUNDLE_MODE = True

    if ctx.apply_scenario_grounding_arg is not None:
        apply_result = state._ACTIVE_REFINEMENT_RUNTIME.apply(  # noqa: F841 (original binding retained)
            lambda destination: refine_apply.apply_scenario_grounding_bundle(destination, scenario_text=ctx.read_free('item')["scenario"]),
            ("scenario",), grounding=True)
        # Controlled grounding application is followed by an ordinary consume
        # pass, not automatic refinement emission. This gives a clean post-commit
        # measurement and avoids immediately regenerating reviewed not_stated
        # candidates in the same invocation.
        ctx.consume_bundle = Path(ctx.apply_scenario_grounding_arg)
        state._REFINE_BUNDLE_MODE = False

    ctx.consume_manifest: dict[str, Any] = {}
    if ctx.consume_bundle is not None:
        ctx.consume_manifest = frontier_bundle.prepare_consume_bundle(
            Path(ctx.consume_bundle), formalize_mode=ctx.args.formalize_mode,
        )
        state._WORK_DIR = Path(ctx.consume_bundle)
        state._CONSUME_BUNDLE_MODE = True
        ctx.work_dir = Path(ctx.consume_bundle)
        ctx.model_label = ctx.args.model or str(ctx.consume_manifest.get("external_model") or "(consume-bundle)")
        ctx.timeout_value = 0.0
        state._RUN_LEAK_META["llm_audit"] = "skipped"
        console.field("llm_audit", "skipped (deterministic semantic audit still runs)")
        print()


def formalize_policy(ctx: cli_context.RunContext) -> None:
    """Formalize and validate policy rules, declarations, and outcome candidates."""
    ctx.proposal_id = str(uuid.uuid4())
    if ctx.consume_manifest.get("proposal_id"):
        ctx.proposal_id = str(ctx.consume_manifest["proposal_id"])
    from pydantic import ValidationError  # noqa: PLC0415
    ctx.ValidationError = ValidationError
    # Only ever populated by the preprocess formalize-mode path (Skolemized
    # from "Some X are Y" evidence atoms -- see compose_envelope_from_trees
    # and _raw_formalize_preprocess). car_monolithic/monolithic don't run
    # the discourse-tree parser at all, so they never produce these; folded
    # into Phase 2a's premise below regardless of mode.
    ctx.witness_premise_facts: list[dict] = []
    try:
        if ctx.args.formalize_mode == "preprocess":
            print("  Preprocess mode: split → per-clause LLM → compose …")
            envelope, ctx.witness_premise_facts = formalize_preprocess._raw_formalize_preprocess(
                raw_client=ctx.raw_client,
                model=ctx.model_label,
                timeout=ctx.timeout_value,
                evidence_text=ctx.evidence_text,
                proposal_id=ctx.proposal_id,
                document_id=ctx.norm_doc.document_id,
                span_id=ctx.span_id,
                run_dir=ctx.run_dir,
                call_counter=ctx.call_counter,
                replay_dir=ctx.replay_dir,
                vocab_path=Path(ctx.args.vocab) if ctx.args.vocab else None,
                vocab_embed=bool(ctx.args.vocab_embed),
                vocab_learn=bool(ctx.args.vocab_learn),
                validate_composition=bool(ctx.args.validate_composition),
                validate_composition_max_leaves=int(ctx.args.validate_composition_max_leaves),
            )
        elif ctx.args.formalize_mode == "car_monolithic":
            print("  CAR-monolithic mode: whole evidence text → one LLM call for CAR atoms → compose …")
            envelope = formalize._raw_formalize_car_monolithic(
                raw_client=ctx.raw_client,
                model=ctx.model_label,
                timeout=ctx.timeout_value,
                evidence_text=ctx.evidence_text,
                proposal_id=ctx.proposal_id,
                document_id=ctx.norm_doc.document_id,
                span_id=ctx.span_id,
                run_dir=ctx.run_dir,
                call_counter=ctx.call_counter,
                replay_dir=ctx.replay_dir,
            )
        else:
            print("  Monolithic mode: sending whole evidence text to LLM …")
            envelope = formalize._raw_formalize(
                raw_client=ctx.raw_client,
                model=ctx.model_label,
                timeout=ctx.timeout_value,
                evidence_text=ctx.evidence_text,
                proposal_id=ctx.proposal_id,
                document_id=ctx.norm_doc.document_id,
                span_id=ctx.span_id,
                run_dir=ctx.run_dir,
                call_counter=ctx.call_counter,
                replay_dir=ctx.replay_dir,
            )

        if ctx.args.formalize_repair and state._CONSUME_BUNDLE_MODE:
            console.warn(
                "consume-bundle: skipping --formalize-repair "
                "(no live LLM; schema failure abstains rather than a fourth hop)"
            )
        elif ctx.args.formalize_repair:
            print()
            print("  Repair pass: original paragraph + candidate envelope …")
            envelope = formalize_preprocess._raw_formalize_repair(
                raw_client=ctx.raw_client,
                model=ctx.model_label,
                timeout=ctx.timeout_value,
                evidence_text=ctx.evidence_text,
                envelope=envelope,
                run_dir=ctx.run_dir,
                call_counter=ctx.call_counter,
                replay_dir=ctx.replay_dir,
            )
    except (ctx.ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if ctx.answers and not ctx.item.get("not_answerable"):
            gt = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            ctx.args.item,
            f"Formalization failed: {exc}",
            gt,
            formalize_mode=ctx.args.formalize_mode, model_label=ctx.model_label,
        )

    # Validate through diagnose_policy_unit
    raw_unit_json = envelope.model_dump_json()
    envelope_out, ctx.diagnostics, provisional_module = ctx.diagnose_policy_unit(
        raw_unit_json, ctx.norm_doc
    )

    errors   = [d for d in ctx.diagnostics if d.severity == ctx.DiagnosticSeverity.ERROR]
    warnings = [d for d in ctx.diagnostics if d.severity == ctx.DiagnosticSeverity.WARNING]
    # ERROR diagnostics mean the compiled policy is not a sound basis for a
    # committed answer. Warnings stay visible in the trace but must not veto
    # a later VALID/INVALID finding -- this matches how backend/app/
    # policy_builder/intake.py's own parse_policy_unit_output already treats
    # this exact distinction (`if envelope is None or provisional is None or
    # errors: raise ...` -- warnings alone never raise there either). The one
    # concrete WARNING code in that module, SEMANTIC_DUPLICATE_RULE, is
    # redundancy noise, not a correctness problem -- treating it as equally
    # disqualifying as an ERROR was inconsistent with how the rest of the
    # codebase already defines the severity split.
    ctx.policy_unsupported_fragments = tuple(getattr(envelope_out, "unsupported_fragments", ()) or ())
    ctx.formalization_uncertain = bool(errors) or any(
        getattr(a, "blocking", True) for a in getattr(envelope_out, "ambiguities", ())
    )
    if ctx.policy_unsupported_fragments:
        console.field(
            "Unsupported policy fragments",
            f"{len(ctx.policy_unsupported_fragments)} (diagnostic; query-relevant verdict gate)",
        )

    for d in errors:
        console.err(f"[{d.code}] {d.message}")
    for d in warnings:
        console.warn(f"[{d.code}] {d.message}")

    if provisional_module is None:
        gt = ""
        if ctx.answers and not ctx.item.get("not_answerable"):
            gt = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            ctx.args.item,
            "Formalization produced no valid module — cannot continue.",
            gt,
            formalize_mode=ctx.args.formalize_mode, model_label=ctx.model_label,
        )

    ctx.module = provisional_module
    console.ok(f"PolicyModule: {len(ctx.module.declarations)} declaration(s), "
       f"{len(ctx.module.rules)} rule(s), {len(ctx.diagnostics)} diagnostic(s)")

    from app.policy_builder.relation_rules import find_unconditional_overrides  # noqa: PLC0415
    overrides = find_unconditional_overrides(
        [rule.model_dump(mode="json") for rule in ctx.module.rules]
    )
    for override in overrides:
        # NOTE: was `for item in overrides:` -- `item` is the benchmark
        # item dict used for the rest of main() (scenario_text = item[...]
        # right after Phase 1 finishes), so reusing that name here silently
        # shadowed it for every subsequent line once this loop ran even
        # once, crashing with KeyError('scenario') on any item that has an
        # UNCONDITIONAL_OVERRIDE warning. Renamed; no other behavior change.
        cond_ids = ", ".join(override["conditional_rule_ids"])
        uncond_ids = ", ".join(override["unconditional_rule_ids"])
        if override["shape"] == "redundant":
            detail = (
                f"already forced by {uncond_ids} regardless — {cond_ids}'s "
                f"condition never actually matters"
            )
        else:
            detail = (
                f"contradicts {uncond_ids} whenever {cond_ids}'s condition "
                f"would apply — {cond_ids}'s condition is being silently "
                f"pinned rather than left to the scenario"
            )
        console.warn(f"[UNCONDITIONAL_OVERRIDE] {override['symbol_id']}: {detail}")

    for ambiguity in getattr(envelope_out, "ambiguities", ()) or ():
        marker = "blocking" if getattr(ambiguity, "blocking", True) else "review"
        console.warn(f"[AMBIGUITY:{marker}] {ambiguity.ambiguity_id}: {ambiguity.message}")

    if ctx.module.declarations:
        console.subheader("Declarations")
        for decl in ctx.module.declarations:
            if isinstance(decl, ctx.SymbolDecl):
                sort_label = decl.sort.kind.value
                if decl.sort.enum_id:
                    sort_label += f"({decl.sort.enum_id})"
                print(f"  {decl.name:<30} : {sort_label:<10}  {decl.description or ''}")
            elif isinstance(decl, ctx.EnumDecl):
                members = ", ".join(decl.members)
                print(f"  {decl.name:<30} : Enum        {{{members}}}")
            elif isinstance(decl, ctx.GroupDecl):
                attrs = ", ".join(decl.attributes)
                print(f"  {decl.name:<30} : Group       attributes=[{attrs}]  {decl.description or ''}")
            else:
                print(f"  {getattr(decl, 'name', '?'):<30} : {type(decl).__name__}")

    ctx.name_map = {
        d.symbol_id: d.name
        for d in ctx.module.declarations
        if isinstance(d, ctx.SymbolDecl)
    }

    if ctx.module.rules:
        console.subheader("Rules (structured English)")
        for rule in ctx.module.rules:
            print(f"  [{rule.rule_id}] {ctx.render_rule(rule, ctx.name_map)}")

    # Initial question candidates are source-backed rule outputs only. A compact
    # modal-family map exposes declared siblings for the same action without
    # tripling the candidate list or reintroducing all-Bool vocabulary noise.
    ctx.outcome_candidates = outcomes.infer_initial_outcome_symbols(ctx.module)
    modal_families = outcomes.initial_modal_families(ctx.module, ctx.outcome_candidates)
    print()
    console.field("Initial translation", "progressive_source_backed")
    console.field("Outcome candidates", f"{len(ctx.outcome_candidates)} source-backed")
    console.field("Modal families", str(len(modal_families)))
    console.field("Outcome candidate IDs", ", ".join(ctx.outcome_candidates))
