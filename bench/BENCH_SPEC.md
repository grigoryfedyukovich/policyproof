# arc_bench.py — Design Specification

Version: v18  
Script: `bench/arc_bench.py`  
Scope: single-item terminal experiment runner, no server, no database.

---

## Purpose

Run one ConditionalQA item end-to-end through a verification pipeline
that independently reasons from policy conditions and scenario facts to a
verdict, then compares that verdict against the held-out ground truth
answer. No server, no database, no ensemble.

This is a research harness, not a production endpoint. It deliberately
auto-accepts Phase 1 output (lint warnings are printed, not fatal) and
uses a single LLM with no ensemble redundancy — the opposite of the ARc
paper's production configuration, which uses three LLMs and requires 3/3
agreement.

---

## The Core Evaluation Idea

The held-out answer (`"yes"` / `"no"`) in each ConditionalQA item is
**never sent into the pipeline**. The system reasons independently:

```
CONDITIONS text ──► Phase 1 (Formalize) ──► PolicyModule
                                                  │
SCENARIO text ───► Phase 2 (Translate) ──► Premise facts
                                                  │
                                          Phase 3 (Verify)
                                                  │
                                               Verdict
                                                  │
                                    compare against held-out ANSWER
                                       (outside the pipeline)
```

A `VALID` verdict means the solver proved the outcome from the premises
and the policy rules alone. That is the system's independent "yes." If it
matches the ground truth, the item is a success. If the system says
`VALID` when the ground truth is `"no"`, that is a false positive — the
metric the ARc paper calls soundness.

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
copy-paste fix if `POLICYPROOF_LLM_PROVIDER` is missing, set to
`disabled`, or set to `openai`. The script **only** supports `ollama`.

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

### Phase 1 — Formalize conditions → PolicyModule

**Input:** the `evidences` list from the ConditionalQA item. These are
the annotator-identified source spans that directly support the answer —
the raw policy conditions text. If `evidences` is empty, falls back to
the full source document truncated to `--max-chars`.

**Why evidence spans, not the full document:** Evidence spans are ~200–
500 chars vs. 5,000+ chars for the full document. They contain exactly
the policy provisions the question is about. Sending the full document
causes the model to produce rules about unrelated sections, and the
outcome symbol gets lost in noise.

**Why no question, no answer:** Phase 1 formalizes the policy, not the
query. The question and answer are deliberately withheld. This keeps the
PolicyModule a pure representation of the policy rules, independent of
any particular query.

**LLM call:** raw `client.chat.completions.create()` — bypasses
`PolicyUnitFormalizationService` entirely to prevent `output_schema`
injection. `output_schema` is an 8,000-char Pydantic JSON schema appended
to the user payload by the structured-output provider; it contradicts the
human-readable `BENCH_POLICY_UNIT_PROMPT` and causes small models to
produce invalid JSON.

**System prompt:** `BENCH_POLICY_UNIT_PROMPT` — specifies the full
envelope structure, all valid `ExprOp` values, forbidden operators, and
two concrete worked examples of valid rules.

**Normalization (`_normalize_raw()`):** applied to the parsed JSON before
Pydantic validation. Currently patches:
- `unsupported_fragments[*].fragment` → `text` (model uses wrong key)

**Validation:** `PolicyUnitEnvelope.model_validate()`. On failure: prints
the full raw response and a categorised error summary, then aborts.

**Post-processing:** `diagnose_policy_unit()` converts the validated
envelope into a `PolicyModule`. Lint diagnostics are printed but not fatal.

**Outcome symbol discovery:** After the PolicyModule is built, the script
identifies the governed outcome by graph analysis — no LLM call, no
question needed:

1. Walk every rule; collect every `symbol_id` that appears as a rule
   consequent.
2. Drop any symbol that also appears inside a guard or antecedent
   anywhere in the module (those are intermediate inputs feeding
   something else).
3. What remains are **sinks** — symbols nothing else depends on. For a
   correctly formalized `dev-2`, exactly one sink emerges:
   `can_change_surname`.

This is the enabling mechanism of the typed DSL: because every rule has
an explicit `guard` (always-true condition), `antecedent` (input), and
`consequent` (output) as typed AST nodes, the causal direction is
machine-readable without any natural language interpretation.

**Output contract:** a `PolicyModule` with at least one declaration and
one rule, or `ABORTED`.

---

### Phase 2 — Translate scenario → Premise facts

**Input:** `scenario text only`. The question is withheld. The answer is
withheld. The conditions are withheld (they were already formalized in
Phase 1).

**Why scenario only:** Phase 2's job is to express the user's situation
as concrete variable assignments over the PolicyModule vocabulary — the
*premise* side of the entailment check. The question would bias the
translator toward producing a conclusion rather than a premise. The answer
would trivially reveal the verdict.

**The outcome symbol as conclusion:** The sink symbol identified in Phase
1 (`can_change_surname`) is used directly as the claim's conclusion. The
translator does not need to infer what is being asked — it is given the
outcome symbol and only needs to read the scenario for the premise.

**LLM call:** raw `client.chat.completions.create()` — same bypass as
Phase 1. Prevents the 4,500-char `output_schema` for `TranslationEnvelope`
from being injected.

**System prompt:** `BENCH_TRANSLATION_PROMPT` — specifies the envelope
structure, claim shape, Expr nodes, and the instruction to use only
`symbol_id` values from `policy_vocabulary`.

**Normalization (`_normalize_raw()`):** patches:
- `unsupported_fragments[*].fragment` → `text`
- `claims[*].source_text` filled with scenario text if missing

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

| Finding | Formal condition | Meaning |
|---|---|---|
| `VALID` | `M ∧ P ⊨ C` | Policy proves the outcome from the premises |
| `INVALID` | `M ∧ P ⊨ ¬C` | Policy disproves the outcome |
| `SATISFIABLE_BUT_NOT_ENTAILED` | `M ∧ P ⊭ C` and `M ∧ P ⊭ ¬C` | Consistent but not proven — context missing |
| `IMPOSSIBLE_PREMISES` | `M ⊨ ¬P` | Premises contradict the policy |
| `TRANSLATION_AMBIGUOUS` | — | Ensemble disagreement; not reachable in this single-LLM script |
| `NO_TRANSLATION` | No claims produced | Scenario could not be expressed |
| `TOO_COMPLEX` | Token/timeout limit exceeded | Input too large |
| `SOLVER_UNKNOWN` | Z3 timeout | Solver gave up |
| `POLICY_MODEL_INVALID` | Claim/module failed deterministic validation | The premise or conclusion referenced something the module doesn't support (e.g. an undeclared symbol) |
| `INTERNAL_VALIDATION_ERROR` | Independent recheck failed | Internal consistency safeguard tripped; treat as a bug report |

**Output contract:** one finding per claim, always.

---

### Summary and evaluation

The verdict is derived from the single claim's `Finding`: `VALID` → yes,
`INVALID` → no, every other finding → abstain. This distinguishes an
active wrong commitment (`INVALID` when the truth is "yes") from a safe
abstain — the two are not scored the same way, since only an active
commitment is a soundness violation.

```
PASS      verdict: yes  —  item <id>   # solver proved yes
FAIL      verdict: no   —  item <id>   # solver proved no
DEFERRED  verdict: abstain  —  item <id>   # solver did not commit
```

The verdict is then compared against the held-out answer from the
dataset:

| Verdict | Ground truth | Outcome |
|---|---|---|
| PASS (yes) | yes | True positive |
| PASS (yes) | no | **False positive** — soundness violation |
| FAIL (no) | no | True negative |
| FAIL (no) | yes | **False negative** — soundness violation (an active wrong commitment, not a safe abstain) |
| DEFERRED (abstain) | yes | False negative — costs recall, not soundness |
| DEFERRED (abstain) | no | True negative |
| — | anything else | Scoring skipped — ground truth isn't a plain yes/no |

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

## The DSL as enabling mechanism

The typed PolicyDSL — rather than raw SMT-LIB — is what makes outcome
discovery possible without LLM involvement. In SMT-LIB, a rule is a flat
`(assert (=> antecedent consequent))` string. There is no machine-readable
distinction between input and output sides.

In the PolicyDSL, every rule carries an explicit `guard`, `antecedent`,
and `consequent` as typed AST nodes. This means:

- **Causal direction is machine-readable.** A graph traversal over
  `consequent` fields identifies what the policy governs. A traversal
  over `antecedent` fields identifies what it depends on.
- **Sinks are discoverable deterministically.** No LLM call, no
  heuristic — just set subtraction over two lists of symbol IDs.
- **The question is not needed to set up the entailment check.** The
  outcome symbol comes from the policy structure, not from parsing the
  question text.

This is the concrete engineering payoff of representing policy as a typed
AST rather than as free-form logic strings.

---

## Known limitations

**Single LLM, no ensemble.** The ARc paper uses three LLMs and requires
3/3 agreement before issuing a `VALID` verdict. This script uses one LLM
and auto-accepts. A `VALID` finding here is weaker than in the paper.

**Evidence spans as Phase 1 input.** The paper formalizes the full source
document across multiple spans with a composition step. This script uses
only the evidence spans from the item, which are already the relevant
excerpts. This works well for items with good evidence annotations but
may miss context for items with sparse evidence.

**Outcome symbol may not be unique.** If the PolicyModule has multiple
sinks, the script currently uses the first one. A batch runner should
handle this case explicitly.

**No feedback loop.** The paper demonstrates that three rounds of answer
revision using solver feedback drives Valid rate from 9% to 46%. This
script runs a single pass only.

**Model sensitivity.** `qwen2.5:14b` produces correct DSL output on
simple items but inconsistently captures the outcome variable. `qwen2.5:32b`
is substantially more reliable. Results at 14B should be treated as
lower-bound estimates.
