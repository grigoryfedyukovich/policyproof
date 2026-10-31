"""arcbench: the implementation behind ``bench/arc_bench.py``.

``bench/arc_bench.py`` is the stable entry point (CLI and legacy imports); the
code lives here, one concern per module.  Cross-module calls are written as
``module.name(...)`` (late-bound) on purpose: it keeps monkeypatching and the
mutable run-state in ``state`` working exactly as in the old single file.

Modules:

    bootstrap                Process bootstrap: line-buffered stdio, repo paths and ``sys.path`` setup.
    state                    Mutable per-run state shared across the arcbench modules.
    constants                Shared CLI/default constants.
    bench_errors             Exceptions raised by the benchmark runner.
    console                  Terminal output helpers (headers, ok/warn/err lines, wrapped fields).
    leakguard                Benchmark-leak firewall: forbidden-key scan, held-out strings, evidence-source resolution.
    llm_calls                Raw LLM call machinery: token accounting, JSON salvage, retries, ``_raw_call``.
    llm_config               LLM provider configuration: .env loading, CLI overrides, model recommendations.
    prompts                  Prompt cards for the DSL and the policy-unit / premise / question prompts.
    dataset                  ConditionalQA loading and HTML-to-text helpers.
    workfiles                Work-directory I/O: replay responses and emitted prompt packs.
    frontier_bundle          Progressive-frontier bundles: manifests, isolated phase packs, emit/advance.
    phase2_coerce            Phase 2 expression/envelope normalisation.
    phase2_atoms             Phase 2 CAR-atom path for scenario and question translation.
    atom_coercion            Deterministic coercion of model-supplied atom lists.
    raw_normalize            Normalisation of raw model envelopes and symbol collection.
    question_match           Structural (no-LLM) outcome-symbol inference and question relevance.
    trust_reviews            Policy-materiality, proof-trust and target-fidelity reviews.
    unmatched_question       Handling of questions that match no policy outcome.
    sat_diagnostics          SAT-suspect routing and antecedent-blocker diagnostics.
    frontier_diagnostics     Progressive-frontier diagnostics and scenario-grounding review.
    action_identity          Action neighbour / identity diagnostics.
    outcomes                 Outcome inference and necessity-guard discharge.
    refine_bundle            Refine bundles: target identification and bundle writing.
    core_check               Core-check bundle construction and consumption.
    phase_fills              Phase fill compatibility checks and refine addenda.
    action_identity_review   Action-identity review prompts, validation, previews and archives.
    refine_apply             Applying refinement fills and maintaining refinement history.
    formalize                Heuristic sufficiency rules, ``_raw_formalize*`` and composition validation.
    vocab_ontology           Policy vocabulary ontology loading and symbol normalisation.
    formalize_preprocess     Preprocessor-driven formalisation: atom-response parsing, repair.
    answer_gates             Conclusion/sink helpers, force-abstain computation and gate controls.
    fragmentation            Fragmented-conjunction sensitivity gate.
    deontic_axioms           Deontic exclusion axioms and tautology checks.
    translate                Scenario/question translation (``_raw_translate_*``, ``_raw_encode_*``).
    scoring                  Environment checks, wh-value hints and answer scoring.
    deferred                 Deferred-emit exit path and refinement-candidate validation.
    cli                      ``main()``: the end-to-end ConditionalQA runner.
    cli_args                 Command-line argument parser for ``arc_bench``.
    strict                   Strict (sealed-protocol) runner: ``strict_main`` and helpers.
"""
