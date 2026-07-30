# ConditionalQA × PolicyProof — Benchmark Tutorial

Run one QA item from the ARc paper's evaluation dataset through PolicyProof
end-to-end, in your terminal, with no server and no database.

---

## What happens in one run

```
ConditionalQA item (e.g. dev-2)
        │
        ├─────────────────────────────────────────────┐
        │                                             │
        ▼                                             ▼
  CONDITIONS text                             SCENARIO text
  (policy IF-clauses from item)               (guardian's situation)
        │                                             │
        ▼                                             ▼
Phase 1 ── FORMALIZE                        Phase 2 ── TRANSLATE
        │   LLM reads conditions only               │   LLM reads scenario only
        │   No question. No answer.                 │   No question. No answer.
        │   Produces PolicyModule                   │   Produces Premise facts
        │   (typed symbols + rules)                 │   (facts stated in scenario)
        │                                             │
        │   Outcome symbol found structurally:       │
        │   walk every rule → collect consequents   │
        │   → drop symbols that also appear as      │
        │     antecedents → remaining sinks         │
        │     are the governed outcomes             │
        │                                             │
        └──────────────────┬──────────────────────────┘
                           │
                           ▼
                  Phase 3 ── VERIFY
                           │   Z3 entailment check:
                           │   does premise entail outcome?
                           │   Prints: finding, satisfying
                           │   assignment, counter-example
                           ▼
                        Verdict
                    yes / no / abstain
                           │
                           ▼  (outside PolicyProof)
                  Compare against held-out ANSWER
                  ("yes" / "no") stored in dataset
```

**Key invariant:** the answer stored in the dataset never enters the
pipeline. It is held out and used only for evaluation at the very end.
The system reasons independently from conditions and scenario alone,
then its verdict is compared against the ground truth.

---

## Why conditions, not the full document

ConditionalQA items carry two pieces of structured text that together
define the verification problem:

- **Conditions** (the IF-clauses): natural language statements of when
  the answer holds — e.g. "You'll need to get the consent of everyone
  who has parental responsibility..." These are the policy rules.
- **Scenario**: the user's situation — e.g. "I am a guardian to a 16
  year old boy from Syria...". These are the premise facts.

The evidence spans in each item are the annotator-identified excerpts
from the source document that directly support the answer. They contain
exactly the same policy provisions as the conditions, and are used as
Phase 1 input because they are the raw policy text — shorter and more
focused than the full source document.

---

## How the outcome symbol is discovered

This is what makes the DSL architecture different from asking an LLM to
guess the answer. Once Phase 1 produces a PolicyModule, the outcome
symbol is found by **graph analysis alone** — no question, no answer
needed:

1. Walk every rule in the module
2. Collect every `symbol_id` that appears as a rule consequent
3. Drop any symbol that also appears inside a guard or antecedent
   anywhere in the module (those are intermediate inputs)
4. What remains are **sinks** — symbols nothing else depends on

For `dev-2`, a correct formalization of the conditions text produces
exactly one sink: `can_change_surname`. The conditions text names the
governed action itself ("changing the child's surname"), so the LLM
naturally makes it a consequent. No question required.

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
- The exact user payload (the JSON schema is elided from the preview;
  full copy is always in the trace file)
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
identified excerpts that directly support the answer. They contain the
policy conditions that govern the outcome. This keeps the input focused
and produces a PolicyModule where the outcome symbol is discoverable
structurally.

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

### Phase 2 — Premise facts

Phase 2 sends **scenario text only** — the user's situation, with no
question and no answer. The translator derives premise facts: the concrete
variable assignments the scenario implies, expressed over the PolicyModule
vocabulary.

```
  Text sent to LLM:
  Scenario: I am a guardian to a 16year old teenage boy from Syria ...
```

The outcome symbol (`can_change_surname`) was already identified
structurally in Phase 1. Phase 2 does not need to know the question or
the answer — it only needs to read the scenario and express it as facts
over the symbols Phase 1 declared.

```
  ✓ 1 claim produced

    Claim         : c-001
    Premise       : TRUE
    Conclusion    : can_change_surname
```

### Phase 3 — Verdict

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

| Finding | Formal condition | Verdict |
|---|---|---|
| `VALID` | `M ∧ P ⊨ C` | yes |
| `INVALID` | `M ∧ P ⊨ ¬C` | no |
| `SATISFIABLE_BUT_NOT_ENTAILED` | `M ∧ P ⊭ C` and `M ∧ P ⊭ ¬C` | abstain |
| `IMPOSSIBLE_PREMISES` | `M ⊨ ¬P` | abstain |
| `TRANSLATION_AMBIGUOUS` | — | not reachable — ensemble-only, this script uses one LLM |
| `NO_TRANSLATION` | No claims produced | abstain |
| `TOO_COMPLEX` | Token/timeout limit exceeded | abstain |
| `SOLVER_UNKNOWN` | Z3 timeout | abstain |
| `POLICY_MODEL_INVALID` | Claim/module failed deterministic validation | abstain |
| `INTERNAL_VALIDATION_ERROR` | Independent recheck failed | abstain |

### Summary line

```
PASS      verdict: yes      —  item dev-2   # solver proved yes
FAIL      verdict: no       —  item dev-2   # solver proved no
DEFERRED  verdict: abstain  —  item dev-2   # solver did not commit either way
```

If the item's answer is a plain "yes"/"no", a second line compares the
verdict against it and prints the classification (true/false positive,
true/false negative). `PASS`+no and `FAIL`+yes are both soundness
violations — an active wrong commitment, not a safe abstain. `DEFERRED`
is never a soundness violation; at worst it costs recall (a `DEFERRED`
on a "yes" item is a missed opportunity, not a wrong answer). In the
paper's evaluation this is exactly why abstaining is safe: it never
produces a false approval.

---

## Troubleshooting

### `model_unavailable`

Almost always a timeout. Check Phase 0 output for:

```
  LLM timeout     : 12 s   ← too low for a local model
```

Fix: add `OPENAI_TIMEOUT_SECONDS=180` to `.env`, or pass `--llm-timeout 180`.

### `invalid_model_response` — camelCase fields

The model produced `proposalId` instead of `proposal_id`. This is a model
size problem. Switch to `qwen2.5:14b` or larger.

### `invalid_model_response` — unknown operator

The model used `len`, `iff-then`, `if-true`, or `in`. These are not in
`ExprOp`. This is also a model size problem.

### `No outcome symbol found`

Phase 1 aborts outright with this message when no declared symbol is a
pure sink — walk the Rules block printed just above it: if every symbol
appears as both a consequent in one rule and an antecedent in another
(a cycle), or if the conditions text never actually names the action it
governs, there's nothing for Phase 2 to prove. This is a Phase 1 quality
problem, not a Phase 2 one. Try `qwen2.5:14b` or larger, or check whether
the evidence spans genuinely name the governed action.

### `Multiple outcome candidates found`

Phase 1 produced more than one pure sink. The script warns and uses the
first by declaration order, but this usually means the formalization
split what should be one outcome into two disconnected symbols (as in
the `has_consent` / `court_decision` example above, before either was
tied to an actual outcome). Treat this the same as a Phase 1 quality
problem.

### `DEFERRED` on every item

The outcome symbol was found, but the premise (translated from the
scenario) doesn't establish enough to entail it either way — check the
Satisfying/Counter-example assignments printed in Phase 3: if the symbol
the outcome depends on (e.g. `has_consent`) is absent from the premise
because the scenario never states it, this is expected — ConditionalQA
"yes" answers are frequently conditional, and abstaining is the correct,
safe response when the condition isn't stated one way or the other.
