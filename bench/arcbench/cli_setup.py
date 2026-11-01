"""CLI configuration, item loading, and provider setup."""

from __future__ import annotations

import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import (
    bench_errors,
    bootstrap,
    cli_args,
    cli_context,
    console,
    dataset,
    frontier_bundle,
    leakguard,
    llm_config,
    scoring,
    state,
)


def configure_run(ctx: cli_context.RunContext) -> None:
    """Parse options, select offline modes, and load runtime dependencies."""
    # Run-state (_WORK_DIR, _LLM_PROVIDER_NAME, ...) lives in state.py and is
    # assigned as ``state.NAME = ...`` (see state.py for why).
    state._ACTIVE_REFINEMENT_RUNTIME = None

    llm_config._load_env_file(bootstrap._REPO_ROOT / ".env")

    parser = cli_args.build_parser()
    ctx.args = parser.parse_args()
    for limit in (ctx.args.refinement_max_attempts, ctx.args.refinement_max_per_owner):
        if limit is not None and not 0 <= limit <= 10000:
            parser.error("refinement limits must be between 0 and 10000")

    llm_config.apply_cli_overrides(ctx.args)
    vocab_block = leakguard.vocab_learn_block_reason(
        vocab_learn=bool(ctx.args.vocab_learn),
        split=ctx.args.split,
        allow_eval_vocab_learn=bool(ctx.args.allow_eval_vocab_learn),
    )
    if vocab_block:
        sys.exit(f"ERROR: {vocab_block}")
    if ctx.args.allow_heuristic:
        console.warn(
            "--allow-heuristic has no effect: the heuristic sufficiency second "
            "pass is permanently disabled (build_heuristic_sufficiency_rules "
            "always returns []). Continuing without it."
        )
    if ctx.args.validate_composition and ctx.args.formalize_mode != "preprocess":
        console.warn(
            "--validate-composition only applies to --formalize-mode preprocess "
            "(nothing to bottom-up-validate against in monolithic/car_monolithic, "
            "which never build a discourse tree) — ignoring it for this run."
        )
    ctx.work_dir: Path | None = Path(ctx.args.work_dir) if getattr(ctx.args, "work_dir", None) else None
    ctx.replay_dir: Path | None = Path(ctx.args.replay_dir) if ctx.args.replay_dir else None
    try:
        bundle_action, bundle_dir = frontier_bundle._resolve_frontier_bundle_args(ctx.args)
    except bench_errors.BenchConfigError as exc:
        sys.exit(str(exc) if str(exc).startswith("ERROR:") else f"ERROR: {exc}")
    ctx.emit_bundle = bundle_dir if bundle_action == "emit" else None
    ctx.advance_bundle = bundle_dir if bundle_action == "advance" else None
    ctx.consume_bundle = bundle_dir if bundle_action == "consume" else None
    ctx.apply_refine_car_arg = bundle_dir if bundle_action == "apply_refine_car" else None
    ctx.apply_refine_all_arg = bundle_dir if bundle_action == "apply_refine_all" else None
    ctx.apply_scenario_grounding_arg = (
        bundle_dir if bundle_action == "apply_scenario_grounding" else None
    )
    state._REFINE_BUNDLE_MODE = bool(getattr(ctx.args, "refine_bundle", None))
    frontier_bundle._note_query_guided_refinement(
        refine_bundle=getattr(ctx.args, "refine_bundle", None),
        apply_refine_car=ctx.apply_refine_car_arg,
        apply_refine_all=ctx.apply_refine_all_arg,
        apply_scenario_grounding=ctx.apply_scenario_grounding_arg,
    )
    if ctx.work_dir is not None and ctx.replay_dir is not None:
        sys.exit("ERROR: use either --work-dir (staged emit/fill) or --replay-dir, not both")
    if ctx.work_dir is not None and bundle_action is not None:
        sys.exit(
            "ERROR: --work-dir is sequential staged mode; "
            "do not mix it with --emit-bundle / --advance-bundle / --consume-bundle"
        )
    if ctx.work_dir is not None:
        ctx.work_dir.mkdir(parents=True, exist_ok=True)
        state._WORK_DIR = ctx.work_dir
        # Offline staged mode — no provider credentials required.
        # Do NOT set replay_dir=work_dir: empty placeholders must go through
        # emit path, not strict replay.
    elif bundle_action is not None:
        # Offline pack modes — no provider credentials required.
        pass
    elif ctx.replay_dir is None:
        scoring._check_env()
    elif not ctx.replay_dir.is_dir():
        sys.exit(f"ERROR: --replay-dir {ctx.replay_dir} is not a directory")

    # ── lazy imports ───────────────────────────────────────────────────────────
    try:
        from app.documents.normalization import normalize_document
        ctx.normalize_document = normalize_document
        from app.dsl.ast import (
            Claim,
            EnumDecl,
            Expr,
            GroupDecl,
            GroupInstantiation,
            Rule,
            SymbolDecl,
        )
        ctx.Claim = Claim
        ctx.EnumDecl = EnumDecl
        ctx.Expr = Expr
        ctx.GroupDecl = GroupDecl
        ctx.GroupInstantiation = GroupInstantiation
        ctx.Rule = Rule
        ctx.SymbolDecl = SymbolDecl
        from app.dsl.renderer import render_expr, render_rule
        ctx.render_expr = render_expr
        ctx.render_rule = render_rule
        from app.llm.config import LLMConfigurationError, LLMSettings
        ctx.LLMConfigurationError = LLMConfigurationError
        ctx.LLMSettings = LLMSettings
        from app.llm.gemini_provider import create_gemini_raw_client
        ctx.create_gemini_raw_client = create_gemini_raw_client
        from app.llm.ollama_provider import create_ollama_provider
        ctx.create_ollama_provider = create_ollama_provider
        from app.llm.openai_provider import create_openai_provider
        ctx.create_openai_provider = create_openai_provider
        from app.policy_builder.intake import DiagnosticSeverity, diagnose_policy_unit
        ctx.DiagnosticSeverity = DiagnosticSeverity
        ctx.diagnose_policy_unit = diagnose_policy_unit
        from app.verifier.models import Finding
        ctx.Finding = Finding
        from app.verifier.verification import SmtDumpSession, verify_claim
        ctx.SmtDumpSession = SmtDumpSession
        ctx.verify_claim = verify_claim
    except ImportError as exc:
        sys.exit(
            f"ERROR: cannot import app modules: {exc}\n"
            "Install extras from the repo root: pip install -e '.[gemini]' "
            "(Gemini) or pip install -e '.[llm]' (OpenAI / Ollama)."
        )


def load_item(ctx: cli_context.RunContext) -> None:
    """Load and display the selected item without exposing gold to models."""
    # ── load dataset ───────────────────────────────────────────────────────────
    items = dataset.load_split(ctx.args.base, ctx.args.split)
    docs  = dataset.load_docs(ctx.args.base)
    ctx.item  = dataset.find_item(items, ctx.args.item)
    ctx.doc_meta = docs.get(ctx.item["url"], {})

    # ── PHASE 0 ───────────────────────────────────────────────────────────────
    console.header("PHASE 0 — ConditionalQA item")
    print()
    console.field("ID",       ctx.item["id"])
    console.field("Document", ctx.doc_meta.get("title", "(unknown)"))
    console.field("URL",      ctx.item["url"])

    print()
    print("  SCENARIO")
    console.wrap_print(ctx.item["scenario"])
    print()
    print("  QUESTION")
    console.wrap_print(ctx.item["question"])

    ctx.answers   = ctx.item.get("answers", [])
    ctx.evidences = ctx.item.get("evidences", [])

    print()
    print("  GOLD       : held out until scoring (never sent to the LLM)")
    if ctx.item.get("not_answerable"):
        print("  ANSWERABLE : no (flag held out of the pipeline)")


def configure_provider(ctx: cli_context.RunContext) -> None:
    """Select the provider, open tracing, and reset per-item accounting."""
    # ── build provider ─────────────────────────────────────────────────────────
    ctx.raw_client: Any = None
    ctx.model_label: str  # noqa: B032 (original unbound declaration retained)
    ctx.timeout_value: float  # noqa: B032 (original unbound declaration retained)
    if (
        ctx.work_dir is not None or ctx.emit_bundle or ctx.advance_bundle or ctx.consume_bundle
        or ctx.apply_refine_car_arg or ctx.apply_refine_all_arg or ctx.apply_scenario_grounding_arg
    ):
        if ctx.emit_bundle:
            console.header("EMIT BUNDLE — wave 1: formalize_car only (no LLM call)")
            console.field("Emit dir", str(ctx.emit_bundle))
        elif ctx.advance_bundle:
            console.header("ADVANCE BUNDLE — compose + isolated scenario/question packs")
            console.field("Bundle dir", str(ctx.advance_bundle))
        elif ctx.consume_bundle:
            console.header("CONSUME BUNDLE — offline verify from isolated phase JSON")
            console.field("Bundle dir", str(ctx.consume_bundle))
        elif ctx.apply_refine_car_arg:
            console.header("APPLY REFINE CAR — preview refined CAR and rebuild Phase-2 packs")
            console.field("Bundle dir", str(ctx.apply_refine_car_arg))
        elif ctx.apply_refine_all_arg:
            console.header("APPLY REFINE ALL — commit refinement batch + fresh refine round")
            console.field("Bundle dir", str(ctx.apply_refine_all_arg))
        elif ctx.apply_scenario_grounding_arg:
            console.header("APPLY SCENARIO GROUNDING — commit reviewed explicit facts + verify")
            console.field("Bundle dir", str(ctx.apply_scenario_grounding_arg))
        else:
            console.header("STAGED WORK-DIR — no live LLM; emit prompts / load filled responses")
            console.field("Work dir", str(ctx.work_dir))
        print()
        ctx.model_label = ctx.args.model or "(frontier offline)"
        ctx.timeout_value = 0.0
    elif ctx.replay_dir is not None:
        console.header("REPLAY MODE — no LLM provider, reading prerecorded responses")
        console.field("Replay dir", str(ctx.replay_dir))
        print()
        ctx.model_label = "(replayed)"
        ctx.timeout_value = 0.0  # unused — _raw_call never reaches the network branch
    else:
        try:
            settings = ctx.LLMSettings.from_env()
            state._LLM_PROVIDER_NAME = settings.provider
            if settings.provider == "gemini":
                ctx.raw_client = ctx.create_gemini_raw_client(settings)
            elif settings.provider == "openai":
                provider = ctx.create_openai_provider(settings)
                ctx.raw_client = llm_config._extract_raw_client(provider)
            else:
                provider = ctx.create_ollama_provider(settings)
                ctx.raw_client = llm_config._extract_raw_client(provider)
        except (ctx.LLMConfigurationError, ValueError) as exc:
            print()
            console.err(f"LLM configuration error: {exc}")
            sys.exit(1)

        llm_config.print_config(settings)
        llm_config._warn_if_weak_model(settings.model)
        ctx.model_label = settings.model
        ctx.timeout_value = settings.timeout_seconds

    ctx.run_dir: Path | None = None
    if not ctx.args.no_trace:
        # Reject path traversal outright rather than silently sanitizing it
        # away -- an --item containing '/', '\\', or '..' is far more likely
        # to be a mistake (or worth surfacing) than something to paper over.
        if "/" in ctx.args.item or "\\" in ctx.args.item or ".." in ctx.args.item:
            raise bench_errors.BenchConfigError(f"Invalid --item {ctx.args.item!r}: path traversal not allowed")
        safe_item = re.sub(r"[^A-Za-z0-9._-]+", "_", ctx.args.item)[:100]
        stamp   = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        ctx.run_dir = Path(ctx.args.trace_dir) / f"{stamp}_{safe_item}"
        ctx.run_dir.mkdir(parents=True, exist_ok=True)
        console.field("Trace dir", str(ctx.run_dir))

    # Shared state for call numbering across phases
    ctx.call_counter: list[int] = [0]
    # Fresh per-item run; batch_run.py gives each item its own subprocess so
    # this is never contaminated across items, but clear explicitly anyway
    # since arc_bench.py's own module state would otherwise persist across a
    # hypothetical multi-item in-process call.
    state._LLM_CALL_TIMINGS.clear()
    state._LLM_TOKEN_STATS.clear()
    state._CAR_EXTRACTION_STATS.clear()
    state._HELD_OUT_LEAK_STRINGS.clear()
    state._HELD_OUT_LEAK_STRINGS.extend(
        leakguard.collect_held_out_leak_strings(ctx.item, ctx.args.answer_index)
    )
