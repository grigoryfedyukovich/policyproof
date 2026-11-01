"""Final verdict, scoring, token accounting, and experiment reporting."""

from __future__ import annotations

from pathlib import Path

from . import (
    answer_gates,
    bootstrap,
    cli_context,
    console,
    constants,
    frontier_bundle,
    llm_calls,
    scoring,
    state,
)


def report_result(ctx: cli_context.RunContext) -> None:
    """Print the verdict and scoring, then write the existing run reports."""
    if ctx.strict_translation_reasons:
        console.warn(
            "Strict benchmark gate: " + ", ".join(ctx.strict_translation_reasons) +
            "; abstaining rather than treating an incomplete translation as proof."
        )

    verdict_str, verdict_color, verdict_word = answer_gates._verdict_from_primary_finding(
        finding_value=answer_gates._finding_value(ctx.result.finding),
        force_abstain=ctx.force_abstain,
        sink_load_bearing=ctx.sink_load_bearing,
    )

    print(console._c(f"  {verdict_str}  verdict: {verdict_word}  —  item {ctx.args.item}", verdict_color))
    if verdict_str in ("PASS", "FAIL"):
        print(f"  Assumptions: {ctx.assumption_line}")

    if ctx.ground_truth:
        scored = scoring._score_against_ground_truth(verdict_str, ctx.ground_truth)
        print(f"  Ground truth: {ctx.ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(console._c(label, color))
        else:
            prediction = {"PASS": "yes", "FAIL": "no", "DEFERRED": "abstain"}.get(
                verdict_str, verdict_str.lower()
            )
            print(
                f"non-binary gold; prediction={prediction!r} is compared as "
                f"{scoring._evaluation_code(verdict_str, ctx.ground_truth)}"
            )
            if verdict_str in ("PASS", "FAIL"):
                try:
                    hint = scoring._wh_value_plausibility_hint(ctx.ground_truth, ctx.outcome_candidates)
                except Exception:  # pragma: no cover - triage hint, not load-bearing
                    hint = None
                if hint:
                    print(console._c(f"  ⚠ committed boolean answer on value question — {hint}", "33"))
        console.field("Score", scoring._evaluation_code(verdict_str, ctx.ground_truth))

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
        policy_hash = module_semantic_hash(ctx.module)
        store = LocalExperimentStore(bootstrap._REPO_ROOT / "experiments")
        store.save_policy(ctx.module, semantic_hash=policy_hash)
        artifact_dir = ctx.run_dir if ctx.run_dir is not None else (bootstrap._REPO_ROOT / "bench" / "traces" / f"local_{ctx.args.item}")
        artifact_dir = Path(artifact_dir)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        report_path = generate_html_report(
            run_id=artifact_dir.name,
            item_id=ctx.args.item,
            source_evidence=ctx.evidence_text,
            policy_module=ctx.module,
            scenario_text=ctx.scenario_text,
            premise_expr=ctx.premise_expr,
            conclusion_expr=ctx.conclusion_expr,
            finding=ctx.result.finding,
            gold_answer=ctx.ground_truth,
            verdict_str=verdict_str,
            trace_dir=artifact_dir,
            extra={
                "formalize_mode": ctx.args.formalize_mode,
                "model": ctx.model_label,
                "score_code": scoring._evaluation_code(verdict_str, ctx.ground_truth),
                "confusion_matrix": scoring._confusion_matrix_code(verdict_str, ctx.ground_truth),
                **frontier_bundle._car_contract_metadata(),
                "policy_semantic_hash": policy_hash,
                "llm_call_count": len(state._LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(state._LLM_CALL_TIMINGS), 3),
                **state._CAR_EXTRACTION_STATS,
                "policy_unsupported_fragment_count": len(ctx.policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(ctx.policy_unsupported_query_matches),
                **state._RUN_LEAK_META,
                **({"gate_config": ctx._gate_config_meta} if ctx._gate_config_meta else {}),
            },
        )
        store.log_run(
            {
                "item_id": ctx.args.item,
                "run_id": artifact_dir.name,
                "policy_semantic_hash": policy_hash,
                "finding": ctx.result.finding.value,
                "logical_finding": ctx.result.finding.value,
                "target_status": ctx.target_resolution.status.value,
            "robustness_diagnostics": ctx.robustness_diagnostics,
                "translation_status": "incomplete" if ctx.force_abstain else "accepted",
                "verdict": verdict_str,
                "gold": ctx.ground_truth,
                "score_code": scoring._evaluation_code(verdict_str, ctx.ground_truth),
                "confusion_matrix": scoring._confusion_matrix_code(verdict_str, ctx.ground_truth),
                "formalize_mode": ctx.args.formalize_mode,
                "model": ctx.model_label,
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
                "policy_unsupported_fragment_count": len(ctx.policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(ctx.policy_unsupported_query_matches),
                **state._RUN_LEAK_META,
                **({"gate_config": ctx._gate_config_meta} if ctx._gate_config_meta else {}),
            }
        )
        console.field("Report", str(report_path))
        console.field("Policy hash", policy_hash)
        console.field("Experiment log", str(store.runs_path))
    except Exception as artifact_exc:  # pragma: no cover - best-effort artifacts
        console.warn(f"Failed to write offline artifacts: {artifact_exc}")
