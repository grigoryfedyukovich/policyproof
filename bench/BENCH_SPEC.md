# arc_bench.py — Design Specification

Version: v18  
Script: `bench/arc_bench.py`  
Scope: single-item terminal experiment runner, no server, no database.

---

## Purpose

Run one ConditionalQA item end-to-end through the PolicyProof verification
pipeline using a local Ollama model. Produces terminal output and trace
files that show exactly what each phase sent to the LLM and received back,
before any parsing or validation.

This is a research harness, not a production endpoint. It deliberately
auto-accepts Phase 1 output (lint warnings are printed, not fatal) and uses
a single LLM with no ensemble redundancy — the opposite of the ARc paper's
production configuration, which uses three LLMs and requires 3/3 agreement.

---

## Inputs

### Required

| Source | Key | Description |
|---|---|---|
| CLI | `--item` | ConditionalQA item ID, e.g. `dev-2` |
| CLI | `--base` | Path to `ConditionalQA-master/v1_0/` |
| `.env` | `POLICYPROOF_LLM_PROVIDER` | Must be `ollama` |
| `.env` | `OLLAMA_MODEL` | Ollama model tag, e.g. `qwen2.5:14b` |
| `.env` | `OLLAMA_BASE_URL` | Ollama server URL |

### Optional overrides

| CLI flag | Overrides | Default |
|---|---|---|
| `--model NAME` | `OLLAMA_MODEL` | from `.env` |
| `--llm-timeout N` | `OPENAI_TIMEOUT_SECONDS` | from `.env` |
| `--split dev\|train` | — | `dev` |
| `--answer-index N` | — | `0` |
| `--max-chars N` | — | `10000` |
| `--solver-timeout-ms N` | — | `3000` |
| `--trace-dir PATH` | — | `bench/traces` |
| `--no-trace` | — | tracing on |

---

## Configuration loading

`.env` is loaded before `argparse` runs, using a pure stdlib parser
(no `python-dotenv`). Loading order and precedence:

```
real environment variables   (highest priority)
        ↓
.env file (repo root)
        ↓
CLI flags --model / --llm-timeout   (write directly into os.environ after load)
        ↓
script defaults              (lowest priority)
```

The script calls `_check_env()` immediately after loading. It exits with a
copy-paste fix if `POLICYPROOF_LLM_PROVIDER` is missing, set to `disabled`,
or set to `openai`. The script **only** supports `ollama`.

---

## Pipeline

### Phase 0 — Load and print item

1. Load `{split}.json` and `documents.json` from `--base`.
2. Find item by `--item` ID; select answer branch `--answer-index`.
3. Print: scenario, question, answer text, conditions (`IF:` lines),
   evidence spans, and the resolved LLM config block.
4. Warn if the model name matches weak patterns (coder variants, sub-10B
   size hints in the name).

**Output contract:** always succeeds or exits with a clear error message.

---

### Phase 1 — Formalize evidence spans → PolicyModule

**Input:** the `evidences` list from the ConditionalQA item. If `evidences`
is empty, falls back to the full source document truncated to `--max-chars`.

**Why evidence spans, not the full document:** Evidence spans are the
annotator-identified excerpts that directly support the answer. They are
~200–500 chars vs. 5,000+ chars for the full document, contain the exact
policy text the question is about, and avoid the model producing rules for
unrelated sections.

**LLM call:** raw `client.chat.completions.create()` — bypasses
`PolicyUnitFormalizationService` entirely to prevent `output_schema`
injection. `output_schema` is an 8,000-char Pydantic JSON schema appended
to the user payload by the structured-output provider; it contradicts the
human-readable `BENCH_POLICY_UNIT_PROMPT` and causes small models to
produce invalid JSON.

**System prompt:** `BENCH_POLICY_UNIT_PROMPT` — specifies:
- Top-level envelope structure with exact field names
- All valid `ExprOp` values
- Forbidden operators (`len`, `list`, `in`, `iff-then`, `if-true`, etc.)
- Two concrete worked examples of valid rules
- The correct shape for `unsupported_fragments` items (`"text"` not
  `"fragment"`)

**User payload:** flat JSON with `proposal_id`, `proposer_id`,
`document_id`, `span_ids`, and `text` (the evidence text).

**Normalization (`_normalize_raw()`):** applied to the parsed JSON before
Pydantic validation. Currently patches:
- `unsupported_fragments[*].fragment` → `text` (model uses wrong key)

**Validation:** `PolicyUnitEnvelope.model_validate()`. On failure: prints
the full raw response and a categorised error summary, then aborts.

**Post-processing:** `diagnose_policy_unit()` converts the validated
envelope into a `PolicyModule`. Lint diagnostics are printed but not fatal.

**Output contract:** a `PolicyModule` with at least one declaration and one
rule, or `ABORTED`.

---

### Phase 2 — Translate QA → Claims

**Input:** `scenario + question + plain answer text`. Conditions from the
ConditionalQA item are **deliberately withheld**. The conditions are what
the solver should evaluate — pre-feeding them to the translator would make
Phase 3 trivially correct and meaningless.

**LLM call:** raw `client.chat.completions.create()` — same bypass as
Phase 1. Prevents the 4,500-char `output_schema` for `TranslationEnvelope`
from being injected.

**System prompt:** `BENCH_TRANSLATION_PROMPT` — specifies:
- Top-level envelope structure
- Claim shape including required `source_text` field
- Expr nodes (subset of Phase 1 ops — no arithmetic needed for translation)
- Instruction to use only `symbol_id` values from `policy_vocabulary`
- Instruction NOT to invent new symbol IDs

**User payload:** JSON with `translator_id`, `policy_model_id`,
`policy_semantic_hash`, `text`, and `policy_vocabulary` (the symbol list
extracted from the Phase 1 PolicyModule).

**Normalization (`_normalize_raw()`):** patches:
- `unsupported_fragments[*].fragment` → `text`
- `claims[*].source_text` filled with full QA text if missing

**Validation:** `TranslationEnvelope.model_validate()`. On failure: prints
the full raw response and error, then aborts.

**Output contract:** a list of `Claim` objects, or `ABORTED`.

---

### Phase 3 — Verify claims → Findings

**Input:** the `Claim` list from Phase 2, the `PolicyModule` from Phase 1.

**Solver call:** `verify_claim(claim, policy_module, timeout_ms)` for each
claim. Uses Z3 via the repo's `verifier/verification.py`. No LLM is
involved in this phase.

**Output per claim:**

| Field | Description |
|---|---|
| `finding` | One of the seven finding types (see below) |
| `satisfying` | Variable assignments showing the claim can hold |
| `counter_ex` | Variable assignments showing the claim can fail |
| `relevant_rules` | Rules the solver used to reach the verdict |

**Finding taxonomy:**

| Finding | Formal condition | Printed as |
|---|---|---|
| `VALID` | `M ∧ P ⊨ C` | PASS |
| `INVALID` | `M ∧ P ⊨ ¬C` | FAIL |
| `SATISFIABLE_BUT_NOT_ENTAILED` | `M ∧ P ⊭ C` and `M ∧ P ⊭ ¬C` | DEFERRED |
| `IMPOSSIBLE_PREMISES` | `M ⊨ ¬P` | DEFERRED |
| `NO_TRANSLATION` | No claims produced | DEFERRED |
| `TRANSLATION_AMBIGUOUS` | Not applicable (single-LLM mode) | — |
| `TOO_COMPLEX` | Token/timeout limit exceeded | ABORTED |
| `SOLVER_UNKNOWN` | Z3 timeout | DEFERRED |

**Output contract:** one finding per claim, always.

---

### Summary

```
PASS      N/N claim(s) VALID  —  item <id>   # all claims VALID
DEFERRED  K/N claim(s) VALID  —  item <id>   # some or all non-VALID
ABORTED                       —  item <id>   # Phase 1 or 2 failed
```

---

## Tracing

Every LLM call writes two files to `bench/traces/<timestamp>_<item>/`:

```
01-formalize-request.json    # system prompt + full user payload
01-formalize-response.json   # raw model output before parsing
02-translate-request.json
02-translate-response.json
```

The terminal prints a preview of both (schema fields elided for brevity;
full copies always in the trace files). Tracing is on by default; disable
with `--no-trace`.

---

## Known limitations

**Single LLM, no ensemble.** The ARc paper uses three LLMs and requires
3/3 agreement before issuing a `VALID` verdict. This script uses one LLM
and auto-accepts. A `VALID` finding here is weaker than in the paper.

**Evidence spans as Phase 1 input.** The paper formalizes the full policy
document, then reuses the model across many QA pairs. This script
formalizes only the evidence spans for a single item. The PolicyModule is
not reusable across items.

**Phase 1 quality is the dominant variable.** If the model doesn't declare
the outcome variable the question asks about (e.g. `can_change_surname`),
Phase 2 has no symbol to map the conclusion to, and Phase 3 will always
return `SATISFIABLE_BUT_NOT_ENTAILED` or `NO_TRANSLATION`. This is a model
capability limitation, not a bug.

**`MISSING_PROVENANCE` diagnostics are expected.** The bench prompt does
not instruct the model to attach source provenance to declarations (only to
rules). These warnings are printed but do not affect verification.

**Model size floor is ~14B.** Models below ~10B parameters (including all
coder variants) consistently fail Phase 1 schema validation regardless of
`--max-chars`. The script warns but does not prevent you from trying.

---

## Extension points

**Batch mode.** The script processes one item. To loop over the conditional
subset:
```bash
python bench/extract_conditionalqa.py --filter conditional --split dev \
  | grep "^ID" | awk '{print $3}' \
  | xargs -I{} python bench/arc_bench.py --base ./ConditionalQA-master/v1_0 --item {}
```

**Plugging in a different verifier.** Phase 3 calls `verify_claim()` from
`app.verifier.verification`. Swap that import to route to a different
solver or a mock.

**Improving Phase 1 quality.** The most impactful change is prompt
engineering: instruct the model to identify the **outcome variable** first
(what the policy permits or prohibits), then derive conditions. The current
prompt lets the model choose its own vocabulary, which leads to condition-
to-condition rules instead of condition-to-outcome rules.

**Adding a second LLM pass.** Run Phase 2 twice with different temperatures
or models, then compare claims with `verify_claim()` for semantic
equivalence. This is the first step toward the paper's ensemble approach.
