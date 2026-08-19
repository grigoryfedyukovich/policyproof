# PolicyProof — neurosymbolic policy verification research kernel

**Version 0.12.0** (middle path)

PolicyProof converts natural-language policy evidence and claims into a **typed PolicyDSL**, then checks logical entailment with **Z3**. The LLM proposes structured formalizations; deterministic validation and the solver are the authority.

The **only benchmark / system entry point** is the terminal harness:

```bash
python bench/arc_bench.py --base /path/to/ConditionalQA/v1_0 --item dev-12
```

`policyproof` (the package CLI) provides **development smoke-test and utility commands only** (`demo`, `llm-status`, `render-module`, `verify-json`); it is not an alternate product or experiment entry point.

There is **no** multi-tenant SaaS app, OIDC/RBAC, FastAPI product API, or browser review/annotate UI in this tree. Those surfaces were removed; recover them only from [git history](https://github.com/grigoryfedyukovich/policyproof/commit/5d48cd0f11ab9dae47655a6f2df4e43d10b5a273) if needed.

## Trust boundary

```text
evidence spans
  → discourse / CAR formalization (LLM, schema-constrained)
  → composition + lint + typecheck
  → PolicyModule (content-addressed hash)

scenario + question
  → premise Expr + conclusion Expr
  → verify_claim (Z3; optional cvc5 in library)
  → Finding + offline HTML report + policy_<hash>.json
```

## Layout

| Path | Role |
|------|------|
| `backend/app/dsl/` | Typed AST, typecheck, canonicalize, hashes, renderer |
| `backend/app/compiler/` | Z3 compiler, SMT-LIB export, model evaluator |
| `backend/app/solvers/` | Optional cvc5 secondary recheck |
| `backend/app/verifier/` | `verify_claim`, findings, evidence; ensemble/alignment helpers (library) |
| `backend/app/policy_builder/` | `discourse`, `relation_rules`, `composition`, `linting`, `intake` |
| `backend/app/documents/` | `models`, `normalization` (source spans) |
| `backend/app/llm/` | Ollama / OpenAI-compatible structured providers |
| `backend/app/cli.py` | Minimal local CLI (`demo`, `llm-status`, `render-module`, `verify-json`) |
| `bench/arc_bench.py` | ConditionalQA one-item research harness |
| `bench/batch_run.py` | Crash-resilient batch runner: drives `arc_bench.py` over many items in subprocesses |
| `bench/report.py` | Single-file HTML report writer |
| `bench/experiment_store.py` | Content-addressed policies + `experiments/runs.jsonl` |
| `docs/` | Architecture and ARc comparison notes |

## Install

```bash
python -m pip install -e '.[dev,llm]'
pytest
policyproof demo
```

Optional extras:

- `llm` — OpenAI-compatible client (Ollama / cloud)
- `assurance` — cvc5 secondary solver bindings
- `pdf` — pypdf (only if you add PDF ingestion later)

## Bench harness

### Live local run (Ollama)

```bash
# .env at repo root (see .env.example)
POLICYPROOF_LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:14b
OLLAMA_BASE_URL=http://localhost:11434/v1
OPENAI_API_MODE=chat_completions
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

Formalize modes: `monolithic` | `car_monolithic` | `preprocess`.

### Batch runs

`bench/batch_run.py` drives `arc_bench.py` over many items, each in its own
subprocess (so one item's crash or `sys.exit()` can't take the batch down),
and keeps scored (PASS/FAIL/PASS_HEURISTIC/DEFERRED) and attempted-but-unscored
(crashed/timed-out) items in separate buckets:

```bash
python bench/batch_run.py --item-range dev:0:34 --jobs 4 \
  -- --formalize-mode preprocess
```

Anything after `--` is passed through verbatim to every `arc_bench.py` call.

### Offline replay (no network / no model)

```bash
python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --replay-dir bench/traces/<existing_run_dir>
```

### Artifacts

| Artifact | Location |
|----------|----------|
| LLM call traces | `bench/traces/<timestamp>_<item>/` |
| HTML report | `…/report.html` |
| Policy dump | `experiments/policies/policy_<semantic_hash>.json` |
| Run log | `experiments/runs.jsonl` |

Design notes: `bench/BENCH_SPEC.md`, `bench/BENCH_TUTORIAL.md`.

## Development CLI (utilities only)

Not a system entry point — use `bench/arc_bench.py` for experiments.

```bash
policyproof demo                          # deterministic park-policy findings
policyproof llm-status
policyproof render-module module.json
policyproof verify-json module.json claim.json
```

## Documentation

| Doc | Purpose |
|-----|---------|
| [docs/index.md](docs/index.md) | Doc map |
| [docs/system_reference.md](docs/system_reference.md) | Kernel subsystems |
| [docs/policyproof_vs_arc_analysis.md](docs/policyproof_vs_arc_analysis.md) | Mapping to the ARc paper |

## Relation to ARc and LINC

- **ARc-shaped:** separate policy formalization vs claim verification, SMT solver, conservative findings, optional multi-translator agreement in `app.verifier`.
- **Not LINC:** LINC is NL→FOL→Prover9 with majority vote over solver labels in one shot. PolicyProof uses a closed typed DSL and Z3 against an explicit policy module.

## Non-goals

- Multi-tenant database, RLS, OIDC, RBAC
- Product HTTP API and browser review/annotate workflows
- Skill-verification side corpus
- Claiming production soundness without held-out live evaluation

## License / contributing

See `CONTRIBUTING.md`. Prefer small PRs that preserve conservative verifier behavior and keep `bench/arc_bench.py` working under `--replay-dir`.
