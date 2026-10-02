# Scenario / Antecedent Grounding Refinement

## Scope

This branch follows the completed action-identity / qualifier-preserving CAR experiment. The first fully applied refinement round made the system more conservative but did not improve solver-level binary accuracy: committed `TP/FP/TN/FN` moved from `10/3/1/0` to `9/2/1/0`, while pre-gate false positives increased from 5 to 6. The remaining frontier is therefore treated primarily as a grounding problem rather than another action-identity problem.

The target failure mode is:

```text
policy contains a plausible rule for Q
        +
scenario text appears related to one of that rule's prerequisites
        +
scenario.json does not assert the prerequisite
        ->
SATISFIABLE_BUT_NOT_ENTAILED
```

The key safety problem is that lexical relatedness is not entailment. A scenario can mention the same topic while omitting a threshold, deadline, duration, eligibility status, causal relation, prior procedural step, actor restriction, or other qualifier. The refinement stage therefore separates **candidate localization** from **semantic grounding review**.

## Measured starting frontier

On the post-refinement 285-log set used to start this branch, 284 items reached the solver because `dev-224` still hit the separate offline question-repair limitation. Among the completed verifier results, 60 were `SATISFIABLE_BUT_NOT_ENTAILED`. The existing direct-target-rule diagnostics produced SAT-blocker records on 57 items. Across those records:

```text
open_input blockers       : 62
scenario_near_miss        : 17
policy_derived            : 0
contradicted              : 3
complex terms             : 8
```

The 17 lexical near-miss blockers occurred on 16 items. This is intentionally a much smaller research frontier than all open inputs. Ordinary open-world silence is not sent to another LLM merely because it blocks a rule.

The existing lexical `scenario_near_miss` label is only a proposal signal. Manual inspection already shows why it cannot be promoted directly to a fact: some near misses preserve all important meaning, while others share words but differ in a material duration, eligibility condition, causal claim, or required prior step.

## New refinement stage

The runner now exposes an auxiliary phase:

```text
refine_scenario_grounding
```

It is generated only in `--refine-bundle` mode and only for simple dependencies classified as `scenario_near_miss` on direct rules for a matched SAT/non-entailed conclusion.

### 1. Deterministic blocker localization

`sat_antecedent_blocker_diagnostics` still classifies each simple direct-rule dependency as:

```text
satisfied
contradicted
open_input
scenario_near_miss
policy_derived
complex
```

Only `scenario_near_miss` dependencies enter the new review frontier. `open_input` remains a terminal information gap unless future evidence justifies a separate mechanism.

Duplicate blockers for the same `(symbol_id, desired polarity)` are collapsed. Each review candidate contains:

```text
candidate_id
symbol_id
desired
proposition
rule_ids
dependency_sources
evidence_sentences
```

`evidence_sentences` are scenario sentences selected by the same strong lexical-overlap kernel that proposed the near miss. They are evidence for *review*, not evidence of truth.

### 2. Isolated grounding review

`refine_scenario_grounding.prompt.txt` receives:

```text
scenario
policy-derived grounding_candidates
```

It does **not** receive the policy question, gold answer, gold evidence, or desired verifier result.

For every candidate, the external model must return exactly one of:

```text
entailed
contradicted
not_stated
uncertain
```

The distinctions are intentionally strict:

- `entailed`: the scenario explicitly states the requested literal or a clear paraphrase with every material qualifier preserved;
- `contradicted`: the scenario explicitly states the opposite literal with the same qualifier discipline;
- `not_stated`: the scenario is topically related but does not establish either polarity;
- `uncertain`: the scenario wording itself is genuinely ambiguous.

A threshold, date, duration, legal eligibility classification, causal relation, actor/object restriction, prior procedural step, exception, or similar qualifier may not be inferred from topical overlap.

For `entailed` and `contradicted`, the review must copy an exact substring from the scenario. The runner validates this deterministically. A missing or invented evidence quotation is downgraded to `uncertain`, not accepted as a fact.

### 3. Dry-run premise repair

A filled review is validated against the **exact current candidate set**. Stale or extra candidate IDs are hard errors. Semantic/evidence inconsistencies are fail-soft and become `uncertain`.

For dry-run only:

```text
entailed     -> add requested literal to a temporary premise
contradicted -> add opposite literal to a temporary premise
not_stated   -> no change
uncertain    -> no change
```

The preview refuses to add a literal that conflicts with an explicit existing premise assignment. It then reruns the verifier in memory and records:

```text
old finding -> preview finding
added literal count
conflict count
```

Nothing is committed to `scenario.json`. The phase is currently an experiment, like the earlier action-identity dry run.

## Why this differs from the previous scenario refinement

The first applied refinement round rebuilt whole scenario/question translations after changed CARs. That process became more conservative but did not solve the benchmark bottleneck: scenario unsupported material rose sharply, and several hoped-for abstentions remained `SATISFIABLE_BUT_NOT_ENTAILED`.

The new branch changes the unit of work. Instead of asking a model to reconsider the whole scenario because some generic diagnostic fired, it asks one narrow factual question:

> Does this scenario explicitly establish this exact missing antecedent, including all of its qualifiers?

This gives the experiment a clean falsifiable outcome. If most candidates are `not_stated`, then the remaining SAT population is genuinely open-world and more aggressive scenario translation should not be pursued. If a meaningful fraction are `entailed` and their dry-run additions convert SAT to `VALID`/`INVALID` without damaging other cases, then scenario grounding is a real recoverable source of lost proofs.

## Safety invariants

1. Initial CAR extraction remains question-blind.
2. The grounding reviewer never receives the question or benchmark answer.
3. Plain open inputs do not trigger an LLM call.
4. Lexical overlap never becomes a fact without semantic review.
5. `entailed` / `contradicted` require exact scenario evidence.
6. Existing explicit premise polarity wins over a conflicting review.
7. Step 19 remains dry-run-only; Step 20 may commit only the same evidence-validated literals under the freshness/history contract described below.
8. `--apply-refine-all` still treats `refine_scenario_grounding` as auxiliary verifier state; only the dedicated `--apply-scenario-grounding` path can promote reviewed literals into the premise.

## Measurement

`bench/summarize_bench_logs.py` now records:

```text
scenario_grounding_candidates
scenario_grounding_review_entailed
scenario_grounding_review_contradicted
scenario_grounding_review_not_stated
scenario_grounding_review_uncertain
scenario_grounding_review_downgraded
scenario_grounding_preview_added_literals
scenario_grounding_preview_conflicts
scenario_grounding_preview_transition
```

The primary research measurements are:

```text
candidate precision:
    entailed + contradicted
    ----------------------
    all reviewed candidates

logical yield:
    SAT -> VALID
    SAT -> INVALID
    SAT -> SAT

safety:
    validation downgrades
    premise conflicts
```

Gold is used only after the dry-run to evaluate whether any changed verifier result was beneficial or harmful; it is never part of candidate generation or review.

## Next experiment

Run the normal 285-item `--refine-bundle` pass with this branch. Collect only:

```text
work-gpt8/dev-*_refine_scenario_grounding.zip
```

Fill those isolated packs, put each completed `refine_scenario_grounding.json` back into its matching bundle, and rerun the same `--refine-bundle` pass. Do **not** apply them yet.

The second run will report the review distribution and dry-run verifier transitions. The branch should only move to a commit mechanism if the dry-run demonstrates useful transitions with acceptable safety.

## Decision rule

- If most reviewed candidates are `not_stated`/`uncertain`, stop trying to recover these cases by stronger scenario translation; the benchmark simply omits necessary facts or the formal policy requires information not present in the scenario.
- If many candidates are `entailed` but dry-runs remain SAT, the missing fact is real but not the only blocker; inspect multi-hop/complex antecedents next.
- If `entailed` additions frequently produce `SAT -> VALID` without creating new false positives, add a controlled, history-backed scenario-grounding application path.
- If `contradicted` dominates, the next issue is not scenario recall but whether the policy encoding contains enough necessity/negative information to derive a definite negative answer from those facts.

## Step 19 experimental result

The emitted frontier matched the design: **16 isolated grounding packs** were
produced from the 17 raw `scenario_near_miss` blocker occurrences after duplicate
`(symbol_id, desired polarity)` dependencies were collapsed.

After all 16 reviews were filled and consumed, the classifications were:

```text
entailed      : 2
contradicted  : 2
not_stated    : 12
uncertain     : 0
validation downgrades : 0
premise conflicts     : 0
```

Only the two `entailed` reviews changed the verifier in dry-run:

```text
dev-120  SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-204  SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

The two `contradicted` reviews (`dev-153`, `dev-217`) remained SAT. This is the
expected conservative result: explicitly falsifying one sufficient antecedent
disables that proof route, but does not by itself prove the opposite conclusion.
The 12 `not_stated` reviews also remained SAT and show that most lexical near
misses are genuine open-world gaps rather than missed scenario facts.

This result satisfies the branch's decision rule for a controlled application
mechanism. The application rule must nevertheless remain **source based**, not
solver-effect based. In particular, it must not commit only the two rows that
happen to produce `SAT -> VALID`; every evidence-valid `entailed` or
`contradicted` review is treated uniformly.

## Step 20 — controlled grounding application

Step 20 adds:

```text
--apply-scenario-grounding DIR
```

The application is intentionally narrower than `--apply-refine-all`.

### Acceptance rule

A review can be committed only when all of the following still hold:

1. `refine_scenario_grounding.json` is filled;
2. a Step-20 `scenario_grounding_preview.json` exists;
3. the source scenario text is unchanged;
4. `formalize_car.json`, `scenario.json`, and `question.json` have exactly the
   same SHA-256 fingerprints as during the dry-run;
5. the grounding review itself is byte-identical to the reviewed fill;
6. the candidate-set fingerprint is intact;
7. every `entailed` / `contradicted` row still passes exact-substring evidence
   validation;
8. recomputing the premise patch produces no polarity conflict and exactly the
   same added-literal set as the dry-run.

Any failure aborts before mutation.

### What is committed

The acceptance policy is independent of the dry-run verifier transition:

```text
entailed     -> commit requested literal
contradicted -> commit opposite literal
not_stated   -> no literal
uncertain    -> no literal
```

Thus the two contradiction reviews are committed when they supply a new explicit
scenario literal even though their dry-run stayed SAT. Conversely, a verifier
transition is never sufficient reason to commit a fact without source evidence.

Only `scenario.json/premise` is changed. CAR and question base translations are
not rewritten. If the premise changes, however, **all currently visible
query-guided refinement packs** are archived as stale because their selection was
made against the old premise/verifier state. A later `--refine-bundle` run may
regenerate whichever CAR/core/action-identity/scenario/question refinements are
still justified by the new generation.

### History and reversibility

Before any semantic change, Step 20 snapshots the complete live base generation
under the next:

```text
refinement_history/round-NNNN/originals/
```

The consumed grounding prompt/JSON/preview/zip are moved into that round's
`submitted_refinements/`. A `commit.json` records accepted decisions, added
literals, source-only acceptance, base fingerprints, and the earlier dry-run
transition. This layout is compatible with `bench/restore_refinement_round.py`.

A reviewed batch with no new literal is still a successful historical no-op: its
review is archived, the live semantic premise is left byte-identical, and any
unrelated refinement packs remain in place.

### Post-commit measurement

`--apply-scenario-grounding` immediately runs an **ordinary consume/verifier
pass**, not another automatic refinement-emission pass. This is deliberate:

- it gives one clean post-commit result;
- it avoids immediately recreating the same reviewed `not_stated` frontier;
- the adaptive grounding result can be compared separately from the one-pass
  baseline.

The log summarizer records the number of accepted and actually added grounding
literals in addition to the Step-19 dry-run statistics.

### Required operator sequence

Because Step-19 previews used schema `0.1`, install Step 20 and first rerun the
filled grounding reviews once to bind them to the stronger freshness contract:

```bash
for z in work-gpt8/dev-*_refine_scenario_grounding.zip; do
  id=$(basename "$z" _refine_scenario_grounding.zip)
  python bench/arc_bench.py \
    --base ../ConditionalQA/v1_0 \
    --item "$id" \
    --formalize-mode car_monolithic \
    --refine-bundle "work-gpt8/$id"
done
```

Then commit those reviewed generations:

```bash
for z in work-gpt8/dev-*_refine_scenario_grounding.zip; do
  id=$(basename "$z" _refine_scenario_grounding.zip)
  python bench/arc_bench.py \
    --base ../ConditionalQA/v1_0 \
    --item "$id" \
    --formalize-mode car_monolithic \
    --apply-scenario-grounding "work-gpt8/$id"
done
```

The second command both commits (or records a reviewed no-op) and prints the
ordinary post-commit verdict for that item.
