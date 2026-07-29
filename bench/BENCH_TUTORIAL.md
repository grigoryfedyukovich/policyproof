# ConditionalQA × PolicyProof — Benchmark Tutorial

Run one QA item from the ARc paper's evaluation dataset through PolicyProof
end-to-end, in your terminal, with no server and no database.

---

## What happens in one run

```
ConditionalQA item (e.g. dev-2)
        │
        ▼
Phase 0 ── Print item: scenario, question, answer, conditions, evidence spans
        │   Print resolved LLM config (from .env + any CLI overrides)
        │
        ▼
Phase 1 ── FORMALIZE
        │   LLM reads the evidence spans from the item (not the full document)
        │   Raw API call — no output_schema injected
        │   Produces a PolicyModule (typed symbols + rules)
        │   Auto-accepted: lint warnings are printed but do not stop the run
        │
        ▼
Phase 2 ── TRANSLATE
        │   LLM reads scenario + question + plain answer text
        │   Raw API call — no output_schema injected
        │   Conditions are NOT sent — they are what the solver verifies
        │   Produces typed Claims (premise + conclusion over PolicyModule vocab)
        │
        ▼
Phase 3 ── VERIFY
        │   Z3 solver checks each claim against the policy rules
        │   Prints: finding, satisfying assignment, counter-example
        │
        ▼
Summary ── one-line verdict (PASS / DEFERRED / ABORTED)
```

---

## Prerequisites

### 1. Python environment

Requires **Python 3.12+**.

```bash
cd policyproof
pip install -e ".[llm]"    # installs z3-solver, openai, etc.
```

### 2. Ollama

```bash
# macOS / Linux
curl -fsSL https://ollama.com/install.sh | sh

# start the server (keep this terminal open)
ollama serve

# pull a model — see recommendations below
ollama pull qwen2.5:14b
```

**Model recommendations:**

| Model | Size | Notes |
|---|---|---|
| `qwen2.5:14b` | ~10 GB | Minimum reliable model for this DSL schema |
| `qwen2.5:32b` | ~24 GB | Strongest; requires a GPU |

> **Do NOT use coder or small models.** Both coder variants (e.g.
> `qwen2.5-coder`) and general-purpose models below ~10B parameters
> (e.g. `llama3.1:latest`) fail on the nested DSL schema. They produce
> camelCase field names instead of snake_case, hallucinate operators like
> `len`/`iff-then`, and emit raw bool/int literals instead of typed `Expr`
> objects. The script warns you before the first LLM call if a weak model
> is detected.

### 3. Dataset

```bash
# from the repo root
unzip ConditionalQA-master.zip
# result: ./ConditionalQA-master/v1_0/{dev,train,documents}.json
```

### 4. `.env` file

All configuration lives in the repo root `.env`. The script loads it
automatically — no environment variables need to be set manually.

```bash
cp .env.example .env
```

`.env.example` ships with Option A (OpenAI/cloud) active and Option B
(Ollama) commented out. For local Ollama use, comment out Option A entirely
and uncomment Option B. You should end up with:

```env
POLICYPROOF_LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:14b
OLLAMA_BASE_URL=http://localhost:11434/v1
OPENAI_API_MODE=chat_completions
OPENAI_TIMEOUT_SECONDS=180
OPENAI_MAX_ATTEMPTS=1
POLICYPROOF_LLM_CACHE_ENABLED=false
```

`.env` is parsed first-occurrence-wins. If you leave any Option A line
uncommented it silently takes priority — comment out the whole block.

**Key settings explained:**

| Key | Why it matters |
|---|---|
| `POLICYPROOF_LLM_PROVIDER=ollama` | The only value this script accepts; exits with a clear error otherwise |
| `OLLAMA_MODEL` | The model Ollama serves; must match `ollama list` exactly |
| `OLLAMA_BASE_URL` | Where Ollama listens; defaults to `http://localhost:11434/v1` |
| `OPENAI_API_MODE=chat_completions` | Ollama only implements `/v1/chat/completions` |
| `OPENAI_TIMEOUT_SECONDS=180` | Local models generating structured JSON take 60–180 s; the default 12 s causes silent failures |
| `OPENAI_MAX_ATTEMPTS=1` | Prevents silent retries that just double the wait before the same failure |
| `POLICYPROOF_LLM_CACHE_ENABLED=false` | Each run calls the model fresh |

### 5. File layout

```
policyproof/                ← repo root (your working directory)
  .env                      ← LLM config lives here
  .env.example              ← template to copy from
  backend/                  ← Python package
  bench/
    arc_bench.py            ← main script
    extract_conditionalqa.py
    traces/                 ← auto-created; one dir per run (gitignored)
  ConditionalQA-master/
    v1_0/
      dev.json
      train.json
      documents.json
```

---

## Running your first experiment

```bash
# from policyproof/ (the repo root)
python bench/arc_bench.py \
  --base ./ConditionalQA-master/v1_0 \
  --item dev-2
```

The model and timeout come from `.env`. That's it.

---

## CLI flags

```
--base PATH              Path to ConditionalQA v1_0/  (default: ./ConditionalQA-master/v1_0)
--split dev|train        Which split to use (default: dev)
--item ID                Item to run, e.g. dev-2  (required)
--model NAME             Override OLLAMA_MODEL from .env (e.g. qwen2.5:14b)
--answer-index N         Which answer branch for multi-answer items (default: 0)
--max-chars N            Max chars of evidence text sent to LLM in Phase 1 (default: 10000)
--solver-timeout-ms N    Z3 solver timeout per claim in ms (default: 3000)
--llm-timeout N          Override OPENAI_TIMEOUT_SECONDS from .env (seconds)
--trace-dir PATH         Where to write request/response traces (default: bench/traces)
--no-trace               Disable tracing entirely
```

`--model` and `--llm-timeout` are the only two flags that override `.env`.
Everything else is read exclusively from `.env`.

---

## Tracing

Tracing is **on by default**. Every LLM call prints:
- The exact system prompt
- The exact user payload (the JSON schema is elided from the preview; full
  copy is always in the trace file)
- The exact raw response, before any parsing

Each run writes to `bench/traces/<timestamp>_<item>/`:
- `01-formalize-request.json` / `01-formalize-response.json`
- `02-translate-request.json` / `02-translate-response.json`

This is the only reliable way to diagnose schema failures — once Pydantic
validation fails, the raw response is gone; only the error survives.

---

## Understanding the output

### Phase 0 — Item

Prints the full ConditionalQA item and the resolved LLM config. Check the
config block before waiting for a model response:

```
  LLM provider    : Ollama (openai-compat)
  Model           : qwen2.5:14b
  API mode        : chat_completions
  LLM timeout     : 180 s
  Base URL        : http://localhost:11434/v1
  Trace dir       : bench/traces/20260729T182412Z_dev-2
```

### Phase 1 — PolicyModule

Phase 1 sends only the **evidence spans** from the ConditionalQA item to
the LLM — not the full source document. Evidence spans are the annotator-
identified excerpts that directly support the answer. This keeps the input
focused and avoids the model producing rules about unrelated sections.

```
  Source          : evidence spans from item
  Chars           : 328
```

A successful run prints:

```
  ✓ PolicyModule: 2 declaration(s), 1 rule(s), 2 diagnostic(s)

── Declarations ──
  has_consent      : Bool   Whether consent of all responsible parties is obtained.
  can_change_surname : Bool Whether the surname change is permitted.

── Rules (structured English) ──
  [r-001] WHEN TRUE ASSERT has_consent IMPLIES can_change_surname
          SOURCE span_b9b77...
```

Lint diagnostics are printed but do not abort the run:

| Diagnostic | Meaning |
|---|---|
| `MISSING_PROVENANCE` | Declaration has no source span reference — benign for bench |
| `CONTRADICTORY_RULES` | Two rules that can never both hold — policy is ambiguous |
| `DOCUMENT_ID_MISMATCH` | Internal ID mismatch — indicates a double-call bug |

### Phase 2 — Claims

Phase 2 sends `scenario + question + plain answer text` only. The
conditions from the ConditionalQA item are deliberately withheld — they
are what the solver should evaluate, not something pre-fed to the
translator.

```
  Text sent to LLM:
  Scenario: I am a guardian to a 16 year old boy ...
  Question: Can I apply to change his surname to mine?
  Answer: yes
```

A successful translation:

```
  ✓ 2 claim(s) produced

    Claim         : c-001
    Premise       : TRUE
    Conclusion    : can_change_surname
```

### Phase 3 — Findings

```
    Claim         : c-001
    Finding       : SATISFIABLE_BUT_NOT_ENTAILED
    Satisfying    :
      has_consent = True
      can_change_surname = True
    Counter-ex    :
      has_consent = False
      can_change_surname = False
```

**Finding taxonomy:**

| Finding | Meaning |
|---|---|
| `VALID` | Conclusion is mathematically entailed by the policy + premises |
| `INVALID` | Conclusion directly contradicts the policy |
| `SATISFIABLE_BUT_NOT_ENTAILED` | Consistent but not fully proven — context missing |
| `IMPOSSIBLE_PREMISES` | Premises contradict the policy itself |
| `NO_TRANSLATION` | QA text could not be expressed in the policy vocabulary |
| `TRANSLATION_AMBIGUOUS` | Translation was internally inconsistent |
| `TOO_COMPLEX` | Token or timeout limits exceeded |
| `SOLVER_UNKNOWN` | Z3 hit its timeout without a verdict |

### Summary line

```
  PASS      1/1 claim(s) VALID  —  item dev-2
  DEFERRED  0/2 claim(s) VALID  —  item dev-2
  ABORTED   —  item dev-2
```

`DEFERRED` means no claim reached `VALID` — not a crash, just not provable
with the current policy model or translation. The most common cause is a
Phase 1 PolicyModule that doesn't capture the right outcome variable.

---

## Troubleshooting

### `POLICYPROOF_LLM_PROVIDER` error on startup

```
  ✗ POLICYPROOF_LLM_PROVIDER is 'openai'; this script requires 'ollama'.
```

Your `.env` still has Option A active. Set `POLICYPROOF_LLM_PROVIDER=ollama`.

### `model_unavailable` — timeout

```
  ✗ Formalization LLM call failed: model_unavailable
    cause: APITimeoutError: Request timed out after 12.0s
```

Increase the timeout:

```bash
python bench/arc_bench.py --item dev-2 --llm-timeout 300
```

or set `OPENAI_TIMEOUT_SECONDS=300` in `.env`.

### `invalid_model_response` — schema validation failure

```
  ✗ Formalization response failed schema validation:
    [rules → 0 → guard]  Input should be an object
```

The model responded but its JSON doesn't match the DSL schema. The raw
response is printed above the error — read it to see exactly what the model
produced. Common causes:

| Symptom in raw response | Cause |
|---|---|
| `proposalId`, `ruleId` (camelCase) | Model too small; use `qwen2.5:14b` |
| `"op": "len"` or `"op": "iff-then"` | Hallucinated operators; model too small |
| `"guard": null` or `"guard": true` | Raw literal where `Expr` object required |
| `"fragment"` instead of `"text"` | Patched automatically by `_normalize_raw()` |

### `DEFERRED` on every run

The PolicyModule is missing the outcome variable the question asks about.
Check the declarations printed in Phase 1 — if `can_change_surname` (or
whatever the answer concerns) is absent, the translator has no symbol to
map the conclusion to, and the solver can't prove anything useful. This is
a model quality limitation, not a bug.
