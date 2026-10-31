"""Deferred-emit exit path and refinement-candidate validation."""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import (
    bootstrap,
    console,
    constants,
    frontier_bundle,
    phase2_coerce,
    scoring,
    state,
    workfiles,
)


def _emit_deferred_and_exit(
    item_id: str,
    reason: str,
    ground_truth: str,
    formalize_mode: str = "",
    model_label: str = "",
    target_status: str | None = None,
) -> None:
    """Print a DEFERRED/abstain verdict for this item and exit cleanly (0).

    Used whenever the pipeline cannot reach Phase 3 verification at all --
    Phase 1 formalization raised, produced no valid module, produced a
    module with no inferable outcome symbol, or Phase 2a/2b scenario or
    question encoding exhausted the repair pass (including a malformed
    group_instantiations payload) without producing a valid envelope. These
    are legitimate "cannot verify this evidence span" outcomes (most often:
    the span was a single procedural/non-normative clause, a condition with
    nothing in the span that ever governs it, or a Phase 2 response the
    repair pass still couldn't coerce into schema), not script bugs -- and
    should be scored the same way an LLM-reported Phase 2 abstain already is
    (see the question-encoding abstain branch below), not surfaced as a
    crash with no verdict at all. Exiting 0 rather than 1 lets a batch
    runner tell "this item could not be formalized" apart from "the script
    broke".

    Also best-effort logs this run to experiments/runs.jsonl before exiting.
    Regression fix: a batch run once showed roughly half of all completed
    items abstaining via this exact function, and NONE of them were in
    runs.jsonl -- every logged entry came from the run reaching the
    unrelated log_run() call at the bottom of main(), which sys.exit(0)
    here always skipped. Any report/aggregation built on runs.jsonl was
    silently blind to that whole slice of completed runs, systematically
    undercounting abstentions. No HTML report or policy-hash is produced
    here (there is often no valid PolicyModule yet at this point) -- only
    the run manifest, with "finding": "NOT_REACHED" to distinguish these
    from a real Z3 Finding so downstream consumers can't confuse the two.
    """
    console.err(reason)
    print()
    print(console._c(constants.SEPARATOR, "90"))
    print(console._c(f"  DEFERRED  verdict: abstain  —  item {item_id}", "33"))
    if ground_truth:
        scored = scoring._score_against_ground_truth("DEFERRED", ground_truth)
        print(f"  Ground truth: {ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(console._c(label, color))
        else:
            print(
                f"non-binary gold; prediction='abstain' is compared as "
                f"{scoring._evaluation_code('DEFERRED', ground_truth)}"
            )
        console.field("Score", scoring._evaluation_code("DEFERRED", ground_truth))
    print(console._c(constants.SEPARATOR, "90"))
    # This abstain path used to exit before printing LLM timing/token
    # stats, which were only ever printed from the main PASS/FAIL/DEFERRED
    # summary path below -- a run that abstained here simply had no timing
    # line in its trace. Printed here too now, so an
    # abstain gets the same diagnostics as every other verdict.
    try:
        if state._LLM_CALL_TIMINGS:
            total = sum(state._LLM_CALL_TIMINGS)
            slowest = max(state._LLM_CALL_TIMINGS)
            print(f"  LLM time        : {total:.1f}s total across {len(state._LLM_CALL_TIMINGS)} call(s), slowest {slowest:.1f}s")
        if state._LLM_TOKEN_STATS:
            pt = sum(int(s.get("prompt_tokens",0)) for s in state._LLM_TOKEN_STATS)
            ct = sum(int(s.get("completion_tokens",0)) for s in state._LLM_TOKEN_STATS)
            tt = sum(int(s.get("total_tokens",0)) for s in state._LLM_TOKEN_STATS)
            print(f"  LLM tokens      : prompt={pt}  completion={ct}  total={tt}  across {len(state._LLM_TOKEN_STATS)} call(s)")
    except Exception:
        pass
    print(console._c(constants.SEPARATOR, "90"))
    try:
        try:
            from experiment_store import LocalExperimentStore  # noqa: PLC0415
        except ImportError:
            import sys as _sys
            _bench_dir = bootstrap._BENCH_DIR
            if str(_bench_dir) not in _sys.path:
                _sys.path.insert(0, str(_bench_dir))
            from experiment_store import LocalExperimentStore  # noqa: PLC0415

        store = LocalExperimentStore(bootstrap._REPO_ROOT / "experiments")
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{item_id}"
        store.log_run({
            "item_id": item_id,
            "run_id": run_id,
            "policy_semantic_hash": None,
            "finding": "NOT_REACHED",
            "verdict": "DEFERRED",
            "gold": ground_truth,
            "score_code": scoring._evaluation_code("DEFERRED", ground_truth),
            "confusion_matrix": scoring._confusion_matrix_code("DEFERRED", ground_truth),
            "formalize_mode": formalize_mode,
            "model": model_label,
            **frontier_bundle._car_contract_metadata(),
            **state._CAR_EXTRACTION_STATS,
            "abort_reason": reason,
            **({"target_status": target_status, "solver_reached": False} if target_status else {}),
            "report_path": None,
            "trace_dir": None,
            "llm_call_count": len(state._LLM_CALL_TIMINGS),
            "llm_time_seconds": round(sum(state._LLM_CALL_TIMINGS), 3) if state._LLM_CALL_TIMINGS else 0.0,
            "llm_slowest_call_seconds": round(max(state._LLM_CALL_TIMINGS), 3) if state._LLM_CALL_TIMINGS else 0.0,
            "llm_prompt_tokens": sum(int(s["prompt_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
            "llm_completion_tokens": sum(int(s["completion_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
            "llm_total_tokens": sum(int(s["total_tokens"]) for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else 0,
            "llm_token_stats_estimated": any(s.get("estimated") for s in state._LLM_TOKEN_STATS) if state._LLM_TOKEN_STATS else False,
            **state._RUN_LEAK_META,
        })
    except Exception as log_exc:  # pragma: no cover - best-effort logging
        console.warn(f"Failed to log early-abstain run: {log_exc}")
    if state._ACTIVE_REFINEMENT_RUNTIME is not None and state._REFINE_BUNDLE_MODE:
        state._ACTIVE_REFINEMENT_RUNTIME.terminal("no_target" if "question" in reason.lower() else "unsupported_fragment")
    sys.exit(0)


def _validate_refinement_candidate(
    bundle: Path, car_only: bool, *, norm_doc: Any, span_id: str,
    proposal_id: str, document_id: str, source_text: str,
) -> None:
    from app.dsl.ast import Claim, GroupInstantiation, Expr
    from app.dsl.typecheck import validate_claim
    from app.compiler.z3_compiler import compile_policy, compile_expr
    from app.llm.services import retain_quantitative_coverage_gaps, apply_initial_car_safeguards
    import z3

    raw = workfiles._read_json_maybe_fenced(bundle / "formalize_car.json")
    old = workfiles._read_json_maybe_fenced(state._ACTIVE_REFINEMENT_RUNTIME.bundle / "formalize_car.json")
    atoms = (frontier_bundle._parse_refinement_car_payload(raw) if car_only or raw != old
             else frontier_bundle._parse_formalize_car_payload(raw))
    old_parsed = frontier_bundle._parse_formalize_car_payload(old)
    supplied_source = frontier_bundle._car_reply_source(bundle, source_text)
    old_atoms = Counter(json.dumps(a.model_dump(mode="json"), sort_keys=True) for a in old_parsed.atoms)
    # Newly changed supported CAR records must cite original source bytes. Exact
    # quotation is provenance, not a source-semantic completeness certificate.
    for parsed_atom in atoms.atoms:
        atom = parsed_atom.model_dump(mode="json")
        encoded = json.dumps(atom, sort_keys=True)
        if old_atoms[encoded]:
            old_atoms[encoded] -= 1
            continue
        if not atom.get("unsupported"):
            quote = atom.get("source_quote")
            if not isinstance(quote, str) or not quote.strip() or quote not in supplied_source:
                raise ValueError("changed supported CAR atom requires an exact source_quote")
            if atom.get("scope_conditions"):
                scope_quote = atom.get("scope_quote")
                if not isinstance(scope_quote, str) or not scope_quote.strip() or scope_quote not in supplied_source:
                    raise ValueError("changed inherited scope requires an exact scope_quote")
    from app.documents.normalization import normalize_text
    from app.llm.source_alignment import align_car_source
    atoms, _ = align_car_source(atoms, supplied_source=supplied_source,
                                canonical_source=normalize_text(source_text))
    source_text = normalize_text(source_text)
    atoms, _ = retain_quantitative_coverage_gaps(atoms, source_text)
    atoms, _ = apply_initial_car_safeguards(atoms, source_text)
    _, module = frontier_bundle._compose_module_from_atoms(atoms, proposal_id=proposal_id,
        document_id=document_id, span_id=span_id, norm_doc=norm_doc)
    compiled = compile_policy(module)
    solver = z3.Solver()
    solver.set(timeout=2000)
    solver.add(*compiled.all_constraints)
    if not car_only:
        scenario = phase2_coerce._coerce_phase2_envelope(workfiles._read_json_maybe_fenced(bundle / "scenario.json"), kind="premise")
        question = phase2_coerce._coerce_phase2_envelope(workfiles._read_json_maybe_fenced(bundle / "question.json"), kind="question")
        for phase, payload, expression in (("scenario", scenario, "premise"), ("question", question, "conclusion")):
            for key in ("schema_version", "translator_id", "policy_model_id", "policy_semantic_hash"):
                if not isinstance(payload.get(key), str):
                    raise ValueError(f"{phase} envelope requires string {key}")
            for key in ("ambiguities", "unsupported_fragments"):
                values = payload.get(key, [])
                if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
                    raise ValueError(f"{phase}.{key} must be a list of objects")
            if expression not in payload:
                raise ValueError(f"{phase} envelope missing {expression}")
        if not isinstance(question.get("matched", True), bool):
            raise ValueError("question.matched must be Boolean")

        claim = Claim(claim_id="refinement-preflight", source_text="source-bound translation review",
            premise=Expr.model_validate(scenario["premise"]),
            conclusion=Expr.model_validate(question["conclusion"]),
            group_instantiations=tuple(GroupInstantiation.model_validate(g) for g in scenario.get("group_instantiations", [])))
        validate_claim(module, claim.premise, claim.conclusion, claim.group_instantiations)
        solver.add(compile_expr(claim.premise, compiled.context,
            group_instantiations={g.group_id: g for g in claim.group_instantiations}))
    if solver.check(*compiled.activations.values()) != z3.sat:
        raise ValueError("candidate policy/premise consistency was not established")
