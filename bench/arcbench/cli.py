"""``main()``: the end-to-end ConditionalQA runner."""

from __future__ import annotations

import json
import re
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import (
    action_identity,
    action_identity_review,
    answer_gates,
    bench_errors,
    bootstrap,
    cli_args,
    console,
    constants,
    core_check,
    dataset,
    deferred,
    deontic_axioms,
    formalize,
    formalize_preprocess,
    fragmentation,
    frontier_bundle,
    frontier_diagnostics,
    leakguard,
    llm_calls,
    llm_config,
    outcomes,
    phase_fills,
    question_match,
    refine_apply,
    refine_bundle,
    sat_diagnostics,
    scoring,
    state,
    strict,
    translate,
    trust_reviews,
    unmatched_question,
    workfiles,
)


def main() -> None:
    # Run-state (_WORK_DIR, _LLM_PROVIDER_NAME, ...) lives in state.py and is
    # assigned as ``state.NAME = ...`` (see state.py for why).
    state._ACTIVE_REFINEMENT_RUNTIME = None

    llm_config._load_env_file(bootstrap._REPO_ROOT / ".env")

    parser = cli_args.build_parser()
    args = parser.parse_args()
    for limit in (args.refinement_max_attempts, args.refinement_max_per_owner):
        if limit is not None and not 0 <= limit <= 10000:
            parser.error("refinement limits must be between 0 and 10000")

    llm_config.apply_cli_overrides(args)
    vocab_block = leakguard.vocab_learn_block_reason(
        vocab_learn=bool(args.vocab_learn),
        split=args.split,
        allow_eval_vocab_learn=bool(args.allow_eval_vocab_learn),
    )
    if vocab_block:
        sys.exit(f"ERROR: {vocab_block}")
    if args.allow_heuristic:
        console.warn(
            "--allow-heuristic has no effect: the heuristic sufficiency second "
            "pass is permanently disabled (build_heuristic_sufficiency_rules "
            "always returns []). Continuing without it."
        )
    if args.validate_composition and args.formalize_mode != "preprocess":
        console.warn(
            "--validate-composition only applies to --formalize-mode preprocess "
            "(nothing to bottom-up-validate against in monolithic/car_monolithic, "
            "which never build a discourse tree) — ignoring it for this run."
        )
    work_dir: Path | None = Path(args.work_dir) if getattr(args, "work_dir", None) else None
    replay_dir: Path | None = Path(args.replay_dir) if args.replay_dir else None
    try:
        bundle_action, bundle_dir = frontier_bundle._resolve_frontier_bundle_args(args)
    except bench_errors.BenchConfigError as exc:
        sys.exit(str(exc) if str(exc).startswith("ERROR:") else f"ERROR: {exc}")
    emit_bundle = bundle_dir if bundle_action == "emit" else None
    advance_bundle = bundle_dir if bundle_action == "advance" else None
    consume_bundle = bundle_dir if bundle_action == "consume" else None
    apply_refine_car_arg = bundle_dir if bundle_action == "apply_refine_car" else None
    apply_refine_all_arg = bundle_dir if bundle_action == "apply_refine_all" else None
    apply_scenario_grounding_arg = (
        bundle_dir if bundle_action == "apply_scenario_grounding" else None
    )
    state._REFINE_BUNDLE_MODE = bool(getattr(args, "refine_bundle", None))
    frontier_bundle._note_query_guided_refinement(
        refine_bundle=getattr(args, "refine_bundle", None),
        apply_refine_car=apply_refine_car_arg,
        apply_refine_all=apply_refine_all_arg,
        apply_scenario_grounding=apply_scenario_grounding_arg,
    )
    if work_dir is not None and replay_dir is not None:
        sys.exit("ERROR: use either --work-dir (staged emit/fill) or --replay-dir, not both")
    if work_dir is not None and bundle_action is not None:
        sys.exit(
            "ERROR: --work-dir is sequential staged mode; "
            "do not mix it with --emit-bundle / --advance-bundle / --consume-bundle"
        )
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        state._WORK_DIR = work_dir
        # Offline staged mode — no provider credentials required.
        # Do NOT set replay_dir=work_dir: empty placeholders must go through
        # emit path, not strict replay.
    elif bundle_action is not None:
        # Offline pack modes — no provider credentials required.
        pass
    elif replay_dir is None:
        scoring._check_env()
    elif not replay_dir.is_dir():
        sys.exit(f"ERROR: --replay-dir {replay_dir} is not a directory")

    # ── lazy imports ───────────────────────────────────────────────────────────
    try:
        from app.documents.normalization import normalize_document
        from app.dsl.ast import (
            Claim,
            EnumDecl,
            Expr,
            GroupDecl,
            GroupInstantiation,
            Rule,
            SymbolDecl,
        )
        from app.dsl.renderer import render_expr, render_rule
        from app.llm.config import LLMConfigurationError, LLMSettings
        from app.llm.gemini_provider import create_gemini_raw_client
        from app.llm.ollama_provider import create_ollama_provider
        from app.llm.openai_provider import create_openai_provider
        from app.policy_builder.intake import DiagnosticSeverity, diagnose_policy_unit
        from app.verifier.models import Finding
        from app.verifier.verification import SmtDumpSession, verify_claim
    except ImportError as exc:
        sys.exit(
            f"ERROR: cannot import app modules: {exc}\n"
            "Install extras from the repo root: pip install -e '.[gemini]' "
            "(Gemini) or pip install -e '.[llm]' (OpenAI / Ollama)."
        )

    # ── load dataset ───────────────────────────────────────────────────────────
    items = dataset.load_split(args.base, args.split)
    docs  = dataset.load_docs(args.base)
    item  = dataset.find_item(items, args.item)
    doc_meta = docs.get(item["url"], {})

    # ── PHASE 0 ───────────────────────────────────────────────────────────────
    console.header("PHASE 0 — ConditionalQA item")
    print()
    console.field("ID",       item["id"])
    console.field("Document", doc_meta.get("title", "(unknown)"))
    console.field("URL",      item["url"])

    print()
    print("  SCENARIO")
    console.wrap_print(item["scenario"])
    print()
    print("  QUESTION")
    console.wrap_print(item["question"])

    answers   = item.get("answers", [])
    evidences = item.get("evidences", [])

    print()
    print("  GOLD       : held out until scoring (never sent to the LLM)")
    if item.get("not_answerable"):
        print("  ANSWERABLE : no (flag held out of the pipeline)")

    # ── build provider ─────────────────────────────────────────────────────────
    raw_client: Any = None
    model_label: str
    timeout_value: float
    if (
        work_dir is not None or emit_bundle or advance_bundle or consume_bundle
        or apply_refine_car_arg or apply_refine_all_arg or apply_scenario_grounding_arg
    ):
        if emit_bundle:
            console.header("EMIT BUNDLE — wave 1: formalize_car only (no LLM call)")
            console.field("Emit dir", str(emit_bundle))
        elif advance_bundle:
            console.header("ADVANCE BUNDLE — compose + isolated scenario/question packs")
            console.field("Bundle dir", str(advance_bundle))
        elif consume_bundle:
            console.header("CONSUME BUNDLE — offline verify from isolated phase JSON")
            console.field("Bundle dir", str(consume_bundle))
        elif apply_refine_car_arg:
            console.header("APPLY REFINE CAR — preview refined CAR and rebuild Phase-2 packs")
            console.field("Bundle dir", str(apply_refine_car_arg))
        elif apply_refine_all_arg:
            console.header("APPLY REFINE ALL — commit refinement batch + fresh refine round")
            console.field("Bundle dir", str(apply_refine_all_arg))
        elif apply_scenario_grounding_arg:
            console.header("APPLY SCENARIO GROUNDING — commit reviewed explicit facts + verify")
            console.field("Bundle dir", str(apply_scenario_grounding_arg))
        else:
            console.header("STAGED WORK-DIR — no live LLM; emit prompts / load filled responses")
            console.field("Work dir", str(work_dir))
        print()
        model_label = args.model or "(frontier offline)"
        timeout_value = 0.0
    elif replay_dir is not None:
        console.header("REPLAY MODE — no LLM provider, reading prerecorded responses")
        console.field("Replay dir", str(replay_dir))
        print()
        model_label = "(replayed)"
        timeout_value = 0.0  # unused — _raw_call never reaches the network branch
    else:
        try:
            settings = LLMSettings.from_env()
            state._LLM_PROVIDER_NAME = settings.provider
            if settings.provider == "gemini":
                raw_client = create_gemini_raw_client(settings)
            elif settings.provider == "openai":
                provider = create_openai_provider(settings)
                raw_client = llm_config._extract_raw_client(provider)
            else:
                provider = create_ollama_provider(settings)
                raw_client = llm_config._extract_raw_client(provider)
        except (LLMConfigurationError, ValueError) as exc:
            print()
            console.err(f"LLM configuration error: {exc}")
            sys.exit(1)

        llm_config.print_config(settings)
        llm_config._warn_if_weak_model(settings.model)
        model_label = settings.model
        timeout_value = settings.timeout_seconds

    run_dir: Path | None = None
    if not args.no_trace:
        # Reject path traversal outright rather than silently sanitizing it
        # away -- an --item containing '/', '\\', or '..' is far more likely
        # to be a mistake (or worth surfacing) than something to paper over.
        if "/" in args.item or "\\" in args.item or ".." in args.item:
            raise bench_errors.BenchConfigError(f"Invalid --item {args.item!r}: path traversal not allowed")
        safe_item = re.sub(r"[^A-Za-z0-9._-]+", "_", args.item)[:100]
        stamp   = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path(args.trace_dir) / f"{stamp}_{safe_item}"
        run_dir.mkdir(parents=True, exist_ok=True)
        console.field("Trace dir", str(run_dir))

    # Shared state for call numbering across phases
    call_counter: list[int] = [0]
    # Fresh per-item run; batch_run.py gives each item its own subprocess so
    # this is never contaminated across items, but clear explicitly anyway
    # since arc_bench.py's own module state would otherwise persist across a
    # hypothetical multi-item in-process call.
    state._LLM_CALL_TIMINGS.clear()
    state._LLM_TOKEN_STATS.clear()
    state._CAR_EXTRACTION_STATS.clear()
    state._HELD_OUT_LEAK_STRINGS.clear()
    state._HELD_OUT_LEAK_STRINGS.extend(
        leakguard.collect_held_out_leak_strings(item, args.answer_index)
    )

    # ── PHASE 1 — Formalize policy text → PolicyModule ────────────────────────
    console.header("PHASE 1 — Formalize policy text → PolicyModule")

    raw_contents = doc_meta.get("contents", [])
    document_text = dataset.doc_plain_text(raw_contents)
    evidence_text, source_label, oracle_evidence = leakguard.resolve_evidence_source(
        evidence_source=args.evidence_source,
        evidences=evidences,
        document_text=document_text,
        max_chars=args.max_chars,
    )
    state._RUN_LEAK_META.clear()
    state._RUN_LEAK_META.update({
        "evidence_source": args.evidence_source,
        "oracle_evidence": oracle_evidence,
        "gold_shown_to_llm": False,
        "split": args.split,
        "vocab_learn": bool(args.vocab_learn),
    })

    if oracle_evidence:
        console.warn(
            "ORACLE EVIDENCE: Phase 1 is using annotator spans that support "
            "the gold answer. Results are not comparable to full-document "
            "ConditionalQA. Tag: oracle_evidence=true"
        )
        print()
        print("  EVIDENCE SPANS (oracle — sent to Phase 1)")
        for ev in evidences:
            console.wrap_print(dataset.strip_html(ev), indent="  • ")

    if not evidence_text.strip():
        console.err(
            "Evidence text is empty — cannot formalize. "
            "With --evidence-source document this means the source document "
            "was missing; the harness will not fall back to gold spans."
        )
        sys.exit(1)

    # Build a NormalizedDocument from the evidence text so diagnose_policy_unit
    # has a span map to validate against.
    norm_doc   = normalize_document(evidence_text, source_name=item["url"])
    if args.formalize_mode == "car_monolithic":
        from app.llm.car_document import whole_policy_document
        norm_doc = whole_policy_document(norm_doc)
    bench_span = norm_doc.spans[0]
    span_id    = bench_span.span_id

    print()
    console.field("Source", source_label)
    console.field("Oracle evidence", "yes" if oracle_evidence else "no")
    console.field("Chars",  str(len(evidence_text)))
    console.field("Formalize mode", args.formalize_mode)
    console.field("Formalize repair", "yes" if args.formalize_repair else "no")
    print()

    # ── isolated frontier protocol: emit / advance / consume ──────────────────
    if emit_bundle is not None:
        proposal_id = str(uuid.uuid4())
        frontier_bundle.emit_formalize_bundle(
            Path(emit_bundle),
            item_id=args.item,
            document_title=str(doc_meta.get("title", "")),
            document_url=str(item.get("url", "")),
            evidence_text=evidence_text,
            formalize_mode=args.formalize_mode,
            proposal_id=proposal_id,
            external_model=args.model,
        )
        print()
        console.ok(
            "Wave 1 done. Upload the formalize_car zip only, fill "
            f"formalize_car.json, then --advance-bundle {emit_bundle}"
        )
        raise SystemExit(0)

    if advance_bundle is not None:
        proposal_id = str(uuid.uuid4())
        try:
            prev_man = frontier_bundle._load_manifest(Path(advance_bundle))
            if prev_man.get("proposal_id"):
                proposal_id = str(prev_man["proposal_id"])
        except bench_errors.BenchConfigError:
            pass
        frontier_bundle.advance_frontier_bundle(
            Path(advance_bundle),
            item_id=args.item,
            formalize_mode=args.formalize_mode,
            scenario_text=item["scenario"],
            question_text=item["question"],
            proposal_id=proposal_id,
            document_id=norm_doc.document_id,
            span_id=span_id,
            norm_doc=norm_doc,
            car_preflight=args.car_preflight,
        )
        print()
        console.ok(
            "Wave 2 done. Fill scenario.json and question.json in isolated "
            f"sessions, then --consume-bundle {advance_bundle}"
        )
        raise SystemExit(0)

    controller_bundle = (apply_refine_car_arg or apply_refine_all_arg
                         or apply_scenario_grounding_arg or getattr(args, "refine_bundle", None))
    if controller_bundle is not None:
        from functools import partial
        validator = partial(deferred._validate_refinement_candidate, norm_doc=norm_doc,
            span_id=span_id, document_id=norm_doc.document_id,
            proposal_id=str(frontier_bundle._load_manifest(Path(controller_bundle)).get("proposal_id") or "refinement"),
            source_text=evidence_text)
        try:
            state._ACTIVE_REFINEMENT_RUNTIME = bootstrap.RefinementRuntime(Path(controller_bundle),
                policy=evidence_text, scenario=item["scenario"], question=item["question"],
                semantic_view=refine_apply._refinement_semantic_view, split_prompt=phase_fills._split_phase_prompt_file,
                validate_generation=validator, total=args.refinement_max_attempts,
                per_owner=args.refinement_max_per_owner)
        except (ValueError, OSError) as exc:
            raise bench_errors.BenchConfigError(f"refinement controller: {exc}") from exc

    if apply_refine_car_arg is not None:
        proposal_id = str(uuid.uuid4())
        try:
            prev_man = frontier_bundle._load_manifest(Path(apply_refine_car_arg))
            if prev_man.get("proposal_id"):
                proposal_id = str(prev_man["proposal_id"])
        except bench_errors.BenchConfigError:
            pass
        def preview_operation(destination):
            return refine_apply.apply_refine_car_only(
                destination, item_id=args.item, formalize_mode=args.formalize_mode,
                scenario_text=item["scenario"], question_text=item["question"],
                proposal_id=proposal_id, document_id=norm_doc.document_id,
                span_id=span_id, norm_doc=norm_doc,
            )
        state._ACTIVE_REFINEMENT_RUNTIME.preview(preview_operation)
        raise SystemExit(0)

    if apply_refine_all_arg is not None:
        apply_folder = Path(apply_refine_all_arg)
        filled_phases = tuple(p for p in ("car", "scenario", "question")
                              if frontier_bundle._phase_filled(apply_folder / f"refine_{p}.json"))
        apply_result = state._ACTIVE_REFINEMENT_RUNTIME.apply(refine_apply.apply_refine_all_bundle, filled_phases)
        # Whether the submitted batch changed the theory, was reviewed as a
        # semantic no-op, or there was simply nothing to apply, finish this bulk
        # invocation with a normal verifier/refinement pass. This keeps per-item
        # logs complete and prevents summarizers from interpreting expected
        # application-stage skips as crashed/incomplete benchmark runs.
        consume_bundle = Path(apply_refine_all_arg)
        state._REFINE_BUNDLE_MODE = True

    if apply_scenario_grounding_arg is not None:
        apply_result = state._ACTIVE_REFINEMENT_RUNTIME.apply(
            lambda destination: refine_apply.apply_scenario_grounding_bundle(destination, scenario_text=item["scenario"]),
            ("scenario",), grounding=True)
        # Controlled grounding application is followed by an ordinary consume
        # pass, not automatic refinement emission. This gives a clean post-commit
        # measurement and avoids immediately regenerating reviewed not_stated
        # candidates in the same invocation.
        consume_bundle = Path(apply_scenario_grounding_arg)
        state._REFINE_BUNDLE_MODE = False

    consume_manifest: dict[str, Any] = {}
    if consume_bundle is not None:
        consume_manifest = frontier_bundle.prepare_consume_bundle(
            Path(consume_bundle), formalize_mode=args.formalize_mode,
        )
        state._WORK_DIR = Path(consume_bundle)
        state._CONSUME_BUNDLE_MODE = True
        work_dir = Path(consume_bundle)
        model_label = args.model or str(consume_manifest.get("external_model") or "(consume-bundle)")
        timeout_value = 0.0
        state._RUN_LEAK_META["llm_audit"] = "skipped"
        console.field("llm_audit", "skipped (deterministic semantic audit still runs)")
        print()


    proposal_id = str(uuid.uuid4())
    if consume_manifest.get("proposal_id"):
        proposal_id = str(consume_manifest["proposal_id"])
    from pydantic import ValidationError  # noqa: PLC0415
    # Only ever populated by the preprocess formalize-mode path (Skolemized
    # from "Some X are Y" evidence atoms -- see compose_envelope_from_trees
    # and _raw_formalize_preprocess). car_monolithic/monolithic don't run
    # the discourse-tree parser at all, so they never produce these; folded
    # into Phase 2a's premise below regardless of mode.
    witness_premise_facts: list[dict] = []
    try:
        if args.formalize_mode == "preprocess":
            print("  Preprocess mode: split → per-clause LLM → compose …")
            envelope, witness_premise_facts = formalize_preprocess._raw_formalize_preprocess(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                vocab_path=Path(args.vocab) if args.vocab else None,
                vocab_embed=bool(args.vocab_embed),
                vocab_learn=bool(args.vocab_learn),
                validate_composition=bool(args.validate_composition),
                validate_composition_max_leaves=int(args.validate_composition_max_leaves),
            )
        elif args.formalize_mode == "car_monolithic":
            print("  CAR-monolithic mode: whole evidence text → one LLM call for CAR atoms → compose …")
            envelope = formalize._raw_formalize_car_monolithic(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )
        else:
            print("  Monolithic mode: sending whole evidence text to LLM …")
            envelope = formalize._raw_formalize(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )

        if args.formalize_repair and state._CONSUME_BUNDLE_MODE:
            console.warn(
                "consume-bundle: skipping --formalize-repair "
                "(no live LLM; schema failure abstains rather than a fourth hop)"
            )
        elif args.formalize_repair:
            print()
            print("  Repair pass: original paragraph + candidate envelope …")
            envelope = formalize_preprocess._raw_formalize_repair(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                envelope=envelope,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            args.item,
            f"Formalization failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    # Validate through diagnose_policy_unit
    raw_unit_json = envelope.model_dump_json()
    envelope_out, diagnostics, provisional_module = diagnose_policy_unit(
        raw_unit_json, norm_doc
    )

    errors   = [d for d in diagnostics if d.severity == DiagnosticSeverity.ERROR]
    warnings = [d for d in diagnostics if d.severity == DiagnosticSeverity.WARNING]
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
    policy_unsupported_fragments = tuple(getattr(envelope_out, "unsupported_fragments", ()) or ())
    formalization_uncertain = bool(errors) or any(
        getattr(a, "blocking", True) for a in getattr(envelope_out, "ambiguities", ())
    )
    if policy_unsupported_fragments:
        console.field(
            "Unsupported policy fragments",
            f"{len(policy_unsupported_fragments)} (diagnostic; query-relevant verdict gate)",
        )

    for d in errors:
        console.err(f"[{d.code}] {d.message}")
    for d in warnings:
        console.warn(f"[{d.code}] {d.message}")

    if provisional_module is None:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            args.item,
            "Formalization produced no valid module — cannot continue.",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    module = provisional_module
    console.ok(f"PolicyModule: {len(module.declarations)} declaration(s), "
       f"{len(module.rules)} rule(s), {len(diagnostics)} diagnostic(s)")

    from app.policy_builder.relation_rules import find_unconditional_overrides  # noqa: PLC0415
    overrides = find_unconditional_overrides(
        [rule.model_dump(mode="json") for rule in module.rules]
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

    if module.declarations:
        console.subheader("Declarations")
        for decl in module.declarations:
            if isinstance(decl, SymbolDecl):
                sort_label = decl.sort.kind.value
                if decl.sort.enum_id:
                    sort_label += f"({decl.sort.enum_id})"
                print(f"  {decl.name:<30} : {sort_label:<10}  {decl.description or ''}")
            elif isinstance(decl, EnumDecl):
                members = ", ".join(decl.members)
                print(f"  {decl.name:<30} : Enum        {{{members}}}")
            elif isinstance(decl, GroupDecl):
                attrs = ", ".join(decl.attributes)
                print(f"  {decl.name:<30} : Group       attributes=[{attrs}]  {decl.description or ''}")
            else:
                print(f"  {getattr(decl, 'name', '?'):<30} : {type(decl).__name__}")

    name_map = {
        d.symbol_id: d.name
        for d in module.declarations
        if isinstance(d, SymbolDecl)
    }

    if module.rules:
        console.subheader("Rules (structured English)")
        for rule in module.rules:
            print(f"  [{rule.rule_id}] {render_rule(rule, name_map)}")

    # Initial question candidates are source-backed rule outputs only. A compact
    # modal-family map exposes declared siblings for the same action without
    # tripling the candidate list or reintroducing all-Bool vocabulary noise.
    outcome_candidates = outcomes.infer_initial_outcome_symbols(module)
    modal_families = outcomes.initial_modal_families(module, outcome_candidates)
    print()
    console.field("Initial translation", "progressive_source_backed")
    console.field("Outcome candidates", f"{len(outcome_candidates)} source-backed")
    console.field("Modal families", str(len(modal_families)))
    console.field("Outcome candidate IDs", ", ".join(outcome_candidates))

    # Target entailment:
    #   Rules  ∧  Scenario  ⊨  Answer(Question)
    # Gold answer is never shown to any LLM stage.

    # ── PHASE 2a — Encode scenario → Premise ─────────────────────────────────
    console.header("PHASE 2a — Encode scenario → Premise")

    scenario_text = item["scenario"]
    question_text = item["question"]

    print()
    print("  Target check:  Rules ∧ Scenario ⊨ Answer(Question)")
    print()
    print("  Scenario:")
    console.wrap_print(scenario_text)
    print()
    print("  Encoding scenario …")

    translator_id = "arc_bench_t0"
    try:
        premise_envelope = translate._raw_translate_scenario(
            raw_client=raw_client,
            model=model_label,
            timeout=timeout_value,
            scenario_text=scenario_text,
            module=module,
            translator_id=translator_id,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            args.item,
            f"Scenario encoding failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    scenario_unsupported = bool(premise_envelope.unsupported_fragments)
    for uf in premise_envelope.unsupported_fragments:
        console.warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    # soundness-fix-plan.md Issue 1b: symbol_ids _finalize_premise_envelope
    # flagged as asserted-but-ungrounded even after a targeted repair pass.
    # Checked again once we know whether the final verdict would be a PASS
    # (below) -- only downgrades if the fact turns out to actually be
    # load-bearing for the entailment, not just present.
    unwarranted_sink_symbols = list(getattr(premise_envelope, "unwarranted_sink_symbols", []))

    premise_expr = premise_envelope.premise

    if witness_premise_facts:
        from app.dsl.ast import Expr, ExprOp  # noqa: PLC0415

        witness_exprs = [Expr.model_validate(f) for f in witness_premise_facts]
        # Flatten into the existing top-level AND rather than nesting one
        # more level -- purely cosmetic (render_expr/Z3 don't care either
        # way), keeps the printed Premise field from growing a redundant
        # AND(AND(...), ...) wrapper every time this runs.
        if premise_expr.op == ExprOp.AND:
            premise_expr = Expr(op=ExprOp.AND, args=(*premise_expr.args, *witness_exprs))
        else:
            premise_expr = Expr(op=ExprOp.AND, args=(premise_expr, *witness_exprs))
        console.ok(f"premise encoded ({len(witness_premise_facts)} Skolem witness fact(s) folded in "
           "from \"some\" premises in the evidence -- see PHASE 1)")
    else:
        console.ok("premise encoded")
    console.field("Premise", render_expr(premise_expr, name_map=name_map))

    group_instantiations: tuple[Any, ...] = ()
    scenario_structural_reasons: list[str] = []
    if premise_envelope.group_instantiations:
        from pydantic import ValidationError  # noqa: PLC0415
        valid_group_instantiations: list[Any] = []
        for index, raw_group in enumerate(premise_envelope.group_instantiations):
            try:
                valid_group_instantiations.append(GroupInstantiation.model_validate(raw_group))
            except ValidationError as exc:
                reason = (
                    f"group_instantiations[{index}] failed schema validation; omitted from the "
                    "provisional verifier claim: " + "; ".join(
                        f"{' → '.join(str(x) for x in e['loc'])}: {e['msg']}"
                        for e in exc.errors()
                    )
                )
                scenario_structural_reasons.append(reason)
                console.warn(reason)
        group_instantiations = tuple(valid_group_instantiations)
        for gi in group_instantiations:
            if gi.members:
                detail = f"{len(gi.members)} member(s): " + ", ".join(
                    m.member_id for m in gi.members
                )
            else:
                detail = "0 members (explicit empty group)"
            console.field(f"Group '{gi.group_id}'", detail)
        if scenario_structural_reasons:
            console.warn(
                "Verifier-first mode: continuing to Phase 3 with the valid subset of "
                "scenario group instantiations. The final answer will remain DEFERRED; "
                "the solver result is diagnostic for refinement."
            )

    # ── PHASE 2b — Encode question → Conclusion ──────────────────────────────
    console.header("PHASE 2b — Encode question → Conclusion")

    print()
    print("  Question:")
    console.wrap_print(question_text)
    print()
    print("  Encoding question …")

    try:
        question_envelope = translate._raw_encode_question(
            raw_client=raw_client,
            model=model_label,
            timeout=timeout_value,
            question_text=question_text,
            module=module,
            outcome_candidates=outcome_candidates,
            translator_id=translator_id,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            unsupported_fragments=policy_unsupported_fragments,
        )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            args.item,
            f"Question encoding failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    question_unsupported = bool(question_envelope.unsupported_fragments)
    for uf in question_envelope.unsupported_fragments:
        console.warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    conclusion_expr = question_envelope.conclusion
    question_unsupported_relevant_matches = question_match._unsupported_fragments_overlapping_symbol_ids(
        getattr(question_envelope, "unsupported_fragments", ()) or (),
        answer_gates._conclusion_symbol_ids(conclusion_expr),
        name_map=name_map,
    )
    if question_unsupported and not question_unsupported_relevant_matches:
        console.field(
            "Question leftovers",
            "unsupported text is not query-target relevant (refinement-routing signal; whether it "
            f"vetoes the answer is decided by --question-unsupported-gate={args.question_unsupported_gate})",
        )
    console.ok("conclusion encoded")
    # Independent of the LLM ``question_semantic_audit`` that already ran
    # inside ``_raw_encode_question``. This is the missing deterministic
    # half of the semantic gate: no LLM, fail-closed, must pass before Z3.
    _audit_ok, _audit_reason = strict._deterministic_semantic_audit(
        question_text, conclusion_expr, outcome_candidates, module,
        unsupported_fragments=policy_unsupported_fragments,
    )
    console.field("Deterministic semantic audit", _audit_reason)
    if not _audit_ok:
        console.warn(
            "Question→conclusion mapping is not provably supported by the deterministic "
            f"audit ({_audit_reason}). Verifier-first mode still runs Phase 3 on the "
            "typed candidate; the final answer remains DEFERRED and the solver evidence "
            "is used only to localize refinement."
        )
    console.field("Question kind", getattr(question_envelope, "question_kind", "?"))
    console.field("Matched", str(getattr(question_envelope, "matched", True)))
    console.field("Conclusion", render_expr(conclusion_expr, name_map=name_map))

    policy_unsupported_query_matches = question_match.unsupported_fragments_overlapping_query(
        policy_unsupported_fragments, question_text, conclusion_expr, name_map=name_map
    )
    from app.translation.policy_overlap import classify_policy_overlap

    policy_overlap_audit = classify_policy_overlap(
        policy_unsupported_query_matches, policy_text=evidence_text,
        target_actions={
            str(sid): question_match._expand_overlap_aliases({anchor}) if anchor else set()
            for sid in answer_gates._conclusion_symbol_ids(conclusion_expr)
            for anchor in [question_match._deontic_action_anchor(str(sid), name_map.get(str(sid)))]
        },
    )
    policy_overlap_unresolved_matches = policy_overlap_audit["blocking_fragments"]
    if args.policy_overlap_gate == "lexical":
        policy_gate_matches = list(policy_overlap_unresolved_matches)
    else:
        # Explicit experimental ablation; the default always keeps unresolved
        # classifications blocking, irrespective of the CAR explanation.
        policy_gate_matches = answer_gates._policy_overlap_defeater_filter(
            policy_overlap_unresolved_matches, evidence_text,
        )
    console.field(
        "Policy overlap source audit",
        f"algorithm={policy_overlap_audit['algorithm']}; "
        f"lexical={len(policy_unsupported_query_matches)}; "
        f"nonblocking={len(policy_overlap_audit['nonblocking_fragments'])}; "
        f"unresolved={len(policy_overlap_unresolved_matches)}",
    )
    if consume_bundle is not None:
        (Path(consume_bundle) / "policy_overlap_audit.json").write_text(
            json.dumps(policy_overlap_audit, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if policy_unsupported_query_matches:
        rule_local = answer_gates._rule_local_overlap_audit(
            policy_unsupported_query_matches, module, conclusion_expr, evidence_text,
        )
        console.field(
            "Rule-local overlap audit",
            "candidates=" + str(len(rule_local["candidate_rules"]))
            + " verified_quotes=" + str(sum(1 for r in rule_local["candidate_rules"] if r["quote_verified"]))
            + " unresolved=" + str(len(rule_local["unresolved_fragments"]))
            + " release_certified=false",
        )
        if policy_gate_matches:
            console.warn(
                "Unresolved unsupported policy text overlaps the queried action; "
                "otherwise conclusive findings remain blocked. Fragment(s): "
                + " | ".join(policy_gate_matches[:3])
            )
    if consume_bundle is not None and consume_manifest:
        consume_manifest["car_extraction"] = {
            **state._CAR_EXTRACTION_STATS,
            "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
            "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
            "policy_overlap_blocking_count": len(policy_overlap_unresolved_matches),
            "policy_overlap_audit_algorithm": policy_overlap_audit["algorithm"],
        }
        frontier_bundle._save_manifest(Path(consume_bundle), consume_manifest)

    # Guard: a forall/exists conclusion referencing a group_id that was never
    # declared in this module (see _undeclared_group_reference).
    question_structural_reasons: list[str] = []
    multi_sink_question_issue = answer_gates._multi_sink_question_conclusion_issue(
        conclusion_expr, outcome_candidates
    )
    if multi_sink_question_issue is not None:
        question_structural_reasons.append(multi_sink_question_issue)
        console.warn(
            multi_sink_question_issue
            + "; the existing question.json is retained, Phase 3 may run for "
              "diagnostics, but the verdict will DEFER and refinement will target "
              "the question translation rather than CAR."
        )
    undeclared_gid = scoring._undeclared_group_reference(conclusion_expr, module)
    if undeclared_gid is not None:
        reason = (
            f"question conclusion references undeclared group {undeclared_gid!r} "
            "(forall/exists over a group_id absent from policy_vocabulary.groups)"
        )
        question_structural_reasons.append(reason)
        console.warn(
            reason + "; verifier-first mode still calls Phase 3. The verifier may return "
            "POLICY_MODEL_INVALID, which is itself a refinement diagnostic."
        )

    # Explicit matched Boolean constants are valid paper queries.
    # Lexical relevance is advisory; translation completeness is separate.
    is_bool_true = deontic_axioms._is_tautology_true(conclusion_expr)
    question_matched = bool(getattr(question_envelope, "matched", True))
    relevance_ok, irrelevant_sids = question_match.conclusion_relevant_to_question(
        question_text, conclusion_expr, name_map=name_map,
    )
    if question_matched and not is_bool_true and not relevance_ok:
        # NOTE: intentionally advisory only -- do NOT set question_matched
        # here. conclusion_relevant_to_question is a lexical token-overlap
        # heuristic and can false-reject genuine paraphrases whenever the
        # compiled symbol and question use different vocabulary. Surface it as a
        # warning so a human reviewing the trace can see the candidate
        # sinks looked topically unrelated, without silently overriding
        # a verdict the heuristic isn't reliable enough to override.
        console.warn(
            "Conclusion symbols share no content tokens with the question "
            f"(irrelevant: {', '.join(irrelevant_sids)}). This is often a "
            "genuine mismatch (Phase 2b ORed an unrelated outcome "
            "candidate in) but can also be a false alarm from this "
            "heuristic's limited vocabulary — verdict is NOT overridden; "
            "review the conclusion above."
        )
    # A conclusion that cannot be connected to the question's terminology is
    # not a sufficiently auditable target.  The prior runner left this as an
    # advisory heuristic after tuning it on development examples; the strict
    # benchmark policy chooses abstention rather than a potentially unrelated
    # yes/no commitment.
    conclusion_is_false_placeholder = (
        not question_matched and deontic_axioms._is_literal_bool(conclusion_expr, False)
    )
    unmatched_question_candidate_ids: list[str] = []
    if not question_matched:
        unmatched_question_candidate_ids = unmatched_question.plausible_outcome_candidates_for_unmatched_question(
            question_text, outcome_candidates, name_map=name_map
        )
        detail = (
            "Question translator returned matched=false"
            + (" with the protocol bool-false placeholder" if conclusion_is_false_placeholder else "")
            + f" (tautology_true={is_bool_true}, lexically_relevant={relevance_ok})."
        )
        console.warn(
            detail + " Target resolution will skip placeholders and retain meaningful candidates. "
            "This cannot authorize a committed answer; solver evidence is diagnostic only."
        )
        if unmatched_question_candidate_ids:
            console.field(
                "Unmatched candidate evidence",
                ", ".join(unmatched_question_candidate_ids),
            )
        else:
            console.field(
                "Unmatched candidate evidence",
                "none — question-local refinement requires another positive translation signal",
            )

    from app.translation.targets import TargetStatus, resolve_target
    target_resolution = resolve_target(
        conclusion=conclusion_expr, matched=question_matched,
        question_kind=getattr(question_envelope, "question_kind", "OTHER"), audit_ok=_audit_ok,
    )
    console.field("Target status", target_resolution.status.value)
    target_record = target_resolution.model_dump(mode="json")
    if consume_bundle is not None:
        current_manifest = frontier_bundle._load_manifest(Path(consume_bundle))
        current_manifest["target_resolution"] = target_record
        frontier_bundle._save_manifest(Path(consume_bundle), current_manifest)
    if run_dir is not None:
        (run_dir / "target_resolution.json").write_text(json.dumps(target_record, indent=2) + "\n")
    if not target_resolution.verifier_eligible:
        console.field("Verifier status", "NOT_REACHED")
        console.field("Gate reasons", "question_matched")
        # Resolve the review owner before returning: an absent CAR sink cannot
        # be repaired by repeatedly asking the question translator to select it.
        written = set()
        if consume_bundle is not None and state._REFINE_BUNDLE_MODE:
            written = refine_bundle.refine_unmatched_target(
                Path(consume_bundle), proposal_id=proposal_id,
                target_status=target_resolution.status,
                policy_text=evidence_text, policy_fragments=policy_unsupported_fragments,
                question_text=question_text, candidate_ids=unmatched_question_candidate_ids,
                blocking_ambiguity=refine_bundle._has_explicit_blocking_ambiguity(question_envelope),
            )
            console.field("Unmatched refinement owner", ",".join(sorted(written)) or "none")
            core_check._retire_unwritten_refine_fills(Path(consume_bundle), written)
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            args.item, "Question target unresolved: " + target_resolution.reason, gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
            target_status=target_resolution.status.value,
        )

    claim = Claim(
        claim_id    = "c-001",
        premise     = premise_expr,
        conclusion  = conclusion_expr,
        source_text = f"Q: {question_text}\nS: {scenario_text}",
        group_instantiations = group_instantiations,
    )

    print()
    console.ok("claim = Rules ∧ Premise ⊨ Conclusion")
    console.field("Claim", claim.claim_id)

    # ── PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question) ────────────────
    console.header("PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question)")
    print()

    smt_dump_session = None
    if args.smt_dump_dir:
        smt_dump_session = SmtDumpSession(
            directory=Path(args.smt_dump_dir),
            stem=args.item,
        )

    # Verification-only module: the policy plus deontic exclusion axioms
    # (may/must/must_not of the same action). `module` itself stays untouched
    # for sink inference, the semantic audit and the report -- see the block
    # comment above build_deontic_axiom_rules.
    verify_module, deontic_axiom_ids = deontic_axioms.with_deontic_axioms(
        module, rule_cls=Rule, expr_cls=Expr,
    )
    if deontic_axiom_ids:
        console.field("Deontic axioms", f"{len(deontic_axiom_ids)} added for verification "
              "(ban excludes permission/obligation of the same action)")

    from app.policy_builder.b0plus import apply_exception_default_to_claim, assumption_tag
    exception_default = getattr(args, "exception_default", "classical")
    claim, assumed_absent = apply_exception_default_to_claim(
        claim, verify_module, mode=exception_default,
    )
    assumption_line = assumption_tag(exception_default, assumed_absent)
    console.field("Assumptions", assumption_line)

    result = verify_claim(
        claim=claim,
        module=verify_module,
        timeout_ms=args.solver_timeout_ms,
        smt_dump_session=smt_dump_session,
    )

    if result.finding == Finding.IMPOSSIBLE_PREMISES:
        axiom_hits = [
            rid for rid in (getattr(result.evidence, "sufficient_rule_ids", ()) or ())
            if str(rid).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)
        ]
        if axiom_hits:
            console.warn(
                "The scenario triggers both a ban and a permission/obligation for "
                f"the same action (via {', '.join(axiom_hits)}). The policy as "
                "formalized contradicts itself on this scenario (typically a "
                "general ban plus an exception encoded as a separate rule with no "
                "priority). Abstaining rather than picking a side."
            )

    console.field("  Claim",   claim.claim_id)
    console.field("Finding",  result.finding.value)
    solver_statuses = dict(getattr(result.evidence, "solver_statuses", {}) or {})
    if solver_statuses:
        console.field(
            "Solver checks",
            "; ".join(f"{key}={value}" for key, value in solver_statuses.items()),
        )
        if result.finding == Finding.VALID:
            console.field("Proof query", "Rules ∧ Scenario ∧ ¬Conclusion = UNSAT")
        elif result.finding == Finding.INVALID:
            console.field("Proof query", "Rules ∧ Scenario ∧ Conclusion = UNSAT")
        elif result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            console.field("Proof query", "both Conclusion and ¬Conclusion are SAT")
        elif result.finding == Finding.IMPOSSIBLE_PREMISES:
            console.field("Proof query", "Rules ∧ Scenario = UNSAT")

    actionable_sat_suspect_ids: tuple[str, ...] = ()
    actionable_sat_suspect_reasons: dict[str, str] = {}
    sat_scenario_near_miss_diagnostics: list[dict[str, str]] = []
    suppressed_sat_suspects: dict[str, str] = {}
    if result.evidence:
        ev = result.evidence
        sat_raw_atoms: Any = None
        if consume_bundle is not None:
            try:
                sat_fc_payload = workfiles._read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                if isinstance(sat_fc_payload, dict):
                    sat_raw_atoms = sat_fc_payload.get("atoms")
            except Exception:
                # Refinement routing is diagnostic-only. Failure to recover raw CAR
                # provenance must never change the verifier result.
                sat_raw_atoms = None
        (
            actionable_sat_suspect_ids,
            actionable_sat_suspect_reasons,
            sat_scenario_near_miss_diagnostics,
            suppressed_sat_suspects,
        ) = sat_diagnostics._sat_suspect_refinement_route(
            module,
            premise_expr,
            scenario_text,
            tuple(
                rid for rid in (getattr(ev, "suspect_rule_ids", ()) or ())
                if not str(rid).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)
            ),
            name_map=name_map,
            raw_atoms=sat_raw_atoms,
        )
        if suppressed_sat_suspects:
            console.field(
                "SAT non-CAR suspects suppressed/rerouted",
                str(len(suppressed_sat_suspects)),
            )
        if sat_scenario_near_miss_diagnostics:
            console.field(
                "SAT scenario-mapping near misses",
                str(len(sat_scenario_near_miss_diagnostics)),
            )
        if ev.sufficient_rule_ids:
            console.field("Rules", ", ".join(ev.sufficient_rule_ids))
        if ev.supports_conclusion:
            console.field("Satisfying", "")
            for k, v in ev.supports_conclusion.items():
                print(f"    {k} = {v}")
        if ev.refutes_conclusion:
            console.field("Counter-ex", "")
            for k, v in ev.refutes_conclusion.items():
                print(f"    {k} = {v}")
        if actionable_sat_suspect_ids:
            print()
            console.warn("CAR rules with independent structural risk on the SAT frontier:")
            rules_by_id = {rule.rule_id: rule for rule in verify_module.rules}
            for rule_id in actionable_sat_suspect_ids:
                rule = rules_by_id.get(rule_id)
                if rule is None:
                    print(f"    {rule_id}")
                    continue
                antecedent = rule.assertion.antecedent if rule.assertion.op.value == "implies" else None
                antecedent_text = render_expr(antecedent, name_map=name_map) if antecedent is not None else "<no explicit premise>"
                print(f"    {rule_id}: {rule.name}")
                print(f"      premise = {antecedent_text}  [FALSE in SAT model]")

    # ── Progressive-frontier diagnostics (no verdict/refinement effect) ───────
    scenario_grounding_candidates: list[dict[str, Any]] = []
    scenario_grounding_decisions: list[dict[str, Any]] = []
    scenario_grounding_preview_report: dict[str, Any] | None = None
    scenario_grounding_review_current = False

    # These frontier analyses intentionally run only in --refine-bundle mode.
    # They never inspect gold answers/evidence and never change a verdict. The
    # stricter action-identity candidate subset may emit an isolated review pack;
    # the older SAT/premise/action-neighbor diagnostics remain logging-only.
    if state._REFINE_BUNDLE_MODE:
        matched_for_diag = bool(getattr(question_envelope, "matched", True))
        if matched_for_diag and result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            blocker_diag = frontier_diagnostics.sat_antecedent_blocker_diagnostics(
                module,
                premise_expr,
                scenario_text,
                conclusion_expr,
                name_map=name_map,
            )
            counts = blocker_diag["counts"]
            console.field(
                "Diagnostic SAT blockers",
                "target_rules={target_rule_count}; satisfied={satisfied}; "
                "contradicted={contradicted}; open_input={open_input}; "
                "scenario_near_miss={scenario_near_miss}; "
                "policy_derived={policy_derived}; complex={complex}".format(
                    target_rule_count=blocker_diag["target_rule_count"], **counts
                ),
            )
            for row in blocker_diag["rules"]:
                blockers = [
                    f"{dep['symbol_id']}:{dep['kind']}"
                    for dep in row["dependencies"]
                    if dep["kind"] != "satisfied"
                ]
                if blockers or row["complex_terms"]:
                    print(
                        f"    SAT blocker rule {row['rule_id']}: "
                        + (", ".join(blockers) if blockers else "")
                        + (f"; complex_terms={row['complex_terms']}" if row["complex_terms"] else "")
                    )

            scenario_grounding_candidates = frontier_diagnostics.scenario_grounding_review_candidates(
                blocker_diag, scenario_text, name_map=name_map,
            )
            console.field("Scenario grounding candidates", str(len(scenario_grounding_candidates)))
            for candidate in scenario_grounding_candidates:
                print(
                    "    SCENARIO_GROUNDING_CANDIDATE "
                    f"id={candidate['candidate_id']} symbol={candidate['symbol_id']} "
                    f"desired={int(bool(candidate['desired']))} "
                    f"rules={','.join(candidate['rule_ids']) or '?'} "
                    f"evidence_sentences={len(candidate['evidence_sentences'])}"
                )

            if consume_bundle is not None:
                grounding_json = Path(consume_bundle) / f"{core_check.SCENARIO_GROUNDING_PHASE}.json"
                grounding_preview_json = Path(consume_bundle) / "scenario_grounding_preview.json"
                if scenario_grounding_candidates and frontier_bundle._phase_filled(grounding_json):
                    raw_grounding = workfiles._read_json_maybe_fenced(grounding_json)
                    scenario_grounding_decisions = frontier_diagnostics._validate_scenario_grounding_review(
                        raw_grounding,
                        scenario_grounding_candidates,
                        scenario_text=scenario_text,
                    )
                    scenario_grounding_review_current = True
                    grounding_counts = Counter(
                        d["relation"] for d in scenario_grounding_decisions
                    )
                    grounding_downgraded = [
                        d for d in scenario_grounding_decisions if d.get("validation_warning")
                    ]
                    console.field(
                        "Scenario grounding review",
                        "; ".join([
                            *(
                                f"{kind}={grounding_counts.get(kind, 0)}"
                                for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                            ),
                            f"downgraded={len(grounding_downgraded)}",
                        ]),
                    )
                    for decision in grounding_downgraded:
                        console.warn(
                            "[SCENARIO_GROUNDING_REVIEW_DOWNGRADE] "
                            f"{decision['candidate_id']}: {decision['validation_warning']}; "
                            "treating as uncertain."
                        )
                    grounding_preview = frontier_diagnostics.build_scenario_grounding_preview(
                        premise_expr, scenario_grounding_decisions, expr_cls=Expr,
                    )
                    grounding_preview_result = result
                    if grounding_preview["changed"]:
                        grounding_claim = claim.model_copy(
                            update={"premise": grounding_preview["premise"]}
                        )
                        grounding_preview_result = verify_claim(
                            claim=grounding_claim,
                            module=verify_module,
                            timeout_ms=args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_grounding_finding = answer_gates._finding_value(result.finding)
                    new_grounding_finding = answer_gates._finding_value(grounding_preview_result.finding)
                    grounding_transition = f"{old_grounding_finding}->{new_grounding_finding}"
                    console.field(
                        "Scenario grounding dry-run",
                        f"added_literals={len(grounding_preview['added'])}; "
                        f"conflicts={len(grounding_preview['conflicts'])}; "
                        f"transition={grounding_transition}",
                    )
                    base_phase_hashes = {
                        phase: frontier_bundle._sha256_file(Path(consume_bundle) / filename)
                        for phase, filename in (
                            ("car", "formalize_car.json"),
                            ("scenario", "scenario.json"),
                            ("question", "question.json"),
                        )
                    }
                    scenario_grounding_preview_report = {
                        "schema_version": "0.2",
                        "proposal_id": proposal_id,
                        "scenario_text_sha256": frontier_bundle._sha256_text(scenario_text),
                        "base_phase_sha256": base_phase_hashes,
                        "review_sha256": frontier_bundle._sha256_file(grounding_json),
                        "candidate_sha256": frontier_bundle._sha256_text(json.dumps(
                            refine_apply._canonical_json_value(scenario_grounding_candidates),
                            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                        )),
                        "candidates": scenario_grounding_candidates,
                        "validated_decisions": scenario_grounding_decisions,
                        "review_counts": {
                            kind: int(grounding_counts.get(kind, 0))
                            for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                        },
                        "added_literals": grounding_preview["added"],
                        "conflicts": grounding_preview["conflicts"],
                        "old_finding": old_grounding_finding,
                        "preview_finding": new_grounding_finding,
                        "transition": grounding_transition,
                        "committed": False,
                    }
                    grounding_preview_json.write_text(
                        json.dumps(scenario_grounding_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Scenario-grounding result was dry-run only; live scenario.json "
                        "and premise remain unchanged."
                    )
                elif grounding_preview_json.exists() and not frontier_bundle._phase_filled(grounding_json):
                    grounding_preview_json.unlink()

        if matched_for_diag and result.finding in (Finding.VALID, Finding.INVALID):
            premise_diag = frontier_diagnostics.premise_core_grounding_diagnostics(
                claim=claim,
                premise_expr=premise_expr,
                scenario_text=scenario_text,
                module=module,
                verify_module=verify_module,
                verify_claim_fn=verify_claim,
                original_finding=result.finding,
                expr_cls=Expr,
                timeout_ms=args.solver_timeout_ms,
            )
            console.field(
                "Diagnostic premise core",
                f"load_bearing={premise_diag['load_bearing']}; "
                f"weak_grounding={premise_diag['load_bearing_weak_grounding']}; "
                f"terms_checked={len(premise_diag['terms'])}",
            )
            for term in premise_diag["terms"]:
                if term["load_bearing"]:
                    grounding = "grounded" if term["grounded"] else "WEAK_GROUNDING"
                    print(
                        "    Premise-core term "
                        f"#{term['index']} [{grounding}] "
                        f"symbols={','.join(term['symbols']) or '<complex/no-ref>'}; "
                        f"without={term['finding_without']}"
                    )

        if matched_for_diag:
            neighbor_rows = action_identity.action_neighbor_diagnostics(module, conclusion_expr)
            console.field("Diagnostic action neighbors", str(len(neighbor_rows)))
            for row in neighbor_rows:
                console.warn(
                    "[ACTION_NEIGHBOR] queried "
                    f"{row['query_symbol']} ({row['query_action_id'] or 'no-action-id'}) "
                    f"has restriction-like neighbor {row['neighbor_symbol']} "
                    f"({row['neighbor_action_id'] or 'no-action-id'}) via {row['rule_id']} "
                    f"relation={row['relation'] or '?'} modality={row['modality'] or '?'} "
                    f"lexical_coverage={row['coverage']:.3f}. Diagnostic only; no rewrite."
                )

        identity_candidates = action_identity.action_identity_refinement_candidates(
            module,
            conclusion_expr,
            finding_value=answer_gates._finding_value(result.finding),
            policy_text=evidence_text,
        ) if matched_for_diag else []
        if identity_candidates:
            identity_candidates = action_identity.annotate_action_identity_effect_relevance(
                identity_candidates,
                claim=claim,
                verify_module=verify_module,
                verify_claim_fn=verify_claim,
                expr_cls=Expr,
                timeout_ms=args.solver_timeout_ms,
            )
        console.field("Action identity candidates", str(len(identity_candidates)))
        identity_review_candidates = action_identity.select_action_identity_review_candidates(identity_candidates)
        if identity_candidates:
            raw_trigger_counts = Counter(row["trigger"] for row in identity_candidates)
            review_trigger_counts = Counter(row["trigger"] for row in identity_review_candidates)
            console.field(
                "Action identity review candidates",
                f"{len(identity_review_candidates)}/{len(identity_candidates)}; "
                + ", ".join(
                    f"{kind}={review_trigger_counts.get(kind, 0)}/{raw_trigger_counts.get(kind, 0)}"
                    for kind in ("alternate_sink", "detached_restriction")
                ),
            )
        for row in identity_candidates:
            gap = "?" if row["source_gap"] is None else str(row["source_gap"])
            print(
                "    ACTION_IDENTITY_CANDIDATE "
                f"trigger={row['trigger']} query={row['query_symbol']} "
                f"neighbor={row['neighbor_symbol']} shared={row['shared_tokens']} "
                f"coverage={row['coverage']:.3f} predicate_match={int(row['predicate_match'])} "
                f"source_gap={gap} neighbor_entailment={row.get('neighbor_entailment_finding', '?')} "
                f"effect_relevant={int(bool(row.get('effect_relevant')))}"
            )

        # Chunk 2: when the isolated semantic review has been filled, validate
        # it against *this exact current candidate set* and preview the resulting
        # unified theory entirely in memory.  No live CAR/scenario/question or
        # action metadata is changed here.
        identity_review_decisions: list[dict[str, Any]] = []
        identity_preview_report: dict[str, Any] | None = None
        identity_review_current = False
        if consume_bundle is not None and not core_check._LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_bundle = Path(consume_bundle)
            identity_json = identity_bundle / f"{core_check.ACTION_IDENTITY_PHASE}.json"
            identity_prompt = identity_bundle / f"{core_check.ACTION_IDENTITY_PHASE}.prompt.txt"
            identity_preview = identity_bundle / "action_identity_preview.json"
            identity_zip = frontier_bundle._isolated_zip_path(identity_bundle, core_check.ACTION_IDENTITY_PHASE)
            if any(path.exists() for path in (identity_json, identity_prompt, identity_preview, identity_zip)):
                console.warn(
                    "Retiring top-level action-identity artifacts: Step 24 no longer "
                    "consumes action-identity reviews."
                )
                action_identity_review._archive_action_identity_generation(
                    identity_bundle, bucket="retired-action-identity-step24"
                )
        if consume_bundle is not None and core_check._LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_json = Path(consume_bundle) / f"{core_check.ACTION_IDENTITY_PHASE}.json"
            preview_json = Path(consume_bundle) / "action_identity_preview.json"
            if frontier_bundle._phase_filled(identity_json):
                identity_review_raw = workfiles._read_json_maybe_fenced(identity_json)
                if not isinstance(identity_review_raw, dict) or identity_review_raw.get("schema_version") != "0.2":
                    legacy_version = (
                        identity_review_raw.get("schema_version")
                        if isinstance(identity_review_raw, dict) else "unknown"
                    )
                    print(
                        "  Retiring legacy refine_action_identity review "
                        f"(schema_version={legacy_version!r}); generating a fresh v0.2 semantic pack."
                    )
                    action_identity_review._archive_legacy_action_identity_review(Path(consume_bundle))
                else:
                    identity_review_decisions = action_identity_review._validate_action_identity_review(
                        identity_review_raw, identity_review_candidates
                    )
                    identity_review_current = True
                    relation_counts = Counter(d["relation"] for d in identity_review_decisions)
                    downgraded = [d for d in identity_review_decisions if d.get("validation_warning")]
                    console.field(
                        "Action identity review",
                        "; ".join(
                            [
                                *(
                                    f"{kind}={relation_counts.get(kind, 0)}"
                                    for kind in (
                                        "equivalent_proposition", "same_action_family",
                                        "same_action_constrained", "distinct_action", "uncertain",
                                    )
                                ),
                                f"downgraded={len(downgraded)}",
                            ]
                        ),
                    )
                    for decision in downgraded:
                        console.warn(
                            "[ACTION_IDENTITY_REVIEW_DOWNGRADE] "
                            f"{decision['query_symbol']} vs {decision['neighbor_symbol']}: "
                            f"{decision['validation_warning']}; treating as uncertain."
                        )
                    candidate_by_pair = {
                        (str(c.get("query_symbol") or ""), str(c.get("neighbor_symbol") or "")): c
                        for c in identity_review_candidates
                    }
                    effect_decisions = [
                        d for d in identity_review_decisions
                        if (candidate_by_pair.get((d["query_symbol"], d["neighbor_symbol"])) or {}).get("effect_relevant")
                    ]
                    effect_filtered = len(identity_review_decisions) - len(effect_decisions)
                    console.field(
                        "Action identity effect gate",
                        f"eligible={len(effect_decisions)}; filtered={effect_filtered}",
                    )
                    identity_preview = action_identity_review.build_action_identity_preview(
                        module, premise_expr, conclusion_expr, effect_decisions
                    )
                    preview_result = result
                    preview_axiom_ids: list[str] = []
                    if identity_preview["changed"]:
                        preview_verify_module, preview_axiom_ids = deontic_axioms.with_deontic_axioms(
                            identity_preview["module"], rule_cls=Rule, expr_cls=Expr
                        )
                        preview_claim = claim.model_copy(update={
                            "premise": identity_preview["premise"],
                            "conclusion": identity_preview["conclusion"],
                        })
                        preview_result = verify_claim(
                            claim=preview_claim,
                            module=preview_verify_module,
                            timeout_ms=args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_finding = answer_gates._finding_value(result.finding)
                    new_finding = answer_gates._finding_value(preview_result.finding)
                    transition = f"{old_finding}->{new_finding}"
                    console.field(
                        "Action identity dry-run",
                        f"equivalent_pairs={identity_preview['equivalent_pairs']}; "
                        f"family_pairs={identity_preview['family_pairs']}; "
                        f"constrained_pairs={len(identity_preview['constrained_pairs'])}; "
                        f"components={len(identity_preview['components'])}; "
                        f"ref_rewrites={len(identity_preview['ref_mapping'])}; "
                        f"rule_expr_rewrites={identity_preview['rewritten_refs']}; "
                        f"transition={transition}",
                    )
                    identity_preview_report = {
                        "schema_version": "0.2",
                        "review_counts": {
                            kind: int(relation_counts.get(kind, 0))
                            for kind in (
                                "equivalent_proposition", "same_action_family",
                                "same_action_constrained", "distinct_action", "uncertain",
                            )
                        },
                        "equivalent_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "equivalent_proposition"
                        ],
                        "family_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "same_action_family"
                        ],
                        "constrained_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                                "constraint_summary": d["constraint_summary"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "same_action_constrained"
                        ],
                        "components": identity_preview["components"],
                        "reference_mapping": identity_preview["ref_mapping"],
                        "old_finding": old_finding,
                        "preview_finding": new_finding,
                        "transition": transition,
                        "preview_deontic_axioms": list(preview_axiom_ids),
                        "effect_gate": {
                            "eligible_decisions": len(effect_decisions),
                            "filtered_decisions": effect_filtered,
                        },
                        "committed": False,
                    }
                    preview_json.write_text(
                        json.dumps(identity_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Action-identity result was dry-run only; live policy and Phase-2 "
                        "JSONs remain unchanged."
                    )
            elif preview_json.exists():
                # A preview is derived from a particular filled review. Do not
                # leave a stale preview around after the fill has been cleared.
                preview_json.unlink()
    else:
        identity_candidates = []
        identity_review_candidates = []
        identity_review_decisions = []
        identity_preview_report = None
        identity_review_current = False

    # ── soundness-fix-plan.md Issue 1b: confirmatory re-verify ────────────────
    # Only fires when there's actually something to downgrade (a PASS or a
    # FAIL) and a reason to distrust it (an unwarranted sink survived Phase
    # 2a's repair pass). Checks whether the fact was actually load-bearing
    # rather than downgrading on presence alone -- a scenario can state
    # other, real facts alongside an ungrounded one, and those should still
    # earn whichever result they honestly support. Covers both directions:
    # a bare positive sink ref can force a false VALID (premise directly
    # contains the conclusion), and a bare negative sink ref can just as
    # easily force a false INVALID (premise directly contains the negated
    # conclusion). Same mechanism, opposite polarity,
    # equally an active wrong answer rather than a missed one -- so this
    # checks "did the finding change at all when the unwarranted fact(s)
    # are removed", not "is it still VALID specifically".
    sink_load_bearing = False
    if result.finding in (Finding.VALID, Finding.INVALID) and unwarranted_sink_symbols:
        stripped_premise = Expr.model_validate(
            answer_gates._strip_symbols_from_expr(premise_expr.model_dump(), unwarranted_sink_symbols)
        )
        confirmatory_claim = claim.model_copy(update={"premise": stripped_premise})
        confirmatory_result = verify_claim(
            claim=confirmatory_claim,
            module=verify_module,
            timeout_ms=args.solver_timeout_ms,
            smt_dump_session=smt_dump_session,
        )
        if confirmatory_result.finding != result.finding:
            sink_load_bearing = True
            console.warn(
                f"{result.finding.value} depends on the unwarranted sink "
                f"fact(s) flagged during Phase 2a ({', '.join(unwarranted_sink_symbols)}): "
                "a confirmatory re-verify with those fact(s) removed found "
                f"{confirmatory_result.finding.value} instead. Downgrading "
                f"to abstain rather than accepting this {result.finding.value}."
            )
        else:
            console.ok(
                "Unwarranted sink fact(s) flagged during Phase 2a "
                f"({', '.join(unwarranted_sink_symbols)}) were not actually "
                f"load-bearing for this {result.finding.value} -- a "
                f"confirmatory re-verify without them still found "
                f"{result.finding.value}."
            )

    # ── Heuristic (Option 3) second pass ────────────────────────────────────
    # Only attempted when the PRIMARY (sound) pass was inconclusive, and only
    # ever used to potentially add a "yes" -- never to change a VALID or
    # INVALID primary finding, and never silently merged into a plain PASS.
    # See build_heuristic_sufficiency_rules for what's being added and why.
    heuristic_result = None
    heuristic_rule_ids: list[str] = []
    if args.allow_heuristic and result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:  # P1 quarantined
        heuristic_rules = formalize.build_heuristic_sufficiency_rules(module)
        if heuristic_rules:
            heuristic_module = module.model_copy(
                update={"rules": [*module.rules, *heuristic_rules]},
            )
            candidate_result = verify_claim(
                claim=claim,
                module=heuristic_module,
                timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            if candidate_result.finding == Finding.VALID:
                heuristic_result = candidate_result
                heuristic_rule_ids = [r.rule_id for r in heuristic_rules]
                print()
                console.warn(
                    "Primary (sound) verification was inconclusive. Retrying "
                    f"with {len(heuristic_rules)} heuristic sufficiency rule(s) "
                    "that treat a stated 'must:' criteria list as complete -- "
                    "NOT a sound proof. Reported as a separate verdict tier, "
                    "never merged into a plain PASS."
                )
                console.field("Heuristic Finding", heuristic_result.finding.value)
                console.field("Heuristic rules", ", ".join(heuristic_rule_ids))
            # else: inconclusive or contradictory even with the heuristic
            # rules added -- discard silently and keep the primary finding.
            # The heuristic pass must never be able to turn an abstain into
            # a "no", only ever into a clearly-labeled "yes".

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    print(console._c(constants.SEPARATOR, "90"))

    ground_truth = ""
    if answers and not item.get("not_answerable"):
        ground_truth = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()


    # The accepted theory has exactly the paper's four-way logical finding.
    # Robustness checks are normally diagnostic; the explicit fragmentation
    # 'abstain' mode is a strict answer/refinement gate for load-bearing ambiguity.
    primary_polarity_abstain = False
    narrow_permission_abstain = False
    finding_already_conclusive = result.finding in (Finding.VALID, Finding.INVALID)
    fragmentation_abstain = False
    fragment_rule_ids: tuple[str, ...] = ()
    robustness_diagnostics: dict[str, Any] = {}
    if args.necessity_diagnostic:
        try:
            necessity_ok, reasons = outcomes.discharge_necessary_guards_with_scenario(
                module=verify_module, premise_expr=premise_expr,
                conclusion_expr=conclusion_expr, group_instantiations=group_instantiations,
                verify_claim_fn=verify_claim, finding_cls=Finding, claim_cls=Claim,
                expr_cls=Expr, timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session)
            robustness_diagnostics["necessity"] = {"passed": necessity_ok, "reasons": reasons}
        except Exception as error:
            robustness_diagnostics["necessity"] = {"error": str(error)}
    fragmentation_reasons: list[str] = []
    if args.fragmentation_gate != "off" and result.finding == Finding.VALID:
        try:
            fragmentation_ok, reasons, ids = fragmentation.check_fragmented_conjunction_sensitivity(
                verify_module=verify_module, groups=fragmentation.find_fragmented_sufficiency_groups(module),
                core_rule_ids=result.evidence.sufficient_rule_ids, expr_cls=Expr,
                finding_fn=lambda alternative: answer_gates._finding_value(verify_claim(
                    claim=claim, module=alternative, timeout_ms=args.solver_timeout_ms).finding))
            fragment_rule_ids = tuple(ids)
            fragmentation_reasons = list(reasons)
            robustness_diagnostics["fragmentation"] = {
                "passed": fragmentation_ok, "reasons": reasons, "rule_ids": list(ids)}
            if not fragmentation_ok and args.fragmentation_gate == "abstain":
                fragmentation_abstain = True
        except Exception as error:
            robustness_diagnostics["fragmentation"] = {"error": str(error)}
            if args.fragmentation_gate == "abstain":
                fragmentation_abstain = True
                fragmentation_reasons = [
                    f"fragmentation sensitivity check failed closed: {type(error).__name__}: {error}"
                ]
    if robustness_diagnostics:
        console.field("Extraction diagnostics", json.dumps(robustness_diagnostics))

    relevant_scenario_symbol_ids = outcomes.verification_relevant_symbol_ids(
        module, result, conclusion_expr
    )
    scenario_unsupported_relevant_matches = question_match._unsupported_fragments_overlapping_symbol_ids(
        getattr(premise_envelope, "unsupported_fragments", ()) or (),
        relevant_scenario_symbol_ids,
        name_map=name_map,
    )
    if scenario_unsupported_relevant_matches:
        console.field(
            "Verifier-relevant scenario leftovers",
            str(len(scenario_unsupported_relevant_matches)),
        )

    # Phase-2 ambiguity notes are advisory unless the translator explicitly
    # marks one as blocking.  Older fills often carry explanatory ambiguity
    # comments without a blocking flag; those must not veto a valid translation
    # or force an otherwise unnecessary refinement pack.
    scenario_has_ambiguity = refine_bundle._has_explicit_blocking_ambiguity(premise_envelope)
    question_has_ambiguity = refine_bundle._has_explicit_blocking_ambiguity(question_envelope)
    has_ambiguity = scenario_has_ambiguity or question_has_ambiguity

    # Step 21: query-local unsupported-policy materiality. Restrict the first
    # experiment to cases where this gate is actually hiding a definite solver
    # answer; inconclusive SAT cases cannot become committed merely by releasing
    # the coverage gate and therefore are left for later policy repair.
    policy_materiality_candidates: list[dict[str, Any]] = []
    policy_materiality_decisions: list[dict[str, Any]] = []
    policy_materiality_preview: dict[str, Any] | None = None
    policy_materiality_review_current = False
    if (
        state._REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and question_matched
        and finding_already_conclusive
        and policy_overlap_unresolved_matches
    ):
        policy_materiality_candidates = trust_reviews.policy_materiality_review_candidates(
            policy_unsupported_fragments,
            policy_overlap_unresolved_matches,
            policy_text=evidence_text,
            query_proposition=render_expr(conclusion_expr, name_map=name_map),
            conclusion_expr=conclusion_expr,
        )
        console.field("Policy materiality candidates", str(len(policy_materiality_candidates)))
        materiality_json = Path(consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
        materiality_preview_json = Path(consume_bundle) / "policy_materiality_preview.json"
        if policy_materiality_candidates and frontier_bundle._phase_filled(materiality_json):
            raw_materiality = workfiles._read_json_maybe_fenced(materiality_json)
            try:
                policy_materiality_decisions = trust_reviews._validate_policy_materiality_review(
                    raw_materiality, policy_materiality_candidates
                )
            except bench_errors.BenchConfigError as materiality_exc:
                # Candidate-set changes are ordinary lifecycle churn after CAR/question
                # updates. A stale historical review must not abort the item; archive
                # the generation and let the pack emitter below create a fresh one.
                msg = str(materiality_exc)
                freshness_error = (
                    "stale/unknown policy-materiality candidate_id" in msg
                    or "policy-materiality review omitted candidate(s)" in msg
                )
                if not freshness_error:
                    raise
                console.warn(
                    "Retiring stale policy-materiality review after candidate-set "
                    f"change ({msg.removeprefix('ERROR: ').strip()})"
                )
                action_identity_review._archive_policy_materiality_generation(
                    Path(consume_bundle), bucket="stale-policy-materiality"
                )
                policy_materiality_decisions = []
                policy_materiality_review_current = False
                if materiality_preview_json.exists():
                    materiality_preview_json.unlink()
            else:
                policy_materiality_review_current = True
                relation_counts = Counter(d["relation"] for d in policy_materiality_decisions)
                downgraded = [d for d in policy_materiality_decisions if d.get("validation_warning")]
                console.field(
                    "Policy materiality review",
                    "; ".join([
                        *(
                            f"{kind}={relation_counts.get(kind, 0)}"
                            for kind in ("affects_query", "unrelated", "representable_missing_rule", "uncertain")
                        ),
                        f"downgraded={len(downgraded)}",
                    ]),
                )
                for decision in downgraded:
                    console.warn(
                        "[POLICY_MATERIALITY_REVIEW_DOWNGRADE] "
                        f"{decision['candidate_id']}: {decision['validation_warning']}; "
                        "treating as uncertain."
                    )
                policy_materiality_preview = trust_reviews.build_policy_materiality_preview(
                    policy_overlap_unresolved_matches, policy_materiality_decisions
                )
        elif materiality_preview_json.exists() and not frontier_bundle._phase_filled(materiality_json):
            materiality_preview_json.unlink()


    # Step 22: proof trust / question-target fidelity.  Materiality answers only
    # whether unsupported source text is relevant; it cannot establish that the
    # definite proof hidden behind that gate is itself faithful.  Audit only the
    # cases where Step 21 would fully release the overlap gate.
    proof_trust_review_input: dict[str, Any] | None = None
    proof_trust_review: dict[str, Any] | None = None
    proof_trust_preview: dict[str, Any] | None = None
    proof_trust_review_current = False
    if (
        core_check._LEGACY_STEP22_PROOF_TRUST_RUNTIME
        and
        state._REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and policy_materiality_preview is not None
        and policy_materiality_preview.get("gate_released")
    ):
        core_ids = tuple(getattr(getattr(result, "evidence", None), "sufficient_rule_ids", ()) or ())
        core_entries = trust_reviews._proof_trust_core_entries_from_bundle(
            Path(consume_bundle), module=module, core_rule_ids=core_ids, name_map=name_map,
        )
        proof_trust_review_input = trust_reviews.build_proof_trust_input(
            module=module,
            conclusion_expr=conclusion_expr,
            question_text=question_text,
            scenario_text=scenario_text,
            policy_text=evidence_text,
            question_kind=str(getattr(question_envelope, "question_kind", "") or ""),
            name_map=name_map,
            source_candidates=outcome_candidates,
            core_rule_ids=core_ids,
            lexical_relevance_ok=relevance_ok,
            lexical_irrelevant_sids=irrelevant_sids,
        )
        proof_trust_review_input["core_rules"] = core_entries
        proof_trust_review_input["deterministic_diagnostics"] = {
            "core_risk_reasons": core_check.core_check_risk_reasons(
                core_rules=core_entries,
                conclusion_expr=conclusion_expr,
                source_candidates=outcome_candidates,
            ),
            "lexical_relevance_ok": bool(relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (irrelevant_sids or ())],
        }
        console.field(
            "Proof trust candidates",
            f"target=1; core_rules={len(core_entries)}; "
            f"risk_reasons={len(proof_trust_review_input['deterministic_diagnostics']['core_risk_reasons'])}",
        )
        trust_json = Path(consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
        trust_preview_json = Path(consume_bundle) / "proof_trust_preview.json"
        if core_entries and frontier_bundle._phase_filled(trust_json):
            raw_trust = workfiles._read_json_maybe_fenced(trust_json)
            proof_trust_review = trust_reviews._validate_proof_trust_review(
                raw_trust, review_input=proof_trust_review_input,
            )
            proof_trust_preview = trust_reviews.build_proof_trust_preview(proof_trust_review)
            proof_trust_review_current = True
            console.field(
                "Proof trust review",
                f"target={proof_trust_preview['target_verdict']}; "
                f"core_faithful={proof_trust_preview['core_faithful']}; "
                f"core_unfaithful={proof_trust_preview['core_unfaithful']}; "
                f"core_uncertain={proof_trust_preview['core_uncertain']}; "
                f"downgraded={proof_trust_preview['downgraded']}; "
                f"trusted={str(proof_trust_preview['trusted']).lower()}",
            )
        elif trust_preview_json.exists() and not frontier_bundle._phase_filled(trust_json):
            trust_preview_json.unlink()

    # Step 24 consolidation: unsupported-source materiality is independent of
    # whether the hidden proof is trustworthy.  Trust now has three explicit
    # owners: compiler-native source lineage, deterministic target structure,
    # and the existing source-semantic core_check review.  Step-22 proof-trust
    # and Step-23 target-fidelity prompts are historical only and are no longer
    # emitted by current rounds.
    proof_provenance: dict[str, Any] | None = None
    target_structure: dict[str, Any] | None = None
    core_semantic_status: dict[str, Any] | None = None
    step24_core_ids: tuple[str, ...] = ()
    target_fidelity_review_input = None
    target_fidelity_review = None
    target_fidelity_preview = None
    target_fidelity_review_current = False
    if (
        state._REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and policy_materiality_preview is not None
        and policy_materiality_preview.get("gate_released")
    ):
        step24_core_ids = tuple(
            getattr(getattr(result, "evidence", None), "sufficient_rule_ids", ()) or ()
        )
        step24_core_entries = trust_reviews._proof_trust_core_entries_from_bundle(
            Path(consume_bundle), module=module, core_rule_ids=step24_core_ids, name_map=name_map,
        )
        step24_rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
        proof_provenance = trust_reviews.build_core_provenance_lineage(
            core_rules=step24_core_entries,
            rules_by_id=step24_rules_by_id,
            name_map=name_map,
            policy_text=evidence_text,
        )
        target_structure = trust_reviews.deterministic_target_structure_audit(
            module=module, conclusion_expr=conclusion_expr,
            source_candidates=outcome_candidates, name_map=name_map,
        )
        core_semantic_status = trust_reviews.core_semantic_faithfulness_from_bundle(
            Path(consume_bundle), required_rule_ids=step24_core_ids, policy_text=evidence_text,
        )
        console.field(
            "Proof provenance",
            f"core_rules={len(step24_core_entries)}; mapped={proof_provenance['mapped']}; "
            f"trusted_rules={proof_provenance['trusted_rules']}; failures={proof_provenance['failures']}; "
            f"trusted={str(proof_provenance['trusted']).lower()}",
        )
        console.field(
            "Target structure",
            f"trusted={str(target_structure['trusted']).lower()}; "
            f"reasons={len(target_structure['reasons'])}",
        )
        console.field(
            "Core semantic faithfulness",
            f"trusted={str(core_semantic_status['trusted']).lower()}; "
            f"reviewed={core_semantic_status['reviewed']}; "
            f"reason={core_semantic_status['reason'] or 'all current core rules faithful'}",
        )

    # Effective gate inputs. With every gate flag at its default these equal the
    # raw values, i.e. prior behavior.
    _gate_finding_value = answer_gates._finding_value(result.finding)
    gate_question_unsupported = answer_gates._question_unsupported_gate(
        args.question_unsupported_gate,
        question_unsupported=question_unsupported,
        relevant_matches=question_unsupported_relevant_matches,
        finding_value=_gate_finding_value,
        conclusion_is_bool_literal=answer_gates._expression_op_value(conclusion_expr) == "bool",
    )
    gate_has_ambiguity = answer_gates._ambiguity_gate(
        args.ambiguity_gate,
        has_ambiguity=has_ambiguity,
        finding_already_conclusive=finding_already_conclusive,
    )
    if question_unsupported:
        console.field(
            "Question gate",
            f"mode={args.question_unsupported_gate}; "
            f"{'vetoes' if gate_question_unsupported else 'released'}",
        )
    # Legacy checks are computed and logged on every run (so one log set can
    # answer "what would they have caught") but only enforced with the flag.
    try:
        _legacy_flags = answer_gates._legacy_answer_gate_flags(
            conclusion=conclusion_expr,
            finding_value=_gate_finding_value,
            question_text=question_text,
            outcome_candidates=outcome_candidates,
            is_bool_true=is_bool_true,
        )
    except Exception as legacy_exc:
        # Logging-only unless --legacy-answer-gates is set; never let the probe
        # change or break an ordinary run, but never silently skip enforcement.
        if args.legacy_answer_gates:
            raise
        console.warn(f"legacy answer-gate probe failed ({type(legacy_exc).__name__}: {legacy_exc}); not logged")
        _legacy_flags = {"tautology": False, "polarity": False, "narrow_permission": False}
    primary_polarity_abstain = _legacy_flags["polarity"]
    narrow_permission_abstain = _legacy_flags["narrow_permission"]
    _ablated_gates = frozenset(args.ablate_gate)
    _all_fired: list[str] = []
    force_abstain, strict_translation_reasons = answer_gates._compute_force_abstain(
        finding_already_conclusive=finding_already_conclusive,
        formalization_uncertain=formalization_uncertain,
        scenario_unsupported=scenario_unsupported,
        question_unsupported=gate_question_unsupported,
        sink_load_bearing=sink_load_bearing,
        audit_ok=_audit_ok,
        question_matched=question_matched,
        is_bool_true=is_bool_true,
        has_ambiguity=gate_has_ambiguity,
        primary_polarity_abstain=primary_polarity_abstain,
        narrow_permission_abstain=narrow_permission_abstain,
        policy_unsupported=bool(policy_unsupported_fragments),
        policy_unsupported_query_overlap=bool(policy_gate_matches),
        scenario_structural_issue=bool(scenario_structural_reasons),
        question_structural_issue=bool(question_structural_reasons),
        fragmentation_abstain=fragmentation_abstain,
        ablate=_ablated_gates,
        legacy_answer_gates=args.legacy_answer_gates,
        fired_out=_all_fired,
    )
    _hard_fired = [
        name for name, on in (
            ("sink_load_bearing", sink_load_bearing),
            ("audit", not _audit_ok),
            ("question_matched", not question_matched),
        ) if on
    ]
    for _label, _value in answer_gates._gate_log_lines(
        fired=_all_fired,
        hard=_hard_fired,
        finding_value=_gate_finding_value,
        question_matched=question_matched,
        conclusion_kind=answer_gates._expression_op_value(conclusion_expr),
        legacy=_legacy_flags,
    ):
        console.field(_label, _value)
    _gate_config_meta = answer_gates._gate_config_manifest(args)
    if _gate_config_meta:
        console.warn(
            "DIAGNOSTIC gate configuration in effect ("
            + json.dumps(_gate_config_meta, sort_keys=True)
            + "): this output is NOT an ordinary benchmark result."
        )

    if policy_materiality_preview is not None and consume_bundle is not None:
        preview_force_abstain, preview_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=finding_already_conclusive,
            formalization_uncertain=formalization_uncertain,
            scenario_unsupported=scenario_unsupported,
            question_unsupported=question_unsupported,
            sink_load_bearing=sink_load_bearing,
            audit_ok=_audit_ok,
            question_matched=question_matched,
            is_bool_true=is_bool_true,
            has_ambiguity=has_ambiguity,
            primary_polarity_abstain=primary_polarity_abstain,
            narrow_permission_abstain=narrow_permission_abstain,
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=bool(policy_materiality_preview["remaining_matches"]),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        preview_verdict, _preview_color, preview_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(result.finding),
            force_abstain=preview_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        console.field(
            "Policy materiality dry-run",
            f"ignored={len(policy_materiality_preview['ignored_unrelated'])}; "
            f"remaining={len(policy_materiality_preview['remaining_matches'])}; "
            f"missing_rule={len(policy_materiality_preview['representable_missing_rule'])}; "
            f"gate_released={str(policy_materiality_preview['gate_released']).lower()}; "
            f"preview_verdict={preview_word}",
        )
        materiality_preview_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "review_sha256": frontier_bundle._sha256_file(Path(consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"),
            "candidate_sha256": frontier_bundle._sha256_text(json.dumps(
                refine_apply._canonical_json_value(policy_materiality_candidates),
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            )),
            "candidates": policy_materiality_candidates,
            "validated_decisions": policy_materiality_decisions,
            "ignored_unrelated": policy_materiality_preview["ignored_unrelated"],
            "remaining_matches": policy_materiality_preview["remaining_matches"],
            "representable_missing_rule": policy_materiality_preview["representable_missing_rule"],
            "gate_released": bool(policy_materiality_preview["gate_released"]),
            "old_verdict": answer_gates._verdict_from_primary_finding(
                finding_value=answer_gates._finding_value(result.finding),
                force_abstain=force_abstain,
                sink_load_bearing=sink_load_bearing,
            )[2],
            "preview_verdict": preview_word,
            "preview_tier": preview_verdict,
            "remaining_gate_reasons": preview_reasons,
        }
        (Path(consume_bundle) / "policy_materiality_preview.json").write_text(
            json.dumps(materiality_preview_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            "  Policy-materiality result was dry-run only; live unsupported policy "
            "diagnostics and answer gate remain unchanged."
        )


    if (
        proof_trust_preview is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        release_allowed = bool(
            policy_materiality_preview.get("gate_released")
            and proof_trust_preview.get("trusted")
        )
        combined_force_abstain, combined_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=finding_already_conclusive,
            formalization_uncertain=formalization_uncertain,
            scenario_unsupported=scenario_unsupported,
            question_unsupported=question_unsupported,
            sink_load_bearing=sink_load_bearing,
            audit_ok=_audit_ok,
            question_matched=question_matched,
            is_bool_true=is_bool_true,
            has_ambiguity=has_ambiguity,
            primary_polarity_abstain=primary_polarity_abstain,
            narrow_permission_abstain=narrow_permission_abstain,
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if release_allowed else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        combined_tier, _combined_color, combined_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(result.finding),
            force_abstain=combined_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        console.field(
            "Materiality + proof-trust dry-run",
            f"trusted={str(bool(proof_trust_preview['trusted'])).lower()}; "
            f"release_allowed={str(release_allowed).lower()}; "
            f"preview_verdict={combined_word}",
        )
        proof_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": frontier_bundle._sha256_file(
                Path(consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
            ),
            "proof_trust_review_sha256": frontier_bundle._sha256_file(
                Path(consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
            ),
            "review_input": proof_trust_review_input,
            "validated_review": proof_trust_review,
            "trust_preview": proof_trust_preview,
            "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
            "release_allowed": release_allowed,
            "preview_verdict": combined_word,
            "preview_tier": combined_tier,
            "remaining_gate_reasons": combined_reasons,
        }
        (Path(consume_bundle) / "proof_trust_preview.json").write_text(
            json.dumps(proof_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-22 proof-trust result was dry-run only; live policy-overlap gate remains unchanged."
        )

    if (
        target_fidelity_review is not None
        and proof_provenance is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        step23_preview = trust_reviews.build_step23_release_preview(
            materiality_gate_released=bool(policy_materiality_preview.get("gate_released")),
            provenance=proof_provenance,
            target_review=target_fidelity_review,
        )
        step23_force_abstain, step23_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=finding_already_conclusive,
            formalization_uncertain=formalization_uncertain,
            scenario_unsupported=scenario_unsupported,
            question_unsupported=question_unsupported,
            sink_load_bearing=sink_load_bearing,
            audit_ok=_audit_ok,
            question_matched=question_matched,
            is_bool_true=is_bool_true,
            has_ambiguity=has_ambiguity,
            primary_polarity_abstain=primary_polarity_abstain,
            narrow_permission_abstain=narrow_permission_abstain,
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step23_preview["release_allowed"]
                else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        step23_tier, _step23_color, step23_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(result.finding),
            force_abstain=step23_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        console.field(
            "Materiality + Step-23 trust dry-run",
            f"provenance_trusted={str(step23_preview['provenance_trusted']).lower()}; "
            f"target={step23_preview['target_verdict']}; "
            f"release_allowed={str(step23_preview['release_allowed']).lower()}; "
            f"preview_verdict={step23_word}",
        )
        target_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": frontier_bundle._sha256_file(
                Path(consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
            ),
            "target_fidelity_review_sha256": frontier_bundle._sha256_file(
                Path(consume_bundle) / f"{core_check.TARGET_FIDELITY_PHASE}.json"
            ),
            "review_input": target_fidelity_review_input,
            "validated_review": target_fidelity_review,
            "proof_provenance": proof_provenance,
            "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
            "release_allowed": bool(step23_preview["release_allowed"]),
            "preview_verdict": step23_word,
            "preview_tier": step23_tier,
            "remaining_gate_reasons": step23_reasons,
        }
        (Path(consume_bundle) / "target_fidelity_preview.json").write_text(
            json.dumps(target_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-23 target-fidelity/provenance result was dry-run only; "
            "live policy-overlap gate remains unchanged."
        )

    if (
        proof_provenance is not None
        and target_structure is not None
        and core_semantic_status is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        step24_preview = trust_reviews.build_step23_release_preview(
            materiality_gate_released=bool(policy_materiality_preview.get("gate_released")),
            provenance=proof_provenance,
            target_structural_trusted=bool(target_structure.get("trusted")),
            core_semantic_trusted=bool(core_semantic_status.get("trusted")),
        )
        step24_force_abstain, step24_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=finding_already_conclusive,
            formalization_uncertain=formalization_uncertain,
            scenario_unsupported=scenario_unsupported,
            question_unsupported=question_unsupported,
            sink_load_bearing=sink_load_bearing,
            audit_ok=_audit_ok, question_matched=question_matched, is_bool_true=is_bool_true,
            has_ambiguity=has_ambiguity, primary_polarity_abstain=primary_polarity_abstain,
            narrow_permission_abstain=narrow_permission_abstain,
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step24_preview["release_allowed"] else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        step24_tier, _step24_color, step24_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(result.finding), force_abstain=step24_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        console.field(
            "Materiality + consolidated trust dry-run",
            f"lineage={str(step24_preview['provenance_trusted']).lower()}; "
            f"target_structure={str(step24_preview['target_structural_trusted']).lower()}; "
            f"core_semantic={str(step24_preview['core_semantic_trusted']).lower()}; "
            f"release_allowed={str(step24_preview['release_allowed']).lower()}; "
            f"preview_verdict={step24_word}",
        )
        (Path(consume_bundle) / "consolidated_trust_preview.json").write_text(
            json.dumps({
                "schema_version": "0.1",
                "proposal_id": proposal_id,
                "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
                "proof_provenance": proof_provenance,
                "target_structure": target_structure,
                "core_semantic": core_semantic_status,
                "release_allowed": bool(step24_preview["release_allowed"]),
                "preview_verdict": step24_word,
                "preview_tier": step24_tier,
                "remaining_gate_reasons": step24_reasons,
            }, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Consolidated trust result is dry-run only; no policy-overlap gate was changed."
        )

    phase2_refine_diagnostics = refine_bundle.collect_phase2_refinement_diagnostics(
        scenario_unsupported=scenario_unsupported,
        scenario_unsupported_relevant=bool(scenario_unsupported_relevant_matches),
        scenario_has_ambiguity=scenario_has_ambiguity,
        scenario_structural_reasons=scenario_structural_reasons,
        question_unsupported=question_unsupported,
        question_unsupported_relevant=bool(question_unsupported_relevant_matches),
        question_has_ambiguity=question_has_ambiguity,
        question_structural_reasons=question_structural_reasons,
        audit_ok=_audit_ok,
        audit_reason=_audit_reason,
        question_matched=question_matched,
        unmatched_question_actionable=bool(unmatched_question_candidate_ids),
        conclusion_is_false_placeholder=conclusion_is_false_placeholder,
    )
    # SAT-frontier scenario near-misses now have their own blocker-local review.
    # Keep the legacy generic refine_scenario fallback only if the richer review
    # could not construct a current candidate set.
    if sat_scenario_near_miss_diagnostics and not scenario_grounding_candidates:
        phase2_refine_diagnostics.setdefault("scenario", []).extend(
            sat_scenario_near_miss_diagnostics
        )
    with bootstrap.RefinementRuntime.emission_guard():
        if state._REFINE_BUNDLE_MODE and consume_bundle is not None:
            refine_bundle._store_pending_phase2_refinement(Path(consume_bundle), phase2_refine_diagnostics)
            scenario_grounding_pack: dict[str, Any] | None = None
            if scenario_grounding_candidates:
                try:
                    grounding_path = Path(consume_bundle) / f"{core_check.SCENARIO_GROUNDING_PHASE}.json"
                    if frontier_bundle._phase_filled(grounding_path):
                        console.field(
                            "Scenario grounding refine pack",
                            f"filled review retained; {len(scenario_grounding_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_scenario_grounding.json was retained after dry-run.")
                    else:
                        scenario_grounding_pack = frontier_diagnostics.write_refine_scenario_grounding_bundle(
                            Path(consume_bundle),
                            scenario_text=scenario_text,
                            candidates=scenario_grounding_candidates,
                            proposal_id=proposal_id,
                        )
                        console.field(
                            "Scenario grounding refine pack",
                            f"{len(scenario_grounding_candidates)} candidate(s)",
                        )
                        print(f"  Refine-scenario-grounding zip: {scenario_grounding_pack['zip']}")
                        print(
                            "  Fill this explicit-fact review, then rerun --refine-bundle for "
                            "an in-memory premise dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as grounding_exc:  # noqa: BLE001
                    console.warn(
                        "Scenario-grounding refinement pack skipped "
                        f"({type(grounding_exc).__name__}: {grounding_exc})"
                    )
                    scenario_grounding_pack = None

            policy_materiality_pack: dict[str, Any] | None = None
            if policy_materiality_candidates:
                try:
                    materiality_path = Path(consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
                    if frontier_bundle._phase_filled(materiality_path):
                        console.field(
                            "Policy materiality refine pack",
                            f"filled review retained; {len(policy_materiality_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_policy_materiality.json was retained after dry-run.")
                    else:
                        policy_materiality_pack = trust_reviews.write_refine_policy_materiality_bundle(
                            Path(consume_bundle),
                            candidates=policy_materiality_candidates,
                            proposal_id=proposal_id,
                        )
                        console.field(
                            "Policy materiality refine pack",
                            f"{len(policy_materiality_candidates)} candidate(s)",
                        )
                        print(f"  Refine-policy-materiality zip: {policy_materiality_pack['zip']}")
                        print(
                            "  Fill this query-local source materiality review, then rerun "
                            "--refine-bundle for a gate-only dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as materiality_exc:  # noqa: BLE001
                    console.warn(
                        "Policy-materiality refinement pack skipped "
                        f"({type(materiality_exc).__name__}: {materiality_exc})"
                    )
                    policy_materiality_pack = None


            proof_trust_pack: dict[str, Any] | None = None
            if (
                target_fidelity_review_input is None
                and
                proof_trust_review_input is not None
                and policy_materiality_preview is not None
                and policy_materiality_preview.get("gate_released")
                and proof_trust_review_input.get("core_rules")
            ):
                try:
                    trust_path = Path(consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
                    if frontier_bundle._phase_filled(trust_path):
                        console.field(
                            "Proof trust refine pack",
                            f"filled review retained; {len(proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print("  Filled refine_proof_trust.json was retained after dry-run.")
                    else:
                        proof_trust_pack = trust_reviews.write_refine_proof_trust_bundle(
                            Path(consume_bundle),
                            review_input=proof_trust_review_input,
                            proposal_id=proposal_id,
                        )
                        console.field(
                            "Proof trust refine pack",
                            f"1 target + {len(proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print(f"  Refine-proof-trust zip: {proof_trust_pack['zip']}")
                        print(
                            "  Fill this target/core source-faithfulness review, then rerun "
                            "--refine-bundle for the combined materiality + trust dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as trust_exc:  # noqa: BLE001
                    console.warn(
                        "Proof-trust refinement pack skipped "
                        f"({type(trust_exc).__name__}: {trust_exc})"
                    )
                    proof_trust_pack = None

            target_fidelity_pack: dict[str, Any] | None = None
            # Step 24 retires the separate target-fidelity prompt. Target structural
            # cleanliness is checked deterministically upstream; stale Step-23 fills
            # are retired by the normal lifecycle below.
            if (
                core_check._LEGACY_STEP23_TARGET_FIDELITY_RUNTIME
                and target_fidelity_review_input is not None
                and policy_materiality_preview is not None
                and policy_materiality_preview.get("gate_released")
            ):
                try:
                    target_path = Path(consume_bundle) / f"{core_check.TARGET_FIDELITY_PHASE}.json"
                    if frontier_bundle._phase_filled(target_path):
                        console.field(
                            "Target fidelity refine pack",
                            "filled review retained; Step-23 target-only review is current",
                        )
                        print("  Filled refine_target_fidelity.json was retained after dry-run.")
                    else:
                        target_fidelity_pack = trust_reviews.write_refine_target_fidelity_bundle(
                            Path(consume_bundle),
                            review_input=target_fidelity_review_input,
                            proposal_id=proposal_id,
                        )
                        console.field("Target fidelity refine pack", "1 target")
                        print(f"  Refine-target-fidelity zip: {target_fidelity_pack['zip']}")
                        print(
                            "  Fill this question-to-target source-fidelity review, then rerun "
                            "--refine-bundle for the Step-23 materiality + provenance + target dry-run. "
                            "Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as target_exc:  # noqa: BLE001
                    console.warn(
                        "Target-fidelity refinement pack skipped "
                        f"({type(target_exc).__name__}: {target_exc})"
                    )
                    target_fidelity_pack = None

            action_identity_pack: dict[str, Any] | None = None
            if core_check._LEGACY_ACTION_IDENTITY_RUNTIME and identity_review_candidates:
                try:
                    identity_path = Path(consume_bundle) / f"{core_check.ACTION_IDENTITY_PHASE}.json"
                    trigger_counts = Counter(row["trigger"] for row in identity_review_candidates)
                    if frontier_bundle._phase_filled(identity_path):
                        console.field(
                            "Action identity refine pack",
                            f"filled review retained; {len(identity_review_candidates)} current candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print("  Filled refine_action_identity.json was retained after dry-run.")
                    else:
                        action_identity_pack = action_identity_review.write_refine_action_identity_bundle(
                            Path(consume_bundle),
                            candidates=identity_review_candidates,
                            proposal_id=proposal_id,
                        )
                        console.field(
                            "Action identity refine pack",
                            f"{len(identity_review_candidates)} candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print(f"  Refine-action-identity zip: {action_identity_pack['zip']}")
                        print(
                            "  Fill this semantic review, then rerun --refine-bundle for an "
                            "in-memory dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as identity_exc:  # noqa: BLE001
                    console.warn(
                        "Action-identity refinement pack skipped "
                        f"({type(identity_exc).__name__}: {identity_exc})"
                    )
                    action_identity_pack = None
            # Compute the policy-only fallback up front. It is lower priority than
            # solver-localized supported rules, but if a higher-priority stage keeps
            # the atoms unchanged we persist these source units as the next stage.
            unsupported_policy_refine_matches: list[str] = []
            if policy_materiality_candidates:
                # Step 21 owns conclusive query-overlap cases first. Do not also send
                # the same source fragment through generic CAR repair before the
                # materiality review distinguishes unrelated text from a real missing rule.
                unsupported_policy_refine_matches = []
            elif policy_overlap_unresolved_matches:
                unsupported_policy_refine_matches = list(policy_overlap_unresolved_matches)
            elif not question_matched:
                unsupported_policy_refine_matches = unmatched_question.unsupported_fragments_relevant_to_unmatched_question(
                    policy_unsupported_fragments, question_text
                )

            # A constrained same-action classification is not safe to canonicalize
            # mechanically: one proposition carries a qualifier/subtype/temporal or
            # other scope restriction. Route it to a policy-local CAR repair before
            # generic SAT/unsupported-policy refinement so the qualifier can be made
            # explicit without broadening the action.
            identity_constraint_targets = refine_bundle.identify_action_identity_constraint_refine_targets(
                identity_review_decisions, identity_review_candidates
            )

            # A malformed multi-sink question is a question-local problem.  Do not
            # let the solver result from that weaker/stronger formula spuriously
            # blame CAR; preserve the existing initial JSONs and refine question only.
            from app.refinement.planner import (
                EmissionState, Fallback, Owner, PolicyRoute, RoutingEvidence,
                StopReason, plan_refinement,
            )
            skip_policy_refinement_for_question_shape = multi_sink_question_issue is not None
            terminal = StopReason.UNKNOWN_INFORMATION
            if not question_matched:
                terminal = StopReason.NO_TARGET
            elif answer_gates._finding_value(result.finding) == "IMPOSSIBLE_PREMISES":
                terminal = StopReason.INCONSISTENT
            elif answer_gates._finding_value(result.finding) in {"VALID", "INVALID"}:
                primary_verdict, _, _ = answer_gates._verdict_from_primary_finding(
                    finding_value=answer_gates._finding_value(result.finding), force_abstain=force_abstain,
                    sink_load_bearing=sink_load_bearing)
                terminal = StopReason.VERIFIED if primary_verdict in {"PASS", "FAIL"} else StopReason.SOURCE_REVIEW
            routing_evidence = RoutingEvidence(
                question_shape_invalid=skip_policy_refinement_for_question_shape,
                identity_targets=bool(identity_constraint_targets),
                fragmentation_targets=bool(fragmentation_abstain and fragment_rule_ids),
                sat_policy_targets=bool(actionable_sat_suspect_ids),
                core_check_enabled=not getattr(args, "no_core_check", False),
                unsupported_policy_targets=bool(unsupported_policy_refine_matches),
                phase2_owners=tuple(Owner(p) for p, ds in phase2_refine_diagnostics.items() if ds),
                terminal_reason=terminal,
            )
            routing_plan = plan_refinement(routing_evidence)
            if routing_plan.primary_policy == PolicyRoute.NONE:
                refine_car_pack = None
            elif routing_plan.primary_policy == PolicyRoute.IDENTITY:
                fc_payload = workfiles._read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                refine_car_pack = refine_bundle.write_refine_bundle(
                    Path(consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=identity_constraint_targets,
                    proposal_id=proposal_id,
                    policy_text=evidence_text,
                )
                print(
                    f"  Refine bundle: {len(identity_constraint_targets)} constrained "
                    "same-action target(s) require qualifier-preserving CAR repair"
                )
                for target in identity_constraint_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            elif routing_plan.primary_policy == PolicyRoute.FRAGMENTATION:
                frag_targets = refine_bundle.identify_fragmentation_refine_targets(
                    fragment_rule_ids, fragmentation_reasons
                )
                fc_payload = workfiles._read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                refine_car_pack = refine_bundle.write_refine_bundle(
                    Path(consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=frag_targets,
                    proposal_id=proposal_id,
                    policy_text=evidence_text,
                )
                print(
                    f"  Refine bundle: {len(frag_targets)} load-bearing fragmentation "
                    "target(s) flagged"
                )
                for target in frag_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            else:
                refine_car_pack = refine_bundle.maybe_write_refine_bundle(
                    consume_bundle,
                    proposal_id=proposal_id,
                    suspect_rule_ids=actionable_sat_suspect_ids,
                    suspect_rule_reasons=actionable_sat_suspect_reasons,
                    policy_text=evidence_text,
                )
            solver_refine_car_pack = refine_car_pack
            core_check_pack: dict[str, Any] | None = None
            if routing_plan.allow_core_check:
                # Never let the audit take the verdict down with it (e.g. a leak
                # check or IO failure): warn and carry on.
                try:
                    core_check_pack = core_check.maybe_write_core_check_bundle(
                        consume_bundle,
                        module=module,
                        verify_module=verify_module,
                        conclusion_expr=conclusion_expr,
                        name_map=name_map,
                        evidence_text=evidence_text,
                        proposal_id=proposal_id,
                        finding_value=answer_gates._finding_value(result.finding),
                        core_rule_ids=tuple(result.evidence.sufficient_rule_ids),
                        refine_car_written=refine_car_pack is not None,
                        source_candidates=outcome_candidates,
                        audit_all=bool(
                            getattr(args, "core_check_all", False)
                            or (policy_materiality_preview is not None
                                and policy_materiality_preview.get("gate_released"))
                        ),
                    )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as core_exc:  # noqa: BLE001
                    console.warn(f"Core check skipped ({type(core_exc).__name__}: {core_exc})")

            # Third policy-local stage: retained unsupported source that is strongly
            # relevant to the unresolved query. A SAT-suspect refine_car or UNSAT
            # core audit gets first look; when one exists, preserve this target in
            # the manifest so a later refinement round can advance here if that higher-priority
            # review keeps the atoms unchanged. Otherwise emit it immediately.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=solver_refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            if routing_plan.policy_fallback != Fallback.NONE:
                if routing_plan.policy_fallback == Fallback.DEFER:
                    refine_bundle._store_pending_policy_refinement(
                        Path(consume_bundle), unsupported_policy_refine_matches
                    )
                    print(
                        "  Pending policy fallback: query-relevant unsupported source "
                        "is queued behind the solver-localized policy stage."
                    )
                else:
                    refine_car_pack = refine_bundle.maybe_write_refine_bundle(
                        consume_bundle,
                        proposal_id=proposal_id,
                        unsupported_fragment_texts=unsupported_policy_refine_matches,
                        policy_text=evidence_text,
                    )
                    refine_bundle._clear_pending_policy_refinement(Path(consume_bundle))
                    if refine_car_pack is not None:
                        print(
                            "  Refine policy fallback: retained unsupported policy text "
                            "was selected before any phase-local translator refinement."
                        )
            else:
                refine_bundle._clear_pending_policy_refinement(Path(consume_bundle))

            phase2_packs: dict[str, dict[str, Any]] = {}
            # Policy evidence has priority. Only when the verifier cannot localize
            # any policy rule do we directly revisit the translation phase(s) that
            # already reported a concrete problem. A known multi-sink question-shape
            # error is different: its solver formula is itself untrustworthy, so only
            # refine_question is actionable even if the scenario has other diagnostics.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            phase2_diagnostics_to_emit = {
                owner.value: phase2_refine_diagnostics[owner.value]
                for owner in routing_plan.phase2_owners
            }
            if phase2_diagnostics_to_emit:
                for phase, diagnostics in phase2_diagnostics_to_emit.items():
                    try:
                        pack = refine_bundle.write_direct_phase2_refine_bundle(
                            Path(consume_bundle), phase=phase, diagnostics=diagnostics,
                            proposal_id=proposal_id,
                        )
                    except bootstrap.RefinementStopped:
                        raise
                    except Exception as phase_exc:  # noqa: BLE001
                        console.warn(
                            f"Direct refine_{phase} pack skipped "
                            f"({type(phase_exc).__name__}: {phase_exc})"
                        )
                        continue
                    phase2_packs[phase] = pack
                    print(
                        f"  Refine-{phase}: no policy rule target from Phase 3; "
                        f"writing a phase-local refinement pack ({len(diagnostics)} diagnostic(s))"
                    )
                    print(f"  Refine-{phase} zip:  {pack['zip']}")
                    print(f"  Fill:               refine_{phase}.json (then --apply-refine-all)")
                if phase2_packs:
                    refine_bundle._clear_pending_phase2_refinement(Path(consume_bundle))

            written = {
                phase
                for phase, pack in (
                    ("refine_car", refine_car_pack),
                    (core_check.CORE_CHECK_PHASE, core_check_pack),
                    (core_check.ACTION_IDENTITY_PHASE, action_identity_pack),
                    (core_check.SCENARIO_GROUNDING_PHASE, scenario_grounding_pack),
                    (core_check.POLICY_MATERIALITY_PHASE, policy_materiality_pack),
                    (core_check.PROOF_TRUST_PHASE, proof_trust_pack),
                    (core_check.TARGET_FIDELITY_PHASE, target_fidelity_pack),
                    ("refine_scenario", phase2_packs.get("scenario")),
                    ("refine_question", phase2_packs.get("question")),
                )
                if pack is not None
            }
            if identity_review_current:
                # A successfully validated dry-run review is still the current
                # generation. Keep it available for repeat diagnostics / later
                # application instead of retiring it as an unwritten stale fill.
                written.add(core_check.ACTION_IDENTITY_PHASE)
            if scenario_grounding_review_current:
                written.add(core_check.SCENARIO_GROUNDING_PHASE)
            if policy_materiality_review_current:
                written.add(core_check.POLICY_MATERIALITY_PHASE)
            if proof_trust_review_current:
                written.add(core_check.PROOF_TRUST_PHASE)
            if target_fidelity_review_current:
                written.add(core_check.TARGET_FIDELITY_PHASE)
            if not written:
                print(
                    "  Refinement routing: no actionable policy/materiality/proof-trust/action-identity/scenario-grounding/scenario/question evidence; "
                    "emitting no refinement pack."
                )
            core_check._retire_unwritten_refine_fills(Path(consume_bundle), written)
    if state._ACTIVE_REFINEMENT_RUNTIME is not None and state._REFINE_BUNDLE_MODE:
        if "routing_plan" in locals() and routing_plan.terminal_reason is not None:
            state._ACTIVE_REFINEMENT_RUNTIME.terminal(routing_plan.terminal_reason.value)
    if strict_translation_reasons:
        console.warn(
            "Strict benchmark gate: " + ", ".join(strict_translation_reasons) +
            "; abstaining rather than treating an incomplete translation as proof."
        )

    verdict_str, verdict_color, verdict_word = answer_gates._verdict_from_primary_finding(
        finding_value=answer_gates._finding_value(result.finding),
        force_abstain=force_abstain,
        sink_load_bearing=sink_load_bearing,
    )

    print(console._c(f"  {verdict_str}  verdict: {verdict_word}  —  item {args.item}", verdict_color))
    if verdict_str in ("PASS", "FAIL"):
        print(f"  Assumptions: {assumption_line}")

    if ground_truth:
        scored = scoring._score_against_ground_truth(verdict_str, ground_truth)
        print(f"  Ground truth: {ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(console._c(label, color))
        else:
            prediction = {"PASS": "yes", "FAIL": "no", "DEFERRED": "abstain"}.get(
                verdict_str, verdict_str.lower()
            )
            print(
                f"non-binary gold; prediction={prediction!r} is compared as "
                f"{scoring._evaluation_code(verdict_str, ground_truth)}"
            )
            if verdict_str in ("PASS", "FAIL"):
                try:
                    hint = scoring._wh_value_plausibility_hint(ground_truth, outcome_candidates)
                except Exception:  # pragma: no cover - triage hint, not load-bearing
                    hint = None
                if hint:
                    print(console._c(f"  ⚠ committed boolean answer on value question — {hint}", "33"))
        console.field("Score", scoring._evaluation_code(verdict_str, ground_truth))

    if state._LLM_CALL_TIMINGS:
        total_llm_s = sum(state._LLM_CALL_TIMINGS)
        slowest_s = max(state._LLM_CALL_TIMINGS)
        llm_time_str = (
            f"{total_llm_s:.1f}s total across {len(state._LLM_CALL_TIMINGS)} call(s), "
            f"slowest {slowest_s:.1f}s"
        )
        if slowest_s > llm_calls._SLOW_CALL_WARN_SECONDS:
            llm_time_str += "  ⚠ see the slow-call marker(s) above"
        console.field("LLM time", llm_time_str)
    if state._LLM_TOKEN_STATS:
        sum_prompt = sum(int(s["prompt_tokens"]) for s in state._LLM_TOKEN_STATS)
        sum_comp = sum(int(s["completion_tokens"]) for s in state._LLM_TOKEN_STATS)
        sum_total = sum(int(s["total_tokens"]) for s in state._LLM_TOKEN_STATS)
        n_est = sum(1 for s in state._LLM_TOKEN_STATS if s.get("estimated"))
        tok_str = (
            f"prompt={sum_prompt}  completion={sum_comp}  total={sum_total}  "
            f"across {len(state._LLM_TOKEN_STATS)} call(s)"
        )
        if n_est:
            tok_str += f"  ({n_est} estimated)"
        console.field("LLM tokens", tok_str)

    print(console._c(constants.SEPARATOR, "90"))


    # ── Offline artifacts (HTML report + content-addressed policy + run log) ──
    try:
        from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
        from report import generate_html_report  # type: ignore  # noqa: PLC0415
        from experiment_store import LocalExperimentStore  # type: ignore  # noqa: PLC0415
    except ImportError:
        import sys as _sys
        _bench_dir = bootstrap._BENCH_DIR
        if str(_bench_dir) not in _sys.path:
            _sys.path.insert(0, str(_bench_dir))
        from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
        from report import generate_html_report  # noqa: PLC0415
        from experiment_store import LocalExperimentStore  # noqa: PLC0415

    try:
        policy_hash = module_semantic_hash(module)
        store = LocalExperimentStore(bootstrap._REPO_ROOT / "experiments")
        store.save_policy(module, semantic_hash=policy_hash)
        artifact_dir = run_dir if run_dir is not None else (bootstrap._REPO_ROOT / "bench" / "traces" / f"local_{args.item}")
        artifact_dir = Path(artifact_dir)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        report_path = generate_html_report(
            run_id=artifact_dir.name,
            item_id=args.item,
            source_evidence=evidence_text,
            policy_module=module,
            scenario_text=scenario_text,
            premise_expr=premise_expr,
            conclusion_expr=conclusion_expr,
            finding=result.finding,
            gold_answer=ground_truth,
            verdict_str=verdict_str,
            trace_dir=artifact_dir,
            extra={
                "formalize_mode": args.formalize_mode,
                "model": model_label,
                "score_code": scoring._evaluation_code(verdict_str, ground_truth),
                "confusion_matrix": scoring._confusion_matrix_code(verdict_str, ground_truth),
                **frontier_bundle._car_contract_metadata(),
                "policy_semantic_hash": policy_hash,
                "llm_call_count": len(state._LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(state._LLM_CALL_TIMINGS), 3),
                **state._CAR_EXTRACTION_STATS,
                "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
                **state._RUN_LEAK_META,
                **({"gate_config": _gate_config_meta} if _gate_config_meta else {}),
            },
        )
        store.log_run(
            {
                "item_id": args.item,
                "run_id": artifact_dir.name,
                "policy_semantic_hash": policy_hash,
                "finding": result.finding.value,
                "logical_finding": result.finding.value,
                "target_status": target_resolution.status.value,
            "robustness_diagnostics": robustness_diagnostics,
                "translation_status": "incomplete" if force_abstain else "accepted",
                "verdict": verdict_str,
                "gold": ground_truth,
                "score_code": scoring._evaluation_code(verdict_str, ground_truth),
                "confusion_matrix": scoring._confusion_matrix_code(verdict_str, ground_truth),
                "formalize_mode": args.formalize_mode,
                "model": model_label,
                **frontier_bundle._car_contract_metadata(),
                "report_path": str(report_path),
                "trace_dir": str(artifact_dir),
                "llm_call_count": len(state._LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(state._LLM_CALL_TIMINGS), 3),
                "llm_slowest_call_seconds": round(max(state._LLM_CALL_TIMINGS), 3) if state._LLM_CALL_TIMINGS else 0.0,
                "llm_prompt_tokens": sum(int(s["prompt_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
                "llm_completion_tokens": sum(int(s["completion_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
                "llm_total_tokens": sum(int(s["total_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
                "llm_token_stats_estimated": any(s.get("estimated") for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else False,
                **state._CAR_EXTRACTION_STATS,
                "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
                **state._RUN_LEAK_META,
                **({"gate_config": _gate_config_meta} if _gate_config_meta else {}),
            }
        )
        console.field("Report", str(report_path))
        console.field("Policy hash", policy_hash)
        console.field("Experiment log", str(store.runs_path))
    except Exception as artifact_exc:  # pragma: no cover - best-effort artifacts
        console.warn(f"Failed to write offline artifacts: {artifact_exc}")
