# arc_bench.py — Design Specification

Version: v20  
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
POLICY TEXT ──► Phase 1 (Formalize) ──► PolicyModule
 (full document by default;                  │
  oracle spans only if opted in)             │  outcome sinks found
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
premise translation. The governed action/status family must be source-backed by
the PolicyModule rule graph; the question may select the declared modal sibling
of that same family for its speech act. It may not introduce a new action family.

### Progressive initial translation

The initial pass is intentionally lighter than refinement. Phase 1 remains
question-blind and covers the full policy, but its CAR prompt emphasizes direct
source-faithful extraction rather than an exhaustive catalogue of edge-case
reasoning instructions. Difficult but representable rules should still be
encoded; genuinely unrepresentable policy text is retained as unsupported.

Phase 2 also uses structural, question-blind vocabulary narrowing:

- the scenario compiler sees factual/premise symbols and drops unrelated
  generated modal-closure siblings;
- the question compiler's full candidate list contains only source-backed rule
  outcomes; a compact modal-family map exposes declared `may/must/must_not`
  query IDs for those same actions without duplicating them as full candidates;
- no lexical ranking, question-token retrieval, item ID, or gold-answer signal is
  used to construct either candidate set.

This keeps the first pass simple while preserving the deontic-axiom use case
(e.g. a permission question can still target `may_X` when the source directly
states `must_not_X`). Stronger semantic checking belongs in targeted refinement
after verifier evidence localizes the frontier.

**Leakage invariant (v20):** Phase 1 default input is the **full source
document**. Annotator `evidences` are gold spans that already locate the
answer (oracle retrieval). They are used only with `--evidence-source
oracle-spans`, which stamps every run log with `oracle_evidence: true`.
The harness never silently falls back from an empty document to gold
spans. `--vocab-learn` is refused on `--split dev` unless
`--allow-eval-vocab-learn` is set.

---

## Inputs

### Required

| Source | Key | Description |
|--------|-----|-------------|
| CLI | `--item` | ConditionalQA item ID, e.g. `dev-2` |
| CLI | `--base` | Path to ConditionalQA `v1_0/` |
| `.env` | `POLICYPROOF_LLM_PROVIDER` | `gemini` \| `ollama` \| `openai` |
| `.env` | `GEMINI_API_KEY` / `GEMINI_MODEL` | Gemini path |
| `.env` | `OLLAMA_MODEL` / `OLLAMA_BASE_URL` | Ollama path |
| `.env` | `OPENAI_API_KEY` / `OPENAI_MODEL` | OpenAI path |

### Optional overrides

| CLI flag | Meaning | Default |
|----------|---------|---------|
| `--model NAME` | Override `GEMINI_MODEL` / `OLLAMA_MODEL` / `OPENAI_MODEL` | from `.env` |
| `--llm-timeout N` | Override timeout (s) | from `.env` |
| `--split dev\|train` | Dataset split | `dev` |
| `--answer-index N` | Multi-answer branch | `0` |
| `--max-chars N` | Max evidence chars (Phase 1) | `10000` |
| `--evidence-source document\|oracle-spans` | Phase 1 policy text | `document` |
| `--solver-timeout-ms N` | Z3 timeout | `3000` |
| `--trace-dir PATH` | Trace root | `bench/traces` |
| `--no-trace` | Disable tracing | off |
| `--formalize-mode monolithic\|car_monolithic\|preprocess` | Phase 1 strategy | `monolithic` |
| `--formalize-repair` | LLM validate/repair after Phase 1 | off |
| `--vocab PATH` | `policy_vocab.json` location | auto-search |
| `--vocab-embed` | Optional embedding link for novel labels | off |
| `--vocab-learn` | Append this run’s labels into vocab file | off (blocked on `dev`) |
| `--allow-eval-vocab-learn` | Permit `--vocab-learn` on `--split dev` | off |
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

`_check_env()` requires `POLICYPROOF_LLM_PROVIDER` in `{gemini, ollama, openai}`
(not `disabled`). Gemini also requires `GEMINI_API_KEY` or `GOOGLE_API_KEY`.

---

## Pipeline

### Phase 0 — Load item

1. Load `{split}.json` and `documents.json` from `--base`.
2. Select item `--item` and answer branch `--answer-index`.
3. Print scenario, question, LLM config. Gold answer and annotator conditions
   are **held out** until scoring (operator sees them only on the verdict line).
4. Warn on weak model name patterns (coder / very small).

Gold answer is never passed to later phases. `_raw_call` hard-fails
(`BenchmarkLeakError`) if a payload contains `answers` / `gold` /
`ground_truth` or a cross-phase field (question in formalize, scenario in
the question compiler, etc.).

---

### Phase 1 — Formalize evidence → PolicyModule

**Input (default `--evidence-source document`):** the source document
truncated to `--max-chars`.

**Input (`--evidence-source oracle-spans`):** ConditionalQA `evidences`
(annotator spans that support the answer). Tagged `oracle_evidence=true`.
If the item has no spans, fall back to the document and tag
`oracle_evidence=false`. An empty **document** never falls back to spans.

**Withheld:** question, gold answer, scenario.

**Why the default is the full document:** Spans are ~200–500 chars and
name the relevant provisions — they leak the retrieval problem. Full
documents introduce unrelated rules and bury sinks; that is the actual
ConditionalQA task. Use oracle spans only when you are measuring
formalize+verify *given* gold evidence, and say so in the report.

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

If there is exactly one sink, it is an unambiguous claim candidate. With multiple
sinks, Phase 2b must resolve one asked proposition. It must not silently OR/AND
distinct outcomes: an OR is weaker than "can I X?" and an AND is stronger. An
unresolved multi-sink question is deferred and receives question-local refinement.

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

For structured CAR runs, the manifest additionally records the CAR prompt SHA-256, the generated `AtomListEnvelope` schema SHA-256, total extracted/retained CAR atoms, unsupported CAR atom count/rate, deterministic quantitative-gap count, retained policy unsupported-fragment count, and query-overlapping unsupported-fragment count. Offline Wave-1 manifests also store `external_model` when `--model <id>` is supplied at emit time, separately from prompt/schema fingerprints. When comparing prompt variants, hold the model fixed and compare these fields explicitly; directory names such as `gpt6`/`gpt7` are not evidence that only the prompt changed.

Early `DEFERRED` exits are logged to `experiments/runs.jsonl` before the process exits, so abstentions are not silently omitted from experiment accounting. Pre-verification abstentions do not require a policy hash or HTML report because no validated `PolicyModule` may exist yet.


Each run under `bench/traces/<timestamp>_<item>/` may include:

- Per-call request/response JSON (formalize / atoms / scenario / …)
- `preprocess_car_atoms.json`, `preprocess_vocab.json`
- `preprocess_vocab_learn.json` when `--vocab-learn`

Disable with `--no-trace`.

---

## Known limitations

- **Oracle evidence is opt-in** — `--evidence-source oracle-spans` is
  retrieval leakage; default is the full document. Do not compare oracle
  numbers to full-document ConditionalQA systems.
- **Single LLM, no ensemble** — weaker than paper 3/3 agreement.
- **Full document** — may bury sinks and add unrelated rules; that is
  intended when measuring the real task.
- **Multiple sinks** — structurally identified sink candidates can be ambiguous; unresolved multi-sink cases should abstain rather than silently invent a target.
- **No multi-round solver feedback** — single pass.
- **`--vocab-learn` can memorize errors** — only enable on trusted runs;
  refused on `--split dev` without `--allow-eval-vocab-learn`.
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

### Confusion-matrix logging

For plain yes/no gold answers, committed `PASS`/`FAIL` decisions are persisted with `TP`, `FP`, `TN`, or `FN` in `score_code` and `confusion_matrix`. `DEFERRED` is an abstention, not a negative prediction: it is stored as `score_code="ABSTAIN"` with `confusion_matrix=null`. For non-binary gold, `DEFERRED` is also `ABSTAIN`; a committed Boolean yes/no is `MISMATCH`. The same short code is printed in the item trace, and batch summaries keep abstentions/non-binary comparisons outside the committed binary confusion matrix.
