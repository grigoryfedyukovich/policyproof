# ConditionalQA × PolicyProof — Benchmark Tutorial

Run one QA item from the ARc evaluation dataset through PolicyProof end-to-end
in the terminal (no server, no database).

---

## What one run does

```
ConditionalQA item (e.g. dev-2)
        │
        ├─────────────────────────────────────────────┐
        │                                             │
        ▼                                             ▼
  CONDITIONS / evidence                         SCENARIO text
  (policy IF-clauses)                           (user situation)
        │                                             │
        ▼                                             ▼
Phase 1 ── FORMALIZE                            Phase 2 ── TRANSLATE
        │   LLM: conditions only                        │   LLM: scenario only
        │   No question. No answer.                     │   No question. No answer.
        │   → PolicyModule (symbols + rules)            │   → Premise facts (+ optional
        │                                             │      group membership facts)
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
only at the end for scoring. The *question* text is only used at the very
end of Phase 1 (Phase 2b), to pick which already-discovered outcome
symbol(s) the conclusion should reference — it never reaches Phase 1's
formalization or Phase 2a's premise translation.

---

## Formalize modes

| Flag | What happens |
|------|----------------|
| `--formalize-mode monolithic` | One LLM call on the whole evidence block (default). Full nested `Expr` JSON, including `GroupDecl`/aggregate-symbol guidance for quantified roles. |
| `--formalize-mode preprocess` | Discourse split → per-clause CAR (Condition/Action/Relation) → vocab normalize → compose rules |
| `--formalize-repair` | Optional second LLM pass: original text + JSON → validate/repair |

**Preprocess** reduces per-call reasoning load and keeps discourse (`before`,
`if`, `unless`, `for example`, `except`, `provided that`, `as long as`) in
the tree. The LLM names short English labels; code assigns `symbol_id`s.

**Quantified roles** ("everyone who has parental responsibility", "all
directors", "any joint tenant") are handled the same way in both modes: the
LLM declares a `GroupDecl` for the role plus a plain aggregate Bool symbol,
and the *rule* only ever references the aggregate symbol — never
`forall`/`exists` directly. Rules are compiled once and reused across many
scenarios, but group membership is only known per-scenario, so
`forall`/`exists` may only appear later, in a Phase 2 scenario's premise.

**Necessary vs. sufficient, and why it matters:** `need X before Y` / `Y
only if X` state that X is *necessary* for Y (`¬X → ¬Y`) — not that X is
*sufficient* for Y. The composer deliberately does not also assert `X → Y`
for these connectives; doing so was a real, since-fixed soundness bug (it
let the solver reach `VALID` from a claim the source text never actually
supported). `provided that` / `as long as` are the mirror image — read as
the condition being *sufficient* — and are composed the same as a plain
`if` (`X → Y` only).

---

## Vocabulary (ontology)

There is **no** baked-in ConditionalQA symbol table in code. This applies to
group role/attribute labels exactly the same as plain condition/action
labels — there is no separate domain table for those either.

| Mechanism | Behavior |
|-----------|----------|
| `policy_vocab.json` | Starts **empty**. Only listed labels map to known ids. |
| In-run clustering | Paraphrases in the *same* item can share one id (token Jaccard). |
| Content slug | Unknown label → `has_…` / `may_…` from the words themselves. |
| `--vocab-learn` | After preprocess, **append** this run's labels into the JSON file. |
| `--vocab PATH` | Point at a specific lexicon file. |
| `--vocab-embed` | Optional local embeddings to link novel labels to *existing* concepts. |

**Do not** treat a hand-filled lexicon of one item's phrases as "general
infrastructure." Prefer empty + clustering, or `--vocab-learn` only on runs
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

Avoid coder-tagged and sub-~10B general models. Preprocess mode's CAR atoms
are flatter (short English labels, not nested JSON), which is noticeably
easier for a smaller model than monolithic mode — but a self-contained
`role=root`/`scope` clause (condition + action + relation in one atom) and
monolithic mode's full `Expr`/`GroupDecl` output still need a genuinely
capable instruct model.

Ollama is **not required at all** if you only ever run with `--replay-dir`
(see below) — that mode skips the provider/env check entirely.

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

Replay a prior trace (no live LLM, no `.env`/Ollama needed at all):

```bash
python bench/arc_bench.py \
  --base ./ConditionalQA-master/v1_0 \
  --item dev-2 \
  --formalize-mode preprocess \
  --replay-dir bench/traces/<timestamp>_dev-2
```

`--replay-dir` accepts either a prior `--trace-dir` output directory used
as-is (zero conversion — it's already `NN-<phase>-response.json`), or a
hand-authored flat directory of `<phase>.json` files, one per LLM call this
run needs: `formalize.json` for monolithic mode, or `atom_<job_id>.json`
per preprocess-mode leaf (e.g. `atom_s0_0.json`, `atom_s0_1.0.json`), plus
`scenario.json` and `question.json` for Phase 2. A missing phase is a hard
error — replay never silently falls back to a live call, so a partially
recorded directory fails loudly rather than mixing recorded and live answers.

---

## CLI reference

```
--base PATH                 ConditionalQA v1_0/ directory
--split dev|train           default: dev
--item ID                   required (e.g. dev-2)
--model NAME                override OLLAMA_MODEL
--answer-index N            multi-answer branch (default 0)
--max-chars N                Phase 1 evidence cap (default 10000)
--solver-timeout-ms N        Z3 timeout (default 3000)
--llm-timeout N              override OPENAI_TIMEOUT_SECONDS
--trace-dir PATH             default: bench/traces
--no-trace                   disable traces
--formalize-mode MODE        monolithic | preprocess
--formalize-repair           LLM repair pass after Phase 1
--vocab PATH                 policy_vocab.json
--vocab-embed                embedding link for novel labels
--vocab-learn                grow policy_vocab.json from this run
--replay-dir PATH            replay recorded responses; no LLM/Ollama required
```

---

## Reading the output

### Phase 0

Confirm model, timeout (≥180s for local), and trace dir before waiting.
Under `--replay-dir`, this section instead prints a "REPLAY MODE" banner and
the replay directory path — no model/timeout/provider info, since none of
that is used.

### Phase 1

```
  Source          : evidence spans from item
  Formalize mode  : preprocess
  ✓ PolicyModule: N declaration(s), M rule(s), …
── Declarations ──
── Rules ──
  Outcome candidates: symbol_a, symbol_b, …
```

`── Declarations ──` shows all three declaration kinds — plain symbols,
enums, and groups (`Group  attributes=[...]`) — not just plain symbols.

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
facts (e.g. does not say consent was obtained). If the module declares a
group, a `Group '<id>': N member(s)` or `0 members (explicit empty group)`
line reports whatever `group_instantiations` the scenario compiler emitted.
An `explicit empty group` line for a group the scenario never actually
mentions is a sign the compiler over-committed — it should have omitted
that group's entry entirely.

### Phase 3

```
  Finding         : VALID | INVALID | SATISFIABLE_BUT_NOT_ENTAILED | …
  Verdict         : yes | no | abstain
  Ground truth: … → TRUE POSITIVE | …
```

Abstain is **not** a soundness violation. `VALID` on gold `"no"` is.

---

## Troubleshooting

| Symptom | Likely cause |
|---------|----------------|
| `model_unavailable` / empty response | Timeout too low — raise `OPENAI_TIMEOUT_SECONDS` |
| camelCase / unknown ops (`len`, `iff`) | Model too small or coder variant |
| `No outcome symbol found` | Phase 1 quality / missing action in evidence |
| Always `DEFERRED` | Premise does not fix the condition the rules need — often correct for conditional gold "yes"; check whether the evidence spans actually state the deciding fact before assuming a translation bug |
| A `need…before`/`only if` rule suddenly makes everything `VALID` | Check whether the composer is asserting sufficiency as well as necessity for that connective — it shouldn't be; see "Necessary vs. sufficient" above |
| `POLICY_MODEL_INVALID`, group-related | A claim uses `forall`/`exists` over a group with no matching `GroupInstantiation` in `group_instantiations` — the scenario compiler needs to supply one, or the question doesn't actually need that group |
| Vocab "cheating" concerns | Keep `policy_vocab.json` empty; avoid learning from failed runs; never reintroduce hardcoded keyword→symbol maps (or hardcoded regex fallbacks) in code — that includes group role/attribute labels |
| `--replay-dir` exits with "no response for phase ..." | The directory is missing a `<phase>.json` (or `NN-<phase>-response.json`) this run needs — replay never falls back to a live call; check the "available" list in the error against what this run actually calls |

---

## File layout

```
policyproof/
  .env
  bench/
    arc_bench.py
    nl2logic_preprocessor.py
    policy_vocab.json          # optional; default empty concepts
    BENCH_SPEC.md
    BENCH_TUTORIAL.md
    BENCH_DESIGN.svg
    traces/                    # gitignored
  ConditionalQA-master/v1_0/
```

---

## Design docs

- **BENCH_SPEC.md** — full phase contracts, findings, vocab rules
- **BENCH_DESIGN.svg** — visual pipeline (conditions ∥ scenario → Z3 → verdict vs held-out answer)
