"""Command-line argument parser for ``arc_bench``."""

from __future__ import annotations

import argparse

from . import answer_gates, constants, leakguard


def build_parser() -> argparse.ArgumentParser:
    """Build the arc_bench argument parser (extracted verbatim from ``main()``)."""
    parser = argparse.ArgumentParser(
        description="Run one ConditionalQA item through PolicyProof end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default=constants.DEFAULT_BASE,
                        help="Path to ConditionalQA v1_0/ directory")
    parser.add_argument("--split", choices=["dev", "train"], default="dev")
    parser.add_argument("--item", required=True,
                        help="Item ID to run, e.g. dev-N")
    parser.add_argument(
        "--fragmentation-gate", choices=("warn", "abstain", "off"), default="abstain",
        help=("On VALID results, re-check load-bearing same-outcome single-condition groups "
              "under a conjunctive reading. Default 'abstain' defers/refines when the proof "
              "is sensitive; 'warn' is diagnostic-only; 'off' disables the check."),
    )
    parser.add_argument(
        "--ablate-gate", action="append", default=[], choices=sorted(answer_gates.ABLATABLE_GATES),
        metavar="GATE",
        help=("DIAGNOSTIC: disable one answer-layer gate (repeatable; one of "
              + ", ".join(sorted(answer_gates.ABLATABLE_GATES))
              + "). Hard gates (formalization, sink_load_bearing, audit, question_matched) "
              "cannot be ablated. Output is NOT an ordinary benchmark result."),
    )
    parser.add_argument(
        "--question-unsupported-gate", choices=answer_gates.QUESTION_UNSUPPORTED_GATE_MODES, default="strict",
        help=("How leftover question text vetoes the answer. 'strict' (default): any leftover. "
              "'relevant': only leftovers overlapping the queried symbol (also releases VALID). "
              "'invalid-ok': release INVALID findings whose leftovers do not overlap the "
              "queried symbol and whose conclusion is not a bare Boolean literal. EXPERIMENTAL."),
    )
    parser.add_argument(
        "--ambiguity-gate", choices=answer_gates.AMBIGUITY_GATE_MODES, default="always",
        help=("'always' (default): translation ambiguity always vetoes. 'non-conclusive': "
              "it vetoes only when the solver finding is not VALID/INVALID. EXPERIMENTAL."),
    )
    parser.add_argument(
        "--policy-overlap-gate", choices=answer_gates.POLICY_OVERLAP_GATE_MODES, default="lexical",
        help=("'lexical' (default): unsupported policy text overlapping the queried symbol vetoes. "
              "'defeater': additionally require a defeater cue (unless/except/cannot/...) in the "
              "fragment or a +-200 char source window, fail-closed when the fragment cannot be "
              "located. Affects only the answer gate, not materiality review or refine routing. "
              "EXPERIMENTAL."),
    )
    parser.add_argument(
        "--legacy-answer-gates", action="store_true",
        help=("PRECISION PROBE: also let the older tautology / polarity / narrow-permission "
              "vetoes block conclusive answers. Their verdict is always logged on a 'Legacy "
              "gates' line whether or not this flag is set. EXPERIMENTAL."),
    )
    parser.add_argument("--necessity-diagnostic", action="store_true",
                        help="Report independent necessity discharge without changing the logical finding.")
    parser.add_argument(
        "--allow-heuristic", action="store_true",
        help="Deprecated no-op. The heuristic sufficiency second pass is permanently "
             "disabled (build_heuristic_sufficiency_rules always returns []) because "
             "even a labelled PASS_HEURISTIC is an unsupported affirmative guess. "
             "This flag no longer changes runner behavior; retained for CLI compatibility.",
    )
    parser.add_argument("--answer-index", type=int, default=0,
                        help="Which answer branch to use for multi-answer items (default: 0)")
    parser.add_argument("--max-chars", type=int, default=constants.MAX_CHARS_DEFAULT,
                        help="Safety ceiling for the complete source document; oversized documents are refused, never truncated")
    parser.add_argument(
        "--evidence-source",
        choices=list(leakguard.EVIDENCE_SOURCE_CHOICES),
        default=leakguard.EVIDENCE_SOURCE_DOCUMENT,
        help=(
            "Phase 1 policy text. Only 'document' is accepted: the complete "
            "source document, with no annotator gold spans."
        ),
    )
    parser.add_argument("--solver-timeout-ms", type=int, default=3_000,
                        help="Z3 solver timeout per claim in milliseconds")
    parser.add_argument(
        "--exception-default", choices=("classical", "normal-case"), default="classical",
        help=("How unmentioned exception symbols are treated at premise construction. "
              "'classical' (default, sound): leave them free, so a silent scenario does "
              "not entail the grant. 'normal-case': assume each unmentioned exception is "
              "absent. Every committed answer is tagged with its assumption set."),
    )
    parser.add_argument(
        "--model", default=None,
        help=(
            "Override model from .env (GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL); "
            "in offline bundle mode, record the external model identifier in the manifest"
        ),
    )
    parser.add_argument("--llm-timeout", type=int, default=None,
                        help="Override OPENAI_TIMEOUT_SECONDS from .env (seconds)")
    parser.add_argument("--trace-dir", default=constants.DEFAULT_TRACE_DIR,
                        help=f"Directory for trace files (default: {constants.DEFAULT_TRACE_DIR})")
    parser.add_argument(
        "--smt-dump-dir",
        default=None,
        help=(
            "Dump every Phase-3 Z3 query made during verification as a separate "
            "numbered <item>-NNN-*.smt2 file under this directory."
        ),
    )
    parser.add_argument("--no-trace", action="store_true",
                        help="Disable file tracing (terminal output still shown)")
    parser.add_argument(
        "--formalize-mode",
        choices=["monolithic", "car_monolithic", "preprocess"],
        default="car_monolithic",
        help=(
            "Phase 1 strategy: 'monolithic' = one LLM call on the whole evidence "
            "block, freeform PolicyDSL (legacy); 'car_monolithic' = default, one LLM call "
            "on the whole evidence block, but asking for self-contained CAR atoms "
            "(condition/action/relation) instead of freeform PolicyDSL, composed "
            "deterministically like preprocess mode; 'preprocess' = NL→logic tree "
            "split, one LLM call per atomic clause, then deterministic composition."
        ),
    )
    parser.add_argument(
        "--formalize-repair",
        action="store_true",
        help=(
            "After Phase 1 formalization (either mode), send the original paragraph "
            "plus the composed PolicyUnit JSON back to the LLM for validate/repair."
        ),
    )
    parser.add_argument(
        "--validate-composition",
        action="store_true",
        help=(
            "preprocess mode only. For every internal discourse-tree node (every "
            "point where two or more per-clause LLM answers were combined into a "
            "bigger Expr — a conjunction, an if/then, an exception, ...), ALSO "
            "independently reformalize that node's full surface text with a "
            "separate LLM call and compare the two. Diagnostic only: disagreements "
            "are printed and written to preprocess_composition_validation.json in "
            "the trace dir, but do NOT change the run's verdict. A malformed first "
            "response gets ONE schema-repair retry (see "
            "build_atom_list_repair_prompt) before being reported as a validator "
            "error — so budget one extra LLM call per internal node in the common "
            "case, up to two per node if repairs are needed; "
            "preprocess_composition_validation.json and the printed summary both "
            "report how many nodes actually needed the repair retry to parse at "
            "all. Note: a node whose own span has no "
            "action (most antecedent-building conjunctions, e.g. 'A and B' before "
            "the 'then C') reports as not-comparable, not agree/disagree — the "
            "CAR-atom model this reuses can't express a bare fact-conjunction as "
            "a rule, so there's nothing there to actually compare. Also note a "
            "multi-condition, single-action span may legitimately disagree even "
            "when both sides are defensible — see _raw_validate_composition_node."
        ),
    )
    parser.add_argument(
        "--validate-composition-max-leaves",
        type=int,
        default=2,
        help=(
            "With --validate-composition: skip (no LLM call) any node combining "
            "more than this many atomic per-clause answers — a long, multi-fact "
            "policy sentence gets reliably decomposed differently by the two "
            "paths for reasons that are about decomposition granularity, not "
            "content correctness -- unrestricted, this swamps the "
            "agree/disagree signal with structural noise neither side is "
            "actually wrong about. Default 2 — the simplest possible "
            "combination. Raise to score more (noisier) nodes; set to 1 to see "
            "the discourse-tree structure without ever scoring agree/disagree."
        ),
    )
    parser.add_argument(
        "--vocab",
        default=None,
        help=(
            "Path to policy_vocab.json (domain ontology for label→symbol_id). "
            "Default: search next to arc_bench.py / cwd / bench/."
        ),
    )
    parser.add_argument(
        "--vocab-embed",
        action="store_true",
        help=(
            "Optional: use local sentence-transformers (all-MiniLM-L6-v2) to link "
            "novel labels to ontology concepts. Requires the package installed; "
            "deterministic given a frozen model."
        ),
    )
    parser.add_argument(
        "--vocab-learn",
        action="store_true",
        help=(
            "Deprecated and refused. Evaluation runs require a frozen vocabulary; "
            "this option is retained only to give old invocations a clear error."
        ),
    )
    parser.add_argument(
        "--allow-eval-vocab-learn",
        action="store_true",
        help=(
            "Deprecated compatibility flag. It cannot override the frozen-"
            "vocabulary requirement."
        ),
    )
    parser.add_argument(
        "--emit-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 1 alias for --emit-phase formalize_car --bundle-dir DIR. "
            "Write ONLY formalize_car.prompt.txt + placeholder "
            "formalize_car.json and an isolated zip (no scenario/question "
            "files in the zip). Fill formalize_car.json, then --advance-bundle DIR. "
            "Requires --formalize-mode car_monolithic. No live LLM."
        ),
    )
    parser.add_argument(
        "--emit-phase",
        choices=["formalize_car"],
        default=None,
        help=(
            "Wave 1 of the isolated frontier protocol. Currently only "
            "formalize_car is valid at emit time; scenario/question packs "
            "are written by --advance-bundle after composition. Requires "
            "--bundle-dir DIR."
        ),
    )
    parser.add_argument(
        "--bundle-dir",
        default=None,
        metavar="DIR",
        help="Directory for --emit-phase (isolated pack + manifest + OPERATOR.md).",
    )
    parser.add_argument(
        "--advance-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 2: compose filled DIR/formalize_car.json into a PolicyModule, "
            "then write isolated scenario and question packs (separate zips) "
            "using the live premise/question prompts and the compiled "
            "vocabulary / outcome sinks. Fill those JSON files in isolated "
            "model sessions, then --consume-bundle DIR."
        ),
    )
    parser.add_argument(
        "--consume-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 3: load filled formalize_car.json + scenario.json + "
            "question.json from DIR, run parse/gates/SMT. No live LLM. "
            "LLM semantic audits are skipped (deterministic audit still runs; "
            "llm_audit=skipped). Repair hops abstain rather than inventing a fourth fill."
        ),
    )
    parser.add_argument(
        "--refine-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Run the complete --consume-bundle pipeline and push a typed candidate "
            "through Phase 3 even when semantic/audit diagnostics already require "
            "DEFERRED. Then emit the narrowest refinement pack: SAT-model suspect "
            "rules -> refine_car, UNSAT-core rules -> core_check, otherwise only the "
            "scenario/question phase(s) carrying translation diagnostics. The current "
            "run's verdict is pre-refinement; scores after applying feedback are adaptive."
        ),
    )
    parser.add_argument(
        "--apply-refine-car",
        default=None,
        metavar="DIR",
        help=(
            "Preview only DIR/refine_car.json against the current bundle. Do not "
            "modify/remove refine_car.json or any live base JSON. Missing/placeholder "
            "or semantically unchanged refine_car.json is a clean no-op. For a real "
            "CAR change, compose it in isolation and emit fresh "
            "refine_scenario/refine_question packs against that provisional policy."
        ),
    )
    parser.add_argument(
        "--apply-refine-all",
        default=None,
        metavar="DIR",
        help=(
            "Transactionally apply the current filled top-level CAR/scenario/question "
            "refinement batch. Auxiliary action-identity reviews are archived rather "
            "than treated as unsupported. Empty and all-semantic-no-op batches are "
            "successful outcomes; submitted no-ops are archived without changing the "
            "live theory. Every path then runs a fresh verifier/refinement round so "
            "bulk logs remain complete. Changed batches are promoted atomically and "
            "the prior generation is archived under refinement_history/."
        ),
    )
    parser.add_argument(
        "--apply-scenario-grounding",
        default=None,
        metavar="DIR",
        help=(
            "Commit the current filled refine_scenario_grounding review only when its "
            "Step-20 preview is fresh. Every entailed/contradicted decision with exact "
            "scenario evidence is applied as an explicit premise literal; not_stated "
            "and uncertain decisions remain no-ops. No verifier-transition filtering "
            "is used. The previous base generation and review are archived, then a "
            "fresh ordinary verifier pass runs immediately."
        ),
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help=(
            "Staged offline mode (frontier models outside the process). "
            "For each LLM phase: if <phase>.json is filled under this "
            "directory, use it; otherwise write <phase>.prompt.txt + a "
            "placeholder <phase>.json and stop (EmitPending). Fill the "
            "placeholder with the model JSON, re-run the same command. "
            "Repeat until SMT/scoring finishes. No live LLM calls. "
            "Incompatible with a live provider run; use instead of calling "
            "Ollama/Gemini from this process."
        ),
    )
    parser.add_argument(
        "--replay-dir",
        default=None,
        help=(
            "Replay prerecorded responses instead of calling a live LLM — no "
            "Ollama/network required. Point this at either a prior run's "
            "--trace-dir output directory (used as-is, zero conversion) or a "
            "hand-authored directory of '<phase>.json' files, one per phase "
            "this run needs (e.g. 'formalize.json' for monolithic mode, or "
            "'atom_s0_0.json', 'atom_s0_1.0.json', ... for preprocess mode, "
            "plus 'scenario.json' and 'question.json' for Phase 2). A missing "
            "phase is a hard error — replay never silently falls back to a "
            "live call."
        ),
    )
    parser.add_argument(
        "--no-core-check",
        action="store_true",
        help=(
            "With --refine-bundle: skip all core-check audits. By default, a "
            "definite yes/no emits core_check only when deterministic risk features "
            "mark its load-bearing CAR core as worth review."
        ),
    )
    parser.add_argument(
        "--core-check-all",
        action="store_true",
        help=(
            "With --refine-bundle: restore the legacy behavior and audit every "
            "definite yes/no with a non-empty policy-rule core, even when the "
            "deterministic core-risk screen is empty."
        ),
    )
    parser.add_argument("--car-preflight", choices=("off", "report", "strict"), default="report",
                        help="Before --advance-bundle: report citation gaps; strict stops before Phase 2.")
    parser.add_argument("--refinement-max-attempts", type=int, default=None,
                        help="Total review-request budget for a new refinement session (default 6).")
    parser.add_argument("--refinement-max-per-owner", type=int, default=None,
                        help="Review-request budget per CAR/scenario/question owner (default 2).")
    return parser
