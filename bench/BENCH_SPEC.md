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
single LLM with no ensemble redundancy — the opposite of the ARc paper's
production configuration (three LLMs, 3/3 agreement).

---

## The Core Evaluation Idea

The held-out answer (`"yes"` / `"no"`) is **never sent into the pipeline**.
The system reasons independently:

```
CONDITIONS text ──► Phase 1 (Formalize) ──► PolicyModule
     (evidence / IF-clauses)                      │
                                                  │  outcome sinks found
                                                  │  structurally (no LLM,
                                                  │  no question text)
SCENARIO text ───► Phase 2 (Translate) ──► Premise facts
     (user situation only)                        │  (+ optional group
                                                  │   membership facts)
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
the policy rules alone. That is the system's independent "yes." Matching the
ground truth is success; `VALID` when the truth is `"no"` is a **false
positive** (soundness violation).

**Invariant:** question text and gold answer do not enter formalization or
premise translation. The governed outcome is taken from the PolicyModule's
rule graph (sink symbols), not from parsing the question. The *question*
text only enters at Phase 2b, to decide which discovered sink(s) the
conclusion should reference — it never influences Phase 1 or the Phase 2a
premise.

---

## Inputs

### Required

| Source | Key | Description |
|--------|-----|-------------|
| CLI | `--item` | ConditionalQA item ID, e.g. `dev-2` |
| CLI | `--base` | Path to ConditionalQA `v1_0/` |
| `.env` | `POLICYPROOF_LLM_PROVIDER` | Must be `ollama` — **not required when `--replay-dir` is set** (see below) |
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
| `--formalize-mode monolithic\|preprocess` | Phase 1 strategy | `monolithic` |
| `--formalize-repair` | LLM validate/repair after Phase 1 | off |
| `--vocab PATH` | `policy_vocab.json` location | auto-search |
| `--vocab-embed` | Optional embedding link for novel labels | off |
| `--vocab-learn` | Append this run's labels into vocab file | off |
| `--replay-dir PATH` | Replay recorded LLM responses, no live LLM at all | off |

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
`disabled`) — **except when `--replay-dir` is given**, in which case the
Ollama provider check, `LLMSettings.from_env()`, and the raw client are all
skipped entirely. Replay mode needs no network or `.env` configuration; the
model label shown in the trace is a fixed `"(replayed)"` placeholder rather
than a real model name.

---

## Pipeline

### Phase 0 — Load item

1. Load `{split}.json` and `documents.json` from `--base`.
2. Select item `--item` and answer branch `--answer-index`.
3. Print scenario, question, gold answer, conditions, evidence spans, LLM config.
4. Warn on weak model name patterns (coder / very small).

Gold answer is printed for the operator only; it is not passed to later phases.

---

### Phase 1 — Formalize conditions → PolicyModule

**Input:** ConditionalQA `evidences` (annotator spans that support the answer).
If empty, fall back to the source document truncated to `--max-chars`.
Evidence spans are joined with `"\n"`, in order — not concatenated into one
prose string — so the discourse-splitting logic in preprocess mode sees the
same sentence/paragraph boundaries the dataset annotator drew.

**Withheld:** question, gold answer, scenario.

**Why spans, not the full document:** Spans are ~200–500 chars and name the
relevant provisions. Full documents introduce unrelated rules and bury sinks.

#### Formalize modes (`--formalize-mode`)

| Mode | Behavior |
|------|----------|
| `monolithic` | One LLM call on the whole evidence block → PolicyUnitEnvelope (full nested `Expr` JSON, including direct `GroupDecl`/`forall`/`exists` guidance for quantified roles) |
| `preprocess` | Split discourse tree → per-clause CAR atoms → vocab normalize → deterministic compose |

**Preprocess pipeline (detail):**

1. `nl2logic_preprocessor`: sentence split + discourse patterns (`need…before`,
   `if`, `unless`, `for example` / `e.g.` / `including`, `except`,
   `provided that`, `as long as`, …) → trees / atomic jobs, each carrying
   `role`, `discourse`, `pattern`, and `parent_connectors`.

   `role` tells the atom prompt what part of the sentence this clause plays:
   `antecedent` / `exception` / `main` (condition-only), `consequent` /
   `example` (action-only), `general` / `list_head` (generic head phrase —
   skipped, no LLM call), `scope` (the body a quantifier ranges over, e.g.
   the "…" in "All directors must …" — very likely needs `group`, see
   below), `list_item` / `conjunct` / `disjunct` / `child` (judge from the
   clause itself, same as `root`), or `root` (a self-contained clause that
   may carry its own condition, action, *and* relation in one atom).

2. **CAR atoms (LLM):** each leaf emits Condition / Action / Relation English
   labels only — no `symbol_id`, no nested `Expr` rules. Shape:
   ```json
   {
     "kind": "condition" | "action" | "procedure" | "mixed",
     "condition": null | {"label": "...", "polarity": "positive"|"negative",
                            "group": null | {"role_label": "...", "attribute_label": "..."}},
     "action":    null | {"label": "...", "modality": "may"|"must"|"must_not",
                            "group": null | {"role_label": "...", "attribute_label": "..."}},
     "relation":  null | "necessary" | "enables" | "prohibits" | "alternative"
                       | "exception" | "obligation",
     "unsupported": null | {"text": "...", "reason": "..."}
   }
   ```
   `group` is set on whichever side (condition or action) quantifies over an
   unfixed number of people by role ("everyone who has parental
   responsibility", "all directors", "any joint tenant") rather than a
   single fixed party. It does **not** replace the plain label/expr — it is
   extra structure attached to it (see step 4).

   `relation` is only meaningful on a `role=root` (or `role=scope` whose
   sentence is itself self-contained) leaf that states a full conditional in
   one clause; otherwise it is `null` and the tree's own discourse marker
   determines the relation deterministically (step 4).

3. **Vocabulary normalization (deterministic):**
   - Map labels via `policy_vocab.json` if present (exact / soft on *listed*
     labels only).
   - Else content slug (`has_…` / `may_…` from the words themselves; group
     roles/attributes get their own slug, no `has_`/`may_` prefix forced on
     `group_id`).
   - In-batch Jaccard clustering merges paraphrases *within this run*.
   - Optional `--vocab-embed`: link a still-unmatched label to an *existing*
     ontology concept via local sentence-transformers (`all-MiniLM-L6-v2`);
     never invents new concepts, never fires if the package isn't installed.
   - **No hardcoded domain keywords** (no global `surname→may_change_surname`
     rules in code). Empty vocab is the default; that avoids test-item leakage.
4. **Compose:** tree relations + CAR → `implies` rules, deterministically:
   - `necessary` (`need … before …`, `… only if …`): **necessity only** —
     `¬antecedent → ¬consequent`. Does **not** also assert the converse
     (`antecedent → consequent`) — "you need X before Y" only licenses "Y
     requires X", not "X guarantees Y"; there may be other unstated
     requirements. Asserting both directions was a real soundness bug in an
     earlier iteration of this pipeline and is deliberately not done.
   - `enables` (plain `if`, `because`, `provided that`, `as long as`):
     **sufficiency only** — `antecedent → consequent`. `provided
     that`/`as long as` are standardly read as the *condition* being
     sufficient, the mirror image of `necessary`, and are treated the same
     as a plain `if`.
   - `exception` (`unless`): `¬exception → main`.
   - `prohibits` / `alternative` / `obligation`: only reachable via a CAR
     atom's own self-reported `relation` field on a self-contained clause
     (never assigned by the deterministic discourse-marker mapping above).
   - When a `group` is present on a condition/action, composition declares a
     `GroupDecl` (merging into an existing one with the same `group_id` by
     **unioning `attributes`**, not first-wins — two clauses may quantify
     the same role over different attributes) *and* an ordinary Bool
     aggregate `SymbolDecl`. The rule itself only ever references the plain
     aggregate symbol — `forall`/`exists` still never appear in a rule (see
     Phase 2 below); this matches `typecheck.py`'s `_reject_group_refs()`,
     which rejects any group reference in a rule's guard, exception, or
     assertion, because a rule is compiled once and reused across many
     claims while group membership is only known per-claim.
5. Optional `--formalize-repair`: paragraph + composed JSON → LLM validate/repair.

**Optional `--vocab-learn`:** after a successful preprocess run, append this
run's `(label → symbol_id)` pairs into `policy_vocab.json` (monotonic: never
deletes). Opt-in so default runs stay reproducible. Treat learned entries as
memory of past runs, not as gold ConditionalQA vocabulary.

**Validation:** `PolicyUnitEnvelope` / `diagnose_policy_unit` → `PolicyModule`.
Lint diagnostics print but do not abort by default — including
`MISSING_PROVENANCE`, which fires routinely in preprocess mode since CAR
atoms don't carry span offsets, and is expected, not a sign of failure.

#### Outcome symbol discovery (structural)

After the PolicyModule is built, **no LLM and no question**:

1. Collect every `symbol_id` appearing as a rule consequent.
2. Drop any symbol that also appears in a guard or antecedent.
3. Remaining **sinks** are governed outcomes — passed forward as
   `outcome_candidates`, a plain list of `symbol_id` strings. A `forall`/
   `exists` node can never be a consequent (rules can't contain them at
   all — see above), so a sink is always a plain symbol, never a group
   quantifier.

If there are no sinks, Phase 1 aborts ("No outcome symbol found"). Otherwise
**all** discovered sinks are handed to Phase 2b (`outcome_candidates`), and
the question-compiler LLM — guided by explicit prompt rules, not a
code-level policy — decides how to use them: usually a single `ref` to the
one candidate that matches the question, or a disjunction (`or`) when
several sinks are alternative paths to the same goal the question asks
about. There is no hardcoded "take the first" fallback; a badly-matched
disjunction is a possible failure mode of this LLM judgment call, not of the
sink-discovery step itself.

This is the engineering payoff of typed rules (`guard` / assertion with
`implies`) over flat SMT strings.

**Output:** `PolicyModule` with ≥1 declaration and ≥1 rule, or abort.

---

### Phase 2 — Translate scenario → Premise

**Input:** scenario text only.

**Withheld:** question, gold answer, raw conditions (already formalized).

**Job:** express the user's situation as assignments / facts over the
PolicyModule vocabulary (`premise` Expr). Do not assert outcome sinks from
mere intent ("I want to change the name" ≠ `may_change_…`).

If the module declares any `GroupDecl` (`policy_vocabulary.groups`), the
scenario compiler may also emit `group_instantiations` — scenario-specific
group membership (which people exist, and which of the group's declared
attributes hold for each) — and tie an aggregate symbol to the group via an
`eq` node in the premise (e.g. `all_directors_agreed == forall(directors,
has_agreed)`). This is the **only** place `forall`/`exists` may legally
appear. A group the scenario is simply silent about must be **omitted**
from `group_instantiations` entirely, not given `members: []` — an
unwarranted empty-group claim makes a `forall` over it vacuously `TRUE` and
can silently satisfy a condition the scenario never actually established.
`members: []` is reserved for when the scenario itself states a group has no
members.

**LLM:** raw chat completions (no giant `output_schema` injection).

**Output:** premise `Expr`, `group_instantiations` (usually empty), optional
`ambiguities` / `unsupported_fragments`, or abort.

---

### Phase 3 — Verify → Finding → Verdict

**Input:** PolicyModule (Phase 1), premise + `group_instantiations` (Phase 2a),
conclusion = structural outcome sink(s) as encoded by Phase 2b.

**Solver:** `verify_claim` / Z3 — no LLM.

| Finding | Meaning |
|---------|---------|
| `VALID` | `M ∧ P ⊨ C` |
| `INVALID` | `M ∧ P ⊨ ¬C` |
| `SATISFIABLE_BUT_NOT_ENTAILED` | consistent but unproven |
| `IMPOSSIBLE_PREMISES` | `M ⊨ ¬P` |
| `NO_TRANSLATION` | no usable premise/claim |
| `SOLVER_UNKNOWN` / `TOO_COMPLEX` | timeout / size |
| `POLICY_MODEL_INVALID` | undeclared symbols / bad module / group referenced by a claim with no matching `GroupInstantiation` |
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
| `policy_vocab.json` | Optional lexicon: `concepts` with `role`, `display`, `labels`, plus `keyword_buckets.condition` / `keyword_buckets.action` |
| Default file | **Empty** `concepts: {}` — no ConditionalQA-specific seeds |
| In-run clustering | Merges paraphrases among atoms of the **same** item |
| `--vocab-learn` | Persists labels from a run into the JSON file |
| `--vocab-embed` | Optional MiniLM link of *novel* labels to existing concepts only |

**Design rule:** code must not contain item-specific keyword → symbol tables
(e.g. forcing every "court"+"apply" phrase to one gold id). Generalization is
measured without that leakage; learning is explicit and opt-in. This applies
equally to group role/attribute labels — there is no domain table for those
either, only the same slug + ontology + clustering path used for plain
condition/action labels.

---

## Tracing

Each run under `bench/traces/<timestamp>_<item>/` may include:

- Per-call request/response JSON (`formalize` / `atom_<job_id>` / `scenario`
  / `question` / `formalize_repair`)
- `preprocess_trees.json`, `preprocess_jobs.json` — the discourse-split tree
  and the resulting LLM job list, before any LLM call
- `preprocess_car_atoms.json` — every parsed CAR atom answer
- `preprocess_vocab.json` — the label→symbol_id map this run resolved
- `preprocess_composed.json` — the composed `PolicyUnitEnvelope` before
  validation
- `preprocess_vocab_learn.json` when `--vocab-learn`

Disable with `--no-trace`. A `--trace-dir` output directory can be replayed
directly with `--replay-dir` — no conversion needed (see Inputs above).

---

## Known limitations

- **Single LLM, no ensemble** — weaker than paper 3/3 agreement.
- **Evidence spans only** — may miss context if annotations are sparse, and
  a scenario or connective can require real-world/legal background
  knowledge (e.g. a special guardian typically already holding parental
  responsibility) that isn't stated anywhere in the extracted spans. A
  correctly-abstaining run can be evidence of a genuinely incomplete
  evidence span, not a translation-quality problem.
- **Discourse-marker relation classification is pattern-based** — `need …
  before …` / `only if` / `provided that` / `as long as` are matched by
  fairly coarse regex/keyword rules (`_relation_from_discourse`). A
  connective used atypically for its usual necessity/sufficiency reading
  will be misclassified; there is no semantic check that the assigned
  relation actually matches the sentence's intent.
- **Multiple sinks are combined by an LLM judgment call, not a fixed
  policy** — Phase 2b decides single-ref vs. disjunction from the question
  text; a bad match is a real failure mode, not something sink discovery
  itself can catch.
- **No multi-round solver feedback** — single pass.
- **`--vocab-learn` can memorize errors** — only enable on trusted runs.
- **Model sensitivity** — prefer ≥14B non-coder instruct models. Preprocess
  mode's CAR atoms are flat (short English labels, no nested `Expr`), which
  lowers the bar considerably versus monolithic mode, but self-contained
  `role=root`/`scope` clauses (condition + action + relation in one atom)
  and monolithic mode's full nested-`Expr`/`GroupDecl` output still need a
  capable model.

---

## Related files

| File | Role |
|------|------|
| `bench/arc_bench.py` | Runner |
| `bench/nl2logic_preprocessor.py` | Discourse split for preprocess mode |
| `bench/policy_vocab.json` | Optional / learned lexicon |
| `BENCH_TUTORIAL.md` | Operator guide |
| `BENCH_DESIGN.svg` | Pipeline diagram |
