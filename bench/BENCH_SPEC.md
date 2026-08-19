# arc_bench.py — Design Specification

Version: v19  
Script: `bench/arc_bench.py`  
Scope: single-item terminal experiment runner, no server, no database.

---

## Purpose

Run one ConditionalQA item end-to-end through a verification pipeline that
reasons from **policy conditions** and **scenario facts** to a verdict, then
compares that verdict against the **held-out** ground-truth answer. No server,
no database, no ensemble.

This is a research harness, not a production endpoint. It deliberately
auto-accepts Phase 1 output (lint warnings are printed, not fatal) and uses a
single LLM with no ensemble redundancy — the opposite of the ARc paper’s
production configuration (three LLMs, 3/3 agreement).

---

## The Core Evaluation Idea

The held-out answer (`"yes"` / `"no"`) is **never sent into the pipeline**.
The system reasons independently:

```
CONDITIONS text ──► Phase 1 (Formalize) ──► PolicyModule
     (evidence / IF-clauses)                      │
                                                  │  outcome sinks found
                                                  │  structurally (no LLM)
SCENARIO text ───► Phase 2 (Translate) ──► Premise facts
     (user situation only)                        │
                                                  ▼
                                          Phase 3 (Verify / Z3)
                                          M ∧ P ⊨ outcome ?
                                                  │
                                               Verdict
                                            yes / no / abstain
                                                  │
                                    compare against held-out ANSWER
                                       (outside the pipeline)
```

See also `BENCH_DESIGN.svg` (same flow).

A `VALID` finding means the solver proved the outcome from the premises and
the policy rules alone. That is the system’s independent “yes.” Matching the
ground truth is success; `VALID` when the truth is `"no"` is a **false
positive** (soundness violation).

**Invariant:** question text and gold answer do not enter formalization or
premise translation. The governed outcome is taken from the PolicyModule’s
rule graph (sink symbols), not from parsing the question.

---

## Inputs

### Required

| Source | Key | Description |
|--------|-----|-------------|
| CLI | `--item` | ConditionalQA item ID, e.g. `dev-2` |
| CLI | `--base` | Path to ConditionalQA `v1_0/` |
| `.env` | `POLICYPROOF_LLM_PROVIDER` | Must be `ollama` |
| `.env` | `OLLAMA_MODEL` | e.g. `qwen2.5:14b` |
| `.env` | `OLLAMA_BASE_URL` | Ollama OpenAI-compat URL |

### Optional overrides

| CLI flag | Meaning | Default |
|----------|---------|---------|
| `--model NAME` | Override `OLLAMA_MODEL` | from `.env` |
| `--llm-timeout N` | Override timeout (s) | from `.env` |
| `--split dev\|train` | Dataset split | `dev` |
| `--answer-index N` | Multi-answer branch | `0` |
| `--max-chars N` | Max evidence chars (Phase 1) | `10000` |
| `--solver-timeout-ms N` | Z3 timeout | `3000` |
| `--trace-dir PATH` | Trace root | `bench/traces` |
| `--no-trace` | Disable tracing | off |
| `--formalize-mode monolithic\|car_monolithic\|preprocess` | Phase 1 strategy | `monolithic` |
| `--formalize-repair` | LLM validate/repair after Phase 1 | off |
| `--vocab PATH` | `policy_vocab.json` location | auto-search |
| `--vocab-embed` | Optional embedding link for novel labels | off |
| `--vocab-learn` | Append this run’s labels into vocab file | off |
| `--replay-dir PATH` | Replay recorded LLM responses | off |

---

## Configuration loading

`.env` is loaded before `argparse` (stdlib parser, no `python-dotenv`):

```
real environment variables   (highest)
        ↓
.env (repo root)
        ↓
CLI --model / --llm-timeout
        ↓
script defaults              (lowest)
```

`_check_env()` requires `POLICYPROOF_LLM_PROVIDER=ollama` (not `openai` /
`disabled`).

---

## Pipeline

### Phase 0 — Load item

1. Load `{split}.json` and `documents.json` from `--base`.
2. Select item `--item` and answer branch `--answer-index`.
3. Print scenario, question, gold answer, conditions, evidence spans, LLM config.
4. Warn on weak model name patterns (coder / very small).

Gold answer is printed for the operator only; it is not passed to later phases.

---

### Phase 1 — Formalize evidence → PolicyModule

**Input:** ConditionalQA `evidences` (annotator spans that support the answer).
If empty, fall back to the source document truncated to `--max-chars`.

**Withheld:** question, gold answer, scenario.

**Why spans, not the full document:** Spans are ~200–500 chars and name the
relevant provisions. Full documents introduce unrelated rules and bury sinks.

#### Formalize modes (`--formalize-mode`)

| Mode | Behavior |
|------|----------|
| `monolithic` | One LLM call on the whole evidence block → freeform PolicyDSL, using the prompt's explicit rule guidance for necessity vs. sufficiency |
| `car_monolithic` | One LLM call on the whole evidence block, but asking for a LIST of self-contained CAR atoms (condition/action/relation) instead of freeform PolicyDSL → `app.policy_builder.relation_rules.compose_envelope_from_atoms`. Same call-count as `monolithic`, same deterministic necessity-vs-sufficiency compilation as `preprocess` — the atom must state its own relation since there's no discourse tree to supply it. Shares `CAR_LIST_PROMPT` / `AtomListEnvelope` with production's `PolicyUnitFormalizationService.propose_via_car_monolithic`. |
| `preprocess` | Split discourse tree → per-clause CAR atoms → vocab normalize → deterministic compose |

**Preprocess pipeline (detail):**

1. `app.policy_builder.discourse` (imported via the `bench/nl2logic_preprocessor.py`
   compat shim): sentence split + discourse patterns (`need…before`, `if`,
   `unless`, `for example`, …) → trees / atomic jobs with `role` and
   `discourse`.
2. **CAR atoms (LLM):** each leaf emits Condition / Action / Relation English
   labels only — no `symbol_id`, no nested `Expr` rules.
3. **Vocabulary normalization (deterministic):**
   - Map labels via `policy_vocab.json` if present (exact / soft on *listed*
     labels only).
   - Else content slug (`has_…` / `may_…` from the words themselves).
   - In-batch Jaccard clustering merges paraphrases *within this run*.
   - **No hardcoded domain keywords** (no global `surname→may_change_surname`
     rules in code). Empty vocab is the default; that avoids test-item leakage.
4. **Compose:** tree relations + CAR → `implies` rules, via
   `app.policy_builder.relation_rules.compose_envelope_from_trees`
   (shared with production, not bench-only). Necessity and sufficiency are
   kept strictly separate — merging them was a soundness bug we've since
   fixed, not a design choice:
   - **necessary** (`need…before` / `only if`): necessity-only, `¬A→¬B`.
     Does *not* also assert `A→B` — the text never claimed A alone is
     enough, only that A is required.
   - **enables** (plain `if` / `because` / `provided that` / `as long as`):
     sufficiency-only, `A→B`.
5. Optional `--formalize-repair`: paragraph + composed JSON → LLM validate/repair.

**Optional `--vocab-learn`:** after a successful preprocess run, append this
run’s `(label → symbol_id)` pairs into `policy_vocab.json` (monotonic: never
deletes). Opt-in so default runs stay reproducible. Treat learned entries as
memory of past runs, not as gold ConditionalQA vocabulary.

**Validation:** `PolicyUnitEnvelope` / `diagnose_policy_unit` → `PolicyModule`.
Lint diagnostics print but do not abort by default.

#### Outcome symbol discovery (structural)

After the PolicyModule is built, **no LLM and no question**:

1. Collect every `symbol_id` appearing as a rule consequent.
2. Drop any symbol that also appears in a guard or antecedent.
3. Remaining **sinks** are governed outcomes.

If there is exactly one sink, it is the claim conclusion. Multiple sinks may
be combined (e.g. disjunction of alternative paths) or the first kept with a
warning — implementation choice should stay explicit in logs.

This is the engineering payoff of typed rules (`guard` / assertion with
`implies`) over flat SMT strings.

**Output:** `PolicyModule` with ≥1 declaration and ≥1 rule, or a safe `DEFERRED`/abort path.

---

### Phase 2 — Translate scenario → Premise

**Input:** scenario text only.

**Withheld:** question, gold answer, raw conditions (already formalized).

**Job:** express the user’s situation as assignments / facts over the
PolicyModule vocabulary (`premise` Expr). Do not assert outcome sinks from
mere intent (“I want to change the name” ≠ `may_change_…`).

**LLM:** raw chat completions (no giant `output_schema` injection).

**Output:** premise Expr (+ optional `unsupported_fragments`), or abort.

---

### Phase 3 — Verify → Finding → Verdict

**Input:** PolicyModule (Phase 1), premise (Phase 2), conclusion = structural
outcome sink(s).

**Solver:** `verify_claim` / Z3 — no LLM.

| Finding | Meaning |
|---------|---------|
| `VALID` | `M ∧ P ⊨ C` |
| `INVALID` | `M ∧ P ⊨ ¬C` |
| `SATISFIABLE_BUT_NOT_ENTAILED` | consistent but unproven |
| `IMPOSSIBLE_PREMISES` | `M ⊨ ¬P` |
| `NO_TRANSLATION` | no usable premise/claim |
| `SOLVER_UNKNOWN` / `TOO_COMPLEX` | timeout / size |
| `POLICY_MODEL_INVALID` | undeclared symbols / bad module |
| `INTERNAL_VALIDATION_ERROR` | internal consistency failure |

**Verdict:**

| Finding | Verdict |
|---------|---------|
| `VALID` | yes |
| `INVALID` | no |
| anything else | abstain |

Then compare to held-out gold **outside** PolicyProof:

| Verdict | Gold | Classification |
|---------|------|----------------|
| yes | yes | True positive |
| yes | no | **False positive** (soundness) |
| no | no | True negative |
| no | yes | **False negative** (active wrong commitment) |
| abstain | yes | Missed recall (not a soundness hit) |
| abstain | no | True negative (safe) |

---

## Vocabulary & ontology

| Artifact | Role |
|----------|------|
| `policy_vocab.json` | Optional lexicon: `concepts` with `role`, `display`, `labels` |
| Default file | **Empty** `concepts: {}` — no ConditionalQA-specific seeds |
| In-run clustering | Merges paraphrases among atoms of the **same** item |
| `--vocab-learn` | Persists labels from a run into the JSON file |
| `--vocab-embed` | Optional MiniLM link of *novel* labels to existing concepts only |

**Design rule:** code must not contain item-specific keyword → symbol tables
(e.g. forcing every “court”+“apply” phrase to one gold id). Generalization is
measured without that leakage; learning is explicit and opt-in.

---

## Tracing and run accounting

Every LLM call records elapsed wall-clock time in the run trace. Calls over the configured slow-call threshold are marked for inspection. The harness also records aggregate LLM call count, total LLM time, and slowest-call time in the run manifest.

Early `DEFERRED` exits are logged to `experiments/runs.jsonl` before the process exits, so abstentions are not silently omitted from experiment accounting. Pre-verification abstentions do not require a policy hash or HTML report because no validated `PolicyModule` may exist yet.


Each run under `bench/traces/<timestamp>_<item>/` may include:

- Per-call request/response JSON (formalize / atoms / scenario / …)
- `preprocess_car_atoms.json`, `preprocess_vocab.json`
- `preprocess_vocab_learn.json` when `--vocab-learn`

Disable with `--no-trace`.

---

## Known limitations

- **Single LLM, no ensemble** — weaker than paper 3/3 agreement.
- **Evidence spans only** — may miss context if annotations are sparse.
- **Multiple sinks** — structurally identified sink candidates can be ambiguous; unresolved multi-sink cases should abstain rather than silently invent a target.
- **No multi-round solver feedback** — single pass.
- **`--vocab-learn` can memorize errors** — only enable on trusted runs.
- **Model sensitivity** — prefer ≥14B non-coder instruct models for nested DSL.

---

## Related files

| File | Role |
|------|------|
| `bench/arc_bench.py` | Runner |
| `bench/nl2logic_preprocessor.py` | Compat shim → `app.policy_builder.discourse` |
| `backend/app/policy_builder/discourse.py` | Discourse split (shared with production) |
| `backend/app/policy_builder/relation_rules.py` | Relation classification + rule construction (shared with production) |
| `bench/policy_vocab.json` | Optional / learned lexicon |
| `BENCH_TUTORIAL.md` | Operator guide |
| `BENCH_DESIGN.svg` | Pipeline diagram |


---

## Local artifacts

The retained bench has two local artifact helpers:

### `bench/report.py`

`generate_html_report(...)` writes `report.html` next to the run traces. The current
report contains run metadata, gold comparison, source evidence, composed rules, the
scenario, premise, conclusion, optional extra JSON, and collapsible raw trace files.
It is deliberately self-contained HTML and does not require a server. Solver witnesses
or unsat-core details are included only when the caller passes them through the optional
`extra` payload; they are not a separate renderer contract.

A report is a **Phase-3/completed-run artifact**. Early `DEFERRED` exits may have no
report because there may be no validated policy, premise, or conclusion to render.

### `bench/experiment_store.py`

`LocalExperimentStore` stores:

- `experiments/policies/policy_<semantic_hash>.json` — content-addressed policy dumps;
- `experiments/runs.jsonl` — append-only run manifests.

The run logger is intentionally filesystem-only; no database driver is required. Early
`DEFERRED` exits use the same manifest path so benchmark accounting does not lose
abstentions that terminate before Phase 3.

### Replay stability

`--replay-dir` reuses the existing per-call trace files. New report/store fields may add
metadata, but replay must not rename or reinterpret the existing raw request/response
trace filenames without an intentional benchmark-spec revision.
