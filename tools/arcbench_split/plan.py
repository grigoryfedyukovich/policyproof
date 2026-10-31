"""Module plan for splitting bench/arc_bench.py into the ``arcbench`` package.

Each entry is (first_line, module).  A top-level unit belongs to the module of the
last entry whose first_line <= unit start (units are contiguous in the original
file, and leading banner comments travel with the unit that follows them).

``OVERRIDES`` pins individual names to a module regardless of position.
"""
from __future__ import annotations

# (first line in original arc_bench.py, module name)
RANGES: list[tuple[int, str]] = [
    (184,   "bootstrap"),        # _REPO_ROOT/_BACKEND/_BENCH_DIR (paths)
    (197,   "state"),            # _ACTIVE_REFINEMENT_RUNTIME
    (200,   "constants"),        # SEPARATOR, DEFAULT_BASE, ...
    (208,   "leakguard"),        # EVIDENCE_SOURCE_*, forbidden-key sets, leak scan
    (321,   "state"),            # leak/LLM run-state
    (363,   "llm_calls"),        # _SLOW_CALL_WARN_SECONDS
    (371,   "llm_config"),       # RECOMMENDED_MODELS, WEAK_MODEL_PATTERNS ...
    (375,   "prompts"),          # DSL prompt card + build_*_prompt
    (1170,  "llm_config"),       # _load_env_file
    (1201,  "console"),             # terminal helpers
    (1241,  "dataset"),          # HTML strip + ConditionalQA loading
    (1312,  "bench_errors"),           # BenchConfigError, EmitPending, ... (+ state vars pinned below)
    (1345,  "leakguard"),        # collect_held_out_leak_strings ... assert_no_benchmark_leak
    (1573,  "llm_config"),       # apply_cli_overrides ... _extract_raw_client
    (1654,  "workfiles"),        # replay loading, work-dir pack I/O
    (1886,  "frontier_bundle"),  # isolated phases + advance/emit bundle
    (2689,  "llm_calls"),        # token usage, JSON salvage, _raw_call
    (3400,  "phase2_coerce"),    # expr/envelope normalisation for phase 2
    (3602,  "phase2_atoms"),     # CAR-atom path for scenario/question
    (4148,  "atom_coercion"),    # deterministic atom-list coercion
    (4435,  "raw_normalize"),    # _normalize_raw, _collect_symbol_ids
    (4588,  "question_match"),   # outcome-symbol inference / question relevance
    (4882,  "trust_reviews"),    # policy-materiality, proof-trust, target-fidelity
    (5769,  "unmatched_question"),
    (6067,  "sat_diagnostics"),  # SAT-suspect routing + antecedent blockers
    (6317,  "frontier_diagnostics"),  # progressive-frontier diagnostics + grounding review
    (6836,  "action_identity"),  # action neighbour / identity diagnostics
    (7292,  "outcomes"),         # outcome inference + necessity guard discharge
    (7839,  "refine_bundle"),    # identify targets, write/maybe_write refine bundle
    (8433,  "core_check"),       # core-check bundle
    (9086,  "phase_fills"),      # fill compatibility, refine addenda
    (9479,  "action_identity_review"),  # action-identity review/preview + archives
    (10062, "refine_apply"),     # apply_* + refinement history
    (11114, "formalize"),        # heuristic sufficiency, _raw_formalize*, composition validation
    (11792, "vocab_ontology"),            # vocabulary ontology + normalisation
    (12525, "formalize_preprocess"),  # _parse_atom_response ... _raw_formalize_repair
    (13242, "answer_gates"),     # sink/modality helpers, force-abstain, gate controls
    (13998, "fragmentation"),    # fragmented-conjunction sensitivity gate
    (14137, "deontic_axioms"),   # deontic exclusion axioms + tautology checks
    (14359, "translate"),        # scenario/question translation (_raw_translate_*, _raw_encode_*)
    (15397, "scoring"),          # _check_env, wh-value hint, scoring
    (15611, "deferred"),         # _emit_deferred_and_exit, _validate_refinement_candidate
    (15801, "cli"),              # main
    (19008, "strict"),           # strict_main + helpers
]

# Names pinned regardless of position.
OVERRIDES: dict[str, str] = {
    # mutable run state -> one module, always accessed as ``state.NAME``
    "_ACTIVE_REFINEMENT_RUNTIME": "state",
    "_HELD_OUT_LEAK_STRINGS": "state",
    "_RUN_LEAK_META": "state",
    "_LLM_PROVIDER_NAME": "state",
    "_LLM_CALL_TIMINGS": "state",
    "_LLM_TOKEN_STATS": "state",
    "_CAR_EXTRACTION_STATS": "state",
    "_WORK_DIR": "state",
    "_CONSUME_BUNDLE_MODE": "state",
    "_REFINE_BUNDLE_MODE": "state",
    "_VOCAB_CACHE": "state",
    # evidence-source constants live with the leak guard
    "EVIDENCE_SOURCE_DOCUMENT": "leakguard",
    "EVIDENCE_SOURCE_ORACLE_SPANS": "leakguard",
}
