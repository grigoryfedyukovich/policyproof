# PolicyProof system reference (middle path, 0.12)

## Purpose

Research kernel for neurosymbolic policy formalization and verification:

1. Turn policy **evidence** into a typed `PolicyModule`.
2. Turn a **scenario** and **question** into a typed `Claim` (premise + conclusion).
3. Decide `Rules ∧ Premise ⊨ Conclusion` with Z3 and emit a conservative `Finding`.

Primary driver: `bench/arc_bench.py`. Inspectability: per-run HTML report + content-addressed policy JSON + trace directory.

## Trust boundary

```text
source bytes / evidence spans
  → normalize_document (stable spans)
  → LLM structured envelopes (PolicyUnit / CAR atoms)
  → diagnose_policy_unit, composition, lint, typecheck
  → PolicyModule + module_semantic_hash

natural-language scenario / question
  → premise Expr, conclusion Expr (schema-bound)
  → verify_claim
  → Finding + evidence (cores / models) + report.html
```

Never trusted as authority: free-form model prose, unvalidated identifiers, unreviewed product “publish” gates (removed), or solver results that fail independent checks when high-assurance mode is enabled.

## Subsystems

| Subsystem | Responsibility | Modules |
|-----------|----------------|---------|
| DSL | Closed AST, sorts, rules, claims, hashes, render | `app.dsl.*` |
| Compiler | Z3 terms, SMT-LIB, model decode, AST evaluator | `app.compiler.*` |
| Solvers | Optional cvc5 validity recheck | `app.solvers.cvc5_runner` |
| Verifier | Findings, `verify_claim`, alignment/ensemble/bundles (library) | `app.verifier.*` |
| Formalize helpers | Discourse split, CAR compose, lint, unit intake, B0+ protections | `app.policy_builder.{discourse,relation_rules,composition,linting,intake,b0plus}` |

| Documents | Normalization and span model | `app.documents.{models,normalization}` |
| LLM | Structured providers and closed schemas | `app.llm.*` |
| Bench | One-shot QA experiments, reports, run log | `bench/arc_bench.py`, `report.py`, `experiment_store.py` |

## Verdict semantics (library)

Evaluated in a strict order inside `verify_claim` (see `app.verifier.models.Finding`), including complexity / validation failures, impossible premises, invalid, valid, satisfiable-but-not-entailed, and solver unknown.

The bench maps:

| Finding | Bench verdict |
|---------|---------------|
| `VALID` | `PASS` (yes) |
| `INVALID` | `FAIL` (no) |
| Other / abstain | `DEFERRED` (or labeled heuristic tier when enabled) |

## Canonical execution path

`bench/arc_bench.py` is the only documented system entry point. It supports live local execution and offline replay. Library modules under `backend/app/` are implementation surfaces, not alternate product entry points. The `policyproof` CLI is development utility tooling only.

## Artifacts written by a run

Two distinct outcomes:

| Outcome | When | Artifacts |
|---------|------|-----------|
| Full completion (Phase 3 reached) | Live or replay run produces a scored verdict (`PASS` / `FAIL` / `PASS_HEURISTIC` / late `DEFERRED`) | Content-addressed policy dump `experiments/policies/policy_<semantic_hash>.json`, HTML report under the run directory, and a row in `experiments/runs.jsonl` |
| Early abstain | Guard or phase exit before a policy module is finalized (e.g. unmatched question, irreparable premise sink) | Run manifest row in `experiments/runs.jsonl` only — **no** policy hash and **no** HTML report |

Early-DEFERRED accounting is intentional: an abstain before formalization must not invent a policy hash or a report that implies a completed verify path.

## Modes of execution

| Mode | Requirements |
|------|----------------|
| Kernel unit tests | `pip install -e '.[dev]'` |
| Live bench | ConditionalQA data + Gemini / Ollama / OpenAI via `.env` |
| Offline bench | `--replay-dir` with recorded traces |

## Explicitly removed (0.12)

`app.security`, `app.storage`, `app.api`, `app.main`, `app.web`, `app.evaluation`, `app.skill_verification`, `app.domain`, product policy-builder orchestration (builds/workers/publication/review/…), `e2e/`, and enterprise deploy docs.
