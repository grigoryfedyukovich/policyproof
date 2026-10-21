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
| `backend/app/llm/` | Gemini / Ollama / OpenAI-compatible structured providers |
| `backend/app/cli.py` | Minimal local CLI (`demo`, `llm-status`, `render-module`, `verify-json`) |
| `bench/arc_bench.py` | ConditionalQA one-item research harness |
| `bench/batch_run.py` | Crash-resilient batch runner: drives `arc_bench.py` over many items in subprocesses |
| `bench/report.py` | Single-file HTML report writer |
| `bench/experiment_store.py` | Content-addressed policies + `experiments/runs.jsonl` |
| `docs/` | Architecture and ARc comparison notes |

## Install

```bash
# Core only (Z3; no LLM SDK)
python -m pip install -e .

# Gemini API path (no openai, no CUDA)
python -m pip install -e '.[gemini]'

# Ollama / OpenAI-compatible path
python -m pip install -e '.[llm]'

# Dev + both LLM extras
python -m pip install -e '.[dev]'
pytest
policyproof demo
```

Optional extras:

- `gemini` — Google Gemini via `google-genai` (does **not** install `openai`)
- `llm` — OpenAI SDK (for OpenAI cloud or local Ollama’s compatible `/v1` API)
- `assurance` — cvc5 secondary solver bindings
- `pdf` — pypdf (only if you add PDF ingestion later)

## Bench harness

### Live run (Gemini — recommended lightweight path)

```bash
# .env at repo root
POLICYPROOF_LLM_PROVIDER=gemini
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-2.5-flash
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

### Live run (Gemini via Vertex AI / ADC)

Same provider, no API key: authenticate once with Application Default
Credentials and point the SDK at Vertex AI.

```bash
gcloud config set project YOUR_PROJECT_ID
gcloud services enable aiplatform.googleapis.com
gcloud auth application-default login
gcloud auth application-default set-quota-project "$(gcloud config get-value project)"
```

```bash
# .env at repo root
POLICYPROOF_LLM_PROVIDER=gemini
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=global
GEMINI_MODEL=gemini-2.5-flash
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

`GEMINI_API_KEY` / `GOOGLE_API_KEY` are ignored in this mode; credentials come
from ADC. `GOOGLE_CLOUD_PROJECT` (or `GCLOUD_PROJECT`) is required,
`GOOGLE_CLOUD_LOCATION` defaults to `global`.

### Live local run (Ollama)

```bash
# .env at repo root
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

`--exception-default {classical,normal-case}` (default `classical`) controls how
unmentioned exception symbols are treated at premise construction. B0+ is layered
on `main`. The Sep-16 archived 30/3/4/0 run is the historical B0
comparator; `20bc2b52...` is a candidate code reference, **not a proven
execution SHA**. See [docs/b0plus.md](docs/b0plus.md) and the
[local frozen-evaluation runbook](docs/b0plus_local_run.md).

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

### Step 3M: source definitions and scenario grounding

A research-only two-stage annotation process builds evidence-bound typed role reviews without changing production answers. See [the Step 3M runbook](docs/step3m_independent_source_scenario_review.md). Source and scenario files are reviewed separately, merged only after hash and quote checks, and rechecked by Step 3L. No automatic release certification.

### Step 3N: core-consumer role provenance and counterfactual source gaps

For the six Step 3M reviewed reports, Step 3N separates a core clause *using*
an actor relation from the relation being proved. See
[`docs/step3n_scope_gap_diagnostics.md`](docs/step3n_scope_gap_diagnostics.md).
All source and release decisions stay gated.

### Step 3P: bounded source-semantic sensitivity (research only)

Before accepting any Step 3O semantic interpretation, [Step 3P](docs/step3p_bounded_semantic_sensitivity.md)
re-evaluates all bounded hypothetical rule projections against the unchanged,
source-anchored Step 3M scenario. The six-report cohort has 20 variants,
none proving the missing `dev-245` actor/domain goals. No semantic decisions,
production answers, or release certifications are changed.

### B0+ Step 3R: independent source review and mode consolidation (research only)

Six evidence-bound reviewer packs for Step 3Q cover 26 non-role obligations (13
distinct source anchors across the two diagnostic modes). The Step 3R triage
re-verifies their hashes and reports reviewer findings without certifying any
source condition, clearing the overlap gate, or releasing answers. See
[`docs/step3r_mode_consolidated_reviews.md`](docs/step3r_mode_consolidated_reviews.md).

**Reproduce the bundled six-report evidence (no external archive paths):**

```bash
bash scripts/run_step3r_verified.sh
cat b0plus-step3r-verified/review_triage.md
```

The corrected repository includes the original Step 3J, Step 3P and six reviewed
JSON archives under `evidence/step3r/`, with pinned checksums. See
[`docs/step3r_verified_bundle.md`](docs/step3r_verified_bundle.md).

### Frozen `dev-136` branch challenge (research diagnostic)

`bash scripts/run_step3s_branch_challenge.sh` runs five reproducible
counterfactual checks of the Step 3R `dev-136` bound rule using only pinned
local evidence. No previous-stage ZIP paths or manual downloads are needed.
See `docs/step3s_branch_challenge.md`. This does **not** change production
answers, certify source fidelity, or run the full benchmark.
