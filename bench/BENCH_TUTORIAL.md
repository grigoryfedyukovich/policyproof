# ConditionalQA × PolicyProof — Benchmark Tutorial

Run one QA item from the ARc evaluation dataset through PolicyProof end-to-end
through the terminal bench runner. The harness does not require a server or database.

---

## What one run does

```
ConditionalQA item (e.g. dev-2)
        │
        ├─────────────────────────────────────────────┐
        │                                             │
        ▼                                             ▼
  CONDITIONS / evidence                         SCENARIO text
  (full source document by default;             (user situation)
   oracle annotator spans only if opted in)
        │                                             │
        ▼                                             ▼
Phase 1 ── FORMALIZE                            Phase 2 ── TRANSLATE
        │   LLM: conditions only                        │   LLM: scenario only
        │   No question. No answer.                     │   No question. No answer.
        │   → PolicyModule (symbols + rules)            │   → Premise facts
        │                                             │
        │   Outcome sinks: structural graph walk      │
        │   (consequents minus antecedents)             │
        │                                             │
        └──────────────────┬──────────────────────────┘
                           ▼
                  Phase 3 ── VERIFY (Z3)
                           M ∧ Premise ⊨ Outcome ?
                           → Finding → Verdict
                           yes / no / abstain
                           │
                           ▼  (outside PolicyProof)
                  Compare to held-out ANSWER in the dataset
```

Diagram: `BENCH_DESIGN.svg`.

**Key invariant:** the dataset answer never enters the pipeline. It is used
only at the end for scoring.

**Leakage:** Phase 1 defaults to the **full source document**. Annotator
`evidences` are gold spans (oracle retrieval). Restore them only with
`--evidence-source oracle-spans`; every such run is tagged
`oracle_evidence=true`. `--vocab-learn` is blocked on the dev split
unless you pass `--allow-eval-vocab-learn`.

---

## Formalize modes

| Flag | What happens |
|------|----------------|
| `--formalize-mode monolithic` | One LLM call on the whole evidence block, freeform PolicyDSL (default) |
| `--formalize-mode car_monolithic` | One LLM call on the whole evidence block, but for self-contained CAR atoms → deterministic compose (same guarantees as preprocess, same call count as monolithic) |
| `--formalize-mode preprocess` | Discourse split → per-clause CAR (Condition/Action/Relation) → vocab normalize → compose rules |
| `--formalize-repair` | Optional second LLM pass: original text + JSON → validate/repair |

**Preprocess** reduces per-call reasoning load and keeps discourse (`before`,
`if`, `unless`, `for example`) in the tree. The LLM names short English
labels; code assigns `symbol_id`s.

---

## Vocabulary (ontology)

There is **no** baked-in ConditionalQA symbol table in code.

| Mechanism | Behavior |
|-----------|----------|
| `policy_vocab.json` | Starts **empty**. Only listed labels map to known ids. |
| In-run clustering | Paraphrases in the *same* item can share one id (token Jaccard). |
| Content slug | Unknown label → `has_…` / `may_…` from the words themselves. |
| `--vocab-learn` | After preprocess, **append** this run’s labels into the JSON file. **Blocked on `--split dev`** unless `--allow-eval-vocab-learn`. |
| `--vocab PATH` | Point at a specific lexicon file. |
| `--vocab-embed` | Optional local embeddings to link novel labels to *existing* concepts. |

**Do not** treat a hand-filled lexicon of one item’s phrases as “general
infrastructure.” Prefer empty + clustering, or `--vocab-learn` only on runs
you trust.

---

## Prerequisites

### Python

Python **3.12+**.

```bash
cd policyproof
pip install -e ".[llm]"
```

### Ollama

```bash
ollama serve
ollama pull qwen2.5:14b
```

| Model | Notes |
|-------|--------|
| `qwen2.5:14b` | Practical minimum for this schema |
| `qwen2.5:32b` | Stronger, more VRAM |

Avoid coder-tagged and sub-~10B general models for nested DSL JSON.

### Dataset

```bash
# v1_0/{dev,train,documents}.json under --base
```

### `.env` (repo root)

```env
POLICYPROOF_LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:14b
OLLAMA_BASE_URL=http://localhost:11434/v1
OPENAI_API_MODE=chat_completions
OPENAI_TIMEOUT_SECONDS=180
OPENAI_MAX_ATTEMPTS=1
POLICYPROOF_LLM_CACHE_ENABLED=false
```

---

## First run

```bash
# from policyproof/
python bench/arc_bench.py \
  --base ./ConditionalQA-master/v1_0 \
  --item dev-2
```

Preprocess + optional learn:

```bash
python bench/arc_bench.py \
  --base ./ConditionalQA-master/v1_0 \
  --item dev-2 \
  --formalize-mode preprocess \
  --vocab-learn
```

Replay a prior trace (no live LLM):

```bash
python bench/arc_bench.py \
  --base ./ConditionalQA-master/v1_0 \
  --item dev-2 \
  --formalize-mode preprocess \
  --replay-dir bench/traces/<timestamp>_dev-2
```

---

## CLI reference

```
--base PATH                 ConditionalQA v1_0/ directory
--split dev|train           default: dev
--item ID                   required (e.g. dev-2)
--model NAME                override GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL
--answer-index N            multi-answer branch (default 0)
--max-chars N               Phase 1 evidence cap (default 10000)
--evidence-source SRC       document (default) | oracle-spans
--solver-timeout-ms N       Z3 timeout (default 3000)
--llm-timeout N             override OPENAI_TIMEOUT_SECONDS
--trace-dir PATH            default: bench/traces
--no-trace                  disable traces
--formalize-mode MODE       monolithic | car_monolithic | preprocess
--formalize-repair          LLM repair pass after Phase 1
--vocab PATH                policy_vocab.json
--vocab-embed               embedding link for novel labels
--vocab-learn               grow policy_vocab.json from this run
--allow-eval-vocab-learn    permit --vocab-learn on --split dev
--replay-dir PATH           replay recorded responses
```

---

## Reading the output

### Phase 0

Confirm model, timeout (≥180s for local), and trace directory before the run. The harness emits per-call timing, with slow calls highlighted for diagnosis.

### Phase 1

```
  Source          : full source document (no gold spans)
  Oracle evidence : no
  Formalize mode  : preprocess
  ✓ PolicyModule: N declaration(s), M rule(s), …
── Declarations ──
── Rules ──
```

Preprocess may log:

```
  skip LLM [s0_1.0] role=general (elaboration/list head)
  Vocab normalize: K label(s) → symbol_id  (ontology=… novel=… merge=…)
  Vocab learn: +L label(s), +C concept(s) → path/to/policy_vocab.json
```

**No outcome symbol found** — Phase 1 never produced a pure sink (rules
cycle or text never names a governed action). Fix formalization quality,
not Phase 2.

### Phase 2

Scenario only → premise. Intent/identity often land in `unsupported_fragments`;
empty or `TRUE` premise is common when the scenario does not assert policy
facts (e.g. does not say consent was obtained).

### Phase 3

```
  Finding         : VALID | INVALID | SATISFIABLE_BUT_NOT_ENTAILED | …
  Verdict         : yes | no | abstain
  Ground truth: … → TRUE POSITIVE | …
```

Abstain is **not** a soundness violation. `VALID` on gold `"no"` is.

### Offline artifacts

A completed Phase-3 run writes these artifacts:

```
Report          : bench/traces/<timestamp>_dev-2/report.html
Policy hash     : <module_semantic_hash>
Experiment log  : experiments/runs.jsonl
```

Early `DEFERRED` exits (for example, failed formalization or an unmatched
question target) are still recorded in `experiments/runs.jsonl`, but they do not
pretend to have a policy hash or solver report when Phase 3 was never reached.

| Artifact | Location | What it's for |
|----------|----------|----------------|
| `report.html` | `<trace_dir>/report.html` | Single-file HTML: verdict vs. gold, composed rules, premise/conclusion, collapsible raw LLM traces |
| `policy_<hash>.json` | `experiments/policies/` | Content-addressed dump of the `PolicyModule`, keyed by `module_semantic_hash` |
| `runs.jsonl` | `experiments/runs.jsonl` | One appended JSON record per run, including early `DEFERRED` exits and LLM timing metadata |

Artifact generation is best-effort — a failure here is logged as a warning
and does not change the verdict or fail the run. See `bench/report.py` and
`bench/experiment_store.py`.

---

## Troubleshooting

| Symptom | Likely cause |
|---------|----------------|
| `model_unavailable` / empty response | Timeout too low — raise `OPENAI_TIMEOUT_SECONDS` |
| camelCase / unknown ops (`len`, `iff`) | Model too small or coder variant |
| `No outcome symbol found` | Phase 1 quality / missing action in evidence |
| Always `DEFERRED` | Premise does not fix the condition the rules need — often correct for conditional gold “yes” |
| Vocab “cheating” concerns | Keep `policy_vocab.json` empty; avoid learning from failed runs; never reintroduce hardcoded keyword→symbol maps in code |

---

## File layout

```
policyproof/
  .env
  backend/
    app/
      policy_builder/
        discourse.py            # NL discourse-structure preprocessor
        relation_rules.py       # relation classification + rule construction
  bench/
    arc_bench.py
    batch_run.py                # crash-resilient multi-item batch runner
    report.py                   # single-file HTML report writer
    experiment_store.py         # content-addressed policy dumps + run log
    nl2logic_preprocessor.py    # thin compat shim → app.policy_builder.discourse
    policy_vocab.json          # optional; default empty concepts
    BENCH_SPEC.md
    BENCH_TUTORIAL.md
    BENCH_DESIGN.svg
    traces/                    # gitignored
  experiments/                 # gitignored — policies/ + runs.jsonl
  ConditionalQA-master/v1_0/
```

---

## Design docs

- **BENCH_SPEC.md** — phase contracts, findings, vocabulary rules, run accounting  
- **BENCH_DESIGN.svg** — visual pipeline (conditions ∥ scenario → Z3 → verdict vs held-out answer)
