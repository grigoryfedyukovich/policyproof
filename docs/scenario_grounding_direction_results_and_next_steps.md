# Scenario / Antecedent Grounding: Research Direction, Results, and Next Steps

_Last updated: 2026-10-02_

## 1. Motivation

After the earlier progressive-formalization and action-identity experiments, the remaining abstention frontier showed a recurring pattern: many queries were matched to plausible policy conclusions, but the verifier returned `SATISFIABLE_BUT_NOT_ENTAILED` because one or more rule antecedents were not present in the translated scenario premise.

The key distinction was between three very different situations:

1. **True open-world gaps** — the policy requires a fact that the scenario simply does not state.
2. **Scenario grounding near-misses** — the scenario appears to state the required fact, but `scenario.json` did not map it to the corresponding policy symbol.
3. **Policy-derived or structurally unresolved antecedents** — the missing condition should come from another policy rule or a more complex expression, rather than directly from the scenario.

Earlier SAT-counterexample refinement treated too many non-firing rules as if they indicated a CAR defect. That was intentionally removed. The scenario-grounding branch instead asks a narrower question:

> When a direct rule toward the queried conclusion fails because of a missing antecedent, does the original scenario explicitly establish or contradict that antecedent?

This keeps the refinement source-grounded and avoids turning ordinary missing information into invented facts.

---

## 2. Step 19: Verifier-Guided Scenario Grounding

### 2.1 Starting diagnostic frontier

On the post-refinement benchmark state, the verifier diagnostics showed:

```text
SAT/non-entailed items            60
items with direct blockers        57

open_input blockers               62
scenario_near_miss blockers       17
policy_derived blockers            0
contradicted blockers              3
complex blocker terms              8
```

The important design decision was to leave the **62 `open_input` blockers alone**. A missing fact is not evidence that the scenario translator failed.

Only the **17 `scenario_near_miss` blockers across 16 items** were selected for grounding review.

The selected items were:

```text
dev-4
dev-13
dev-40
dev-66
dev-71
dev-120
dev-129
dev-153
dev-162
dev-167
dev-187
dev-204
dev-217
dev-232
dev-236
dev-249
```

### 2.2 Grounding review artifact

Step 19 introduced an isolated refinement artifact:

```text
refine_scenario_grounding.prompt.txt
refine_scenario_grounding.json
```

Each candidate antecedent is classified as one of:

```text
entailed
contradicted
not_stated
uncertain
```

The review is deliberately narrow. It does not ask the model to rewrite the entire scenario or make the benchmark answer provable.

### 2.3 Safety constraints

The grounding stage uses several fail-closed constraints:

- The reviewer does not receive the benchmark gold answer or desired verdict.
- Plain `open_input` blockers do not trigger grounding review.
- `entailed` or `contradicted` decisions require an exact quotation from the scenario.
- Thresholds, dates, durations, actor/object identity, procedural steps, eligibility, and similar qualifiers must be preserved.
- Invalid evidence is downgraded rather than accepted.
- Candidate sets are freshness-checked to reject stale reviews.
- Existing explicit premise facts take priority over contradictory proposed groundings.
- Accepted literals initially affect only an in-memory dry-run premise.
- Step 19 does not modify live `scenario.json`.

This makes the SAT model a localization mechanism rather than a source of invented facts.

---

## 3. Step 19 Results

All 16 grounding packs were filled and consumed.

The classifications were:

| Classification | Items |
|---|---:|
| `entailed` | 2 |
| `contradicted` | 2 |
| `not_stated` | 12 |
| `uncertain` | 0 |
| **Total** | **16** |

There were no validation downgrades and no premise conflicts.

### 3.1 Dry-run verifier transitions

The two `entailed` cases both changed the verifier result:

```text
dev-120: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-204: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

The two `contradicted` cases remained SAT/non-entailed. This is the conservative result we want: showing that one sufficient route is false does not imply the queried proposition itself is false.

The twelve `not_stated` cases also remained SAT/non-entailed, correctly preserving the open-world interpretation.

### 3.2 Interpretation

This gave a much cleaner signal than the action-identity branch:

```text
16 reviewed items
 2 source-supported entailed facts
 2 source-supported contradictions
12 rejected as not stated

2/2 accepted positive groundings -> SAT -> VALID
0 damaged existing verifier results
```

The result showed that scenario grounding is not a broad fix for the abstention population. Most candidates were correctly rejected.

However, when the scenario truly contained a missing antecedent, grounding it could directly unlock a proof.

---

## 4. Step 20: Controlled Grounding Commit

Step 20 added a controlled application path:

```text
--apply-scenario-grounding DIR
```

The purpose was to test whether the useful Step-19 dry-run effects survive as persistent benchmark state.

### 4.1 Commit rule

The application stage does **not** choose facts based on whether they improve the benchmark result.

Instead, it uniformly commits every grounding decision that is:

- classified `entailed` or `contradicted`;
- backed by exact scenario evidence;
- fresh with respect to the current scenario/CAR/question generation;
- non-conflicting with existing premise facts;
- reproducible under the Step-19 validation logic.

`not_stated` and `uncertain` remain no-ops.

This separation is important:

> Source evidence determines whether a grounding may be committed; solver improvement is only measured afterward.

### 4.2 History and recovery

Before changing the scenario premise, Step 20 stores the previous generation in refinement history.

The commit path also:

- checks CAR/scenario/question hashes;
- checks the review hash and candidate fingerprint;
- verifies exact scenario evidence;
- rejects stale or conflicting reviews before mutation;
- invalidates query-guided refinement artifacts whose verifier state is no longer current;
- preserves no-op review history without unnecessarily rewriting unrelated files.

The existing recovery mechanism can restore the previous generation.

---

## 5. Measured Step 20 Result

After applying the reviewed grounding decisions, the benchmark was rerun using ordinary `--consume-bundle` evaluation with no refinement or application flags.

### 5.1 Aggregate committed state

Before controlled grounding:

```text
TP=9
FP=2
TN=1
FN=0

committed binary accuracy = 10/12 = 0.833
```

After controlled grounding:

```text
TP=10
FP=2
TN=1
FN=0

committed binary accuracy = 11/13 = 0.846
```

This is a **strict improvement**, not a coverage tradeoff.

The number of committed binary answers increased from 12 to 13, and the new answer was correct.

No previously committed answer regressed.

### 5.2 Pre-gate solver state

Before:

```text
TP=22
FP=6
TN=2
FN=1
ABSTAIN=112
```

After:

```text
TP=24
FP=6
TN=2
FN=1
ABSTAIN=110
```

Verifier findings changed correspondingly:

```text
VALID                         66 -> 68
SATISFIABLE_BUT_NOT_ENTAILED 60 -> 58
```

So the controlled scenario grounding produced **two additional true-positive entailments**.

### 5.3 Item-level transitions

Only two items changed in the main logical outcome fields:

#### `dev-120`

Before:

```text
SATISFIABLE_BUT_NOT_ENTAILED
committed: abstain
```

After:

```text
VALID
committed: TP
```

The scenario explicitly contained the missing affordability fact. Once grounded, the relevant rule could fire and the item became a correct committed YES.

#### `dev-204`

Before:

```text
SATISFIABLE_BUT_NOT_ENTAILED
committed: abstain
```

After:

```text
VALID
pre-gate: TP
committed: abstain
```

The grounding fixed the logical entailment, but the item remains blocked by an independent gate:

```text
unsupported policy fragment overlaps queried action
```

Thus Step 20 repaired the scenario side correctly, but policy incompleteness still prevents a committed answer.

### 5.4 No regressions

The important qualitative result is:

```text
2 SAT -> VALID transitions
2 additional pre-gate TPs
1 additional committed TP
0 additional FP/FN/TN regressions
0 lost committed answers
```

This is the first refinement direction in the recent sequence that produced both:

1. a strict improvement in solver entailment; and
2. a strict improvement in committed benchmark coverage/accuracy without damaging an existing answer.

---

## 6. Comparison with Earlier Refinement Directions

### 6.1 Selector pruning

Earlier work reduced broad refinement behavior substantially, for example:

```text
~140/143 binary items receiving refinement
    ->
95/143
```

and removed SAT-suspect CAR refinement entirely.

That work improved targeting and cost, but intentionally did not change the logical result.

### 6.2 Action identity

The identity branch reduced:

```text
249 raw candidate pairs
    ->
65 effect-relevant pairs
```

Only two pairs were judged proposition-level equivalents. One hypothetical equivalence would have created a false positive.

The strongest useful result was instead diagnostic: `same_action_constrained` cases identified potentially over-collapsed CAR actions and routed them to qualifier-preserving repair.

After applying the larger CAR/Phase-2 refinement round, the committed state changed from:

```text
TP=10 FP=3 TN=1 FN=0
```

to:

```text
TP=9 FP=2 TN=1 FN=0
```

The apparent accuracy improvement came from lower coverage: one FP disappeared, but one TP disappeared as well.

Therefore action identity was more useful as a diagnostic mechanism than as a direct inference rule.

### 6.3 Scenario grounding

Scenario grounding is different because it repairs a missing premise only when the original scenario provides exact evidence.

Its current result is:

```text
16 targeted reviews
2 useful positive groundings
2 contradictions
12 not stated

solver:
TP 22 -> 24

committed:
TP 9 -> 10

no observed regression
```

The branch therefore has empirical support as a useful, narrowly scoped progressive-refinement mechanism.

---

## 7. What the Result Does Not Show

The improvement should not be overstated.

Only 2 of the 16 reviewed near-miss candidates unlocked a proof.

Most remaining SAT/non-entailed cases are still explained by:

- genuine open-world missing facts;
- complex antecedents;
- policy-side incompleteness;
- unmatched or unsupported question translations;
- unsupported policy fragments that still gate otherwise valid proofs.

Scenario grounding should therefore remain narrow. Expanding it into a general “infer missing premise” mechanism would undermine the conservative semantics that made the successful cases trustworthy.

---

## 8. Remaining Known Infrastructure Issue

The benchmark still reports:

```text
solver reached: 284/285
```

The missing item is `dev-224`.

This is not caused by scenario grounding. It is the separate offline question-repair compatibility issue involving a legacy question artifact whose `ambiguities` field fails the current schema and requires a repair hop unavailable under offline consume mode.

That issue should remain tracked separately from the grounding research result.

---

# 9. Next Research Direction: Query-Local Unsupported-Policy Materiality

The Step-20 result exposes the next bottleneck clearly.

`dev-204` is now logically `VALID`, but remains a committed abstention because of:

```text
unsupported policy fragment overlaps queried action
```

This is exactly the kind of case where the solver and scenario layers are already sufficient, but a conservative policy-completeness gate blocks commitment.

There are currently approximately:

```text
60 policy-overlap gates
```

so this frontier is substantially larger than the remaining scenario-grounding frontier.

The next branch should therefore study **query-local unsupported-policy materiality**.

---

## 10. Why Not Simply Relax the Gate?

The current fail-closed gate protects against a real failure mode:

> an unsupported source fragment may contain a restriction, exception, eligibility condition, deadline, prohibition, or other rule that would change the answer.

Therefore unsupported material cannot simply be ignored because the solver already proves the query.

The problem is that the current overlap detector can be too lexical.

For example, an unsupported statement about:

```text
VAT registration certificate timing
```

may overlap lexically with a question about:

```text
cancelling VAT registration
```

because both mention “registration”, despite governing different actions.

The research goal is therefore not to weaken the gate globally.

It is to decide whether a specific unsupported fragment is **material to the queried proposition**.

---

# 11. Proposed Step 21 Design

The proposed pipeline is:

```text
unsupported source fragment
        +
queried proposition
        +
nearby source/rule context
        ↓
deterministic candidate localization
        ↓
isolated semantic materiality review
        ↓
classification:
    affects_query
    unrelated
    representable_missing_rule
    uncertain
        ↓
dry-run only
```

### `affects_query`

The unsupported source material can constrain, enable, prohibit, qualify, or otherwise change the queried proposition.

Result:

```text
keep fail-closed gate
```

### `unrelated`

The fragment governs a different action, actor, object, stage, event, or procedural matter.

Result:

```text
ignore this fragment for this query only
```

This must not remove the fragment globally from the policy diagnostics.

### `representable_missing_rule`

The unsupported fragment actually contains a policy rule that the CAR representation should have encoded.

Result:

```text
route only that source fragment to targeted CAR refinement
```

### `uncertain`

The relationship cannot be established safely.

Result:

```text
keep fail-closed gate
```

---

## 12. Safety Requirements for Step 21

The next branch should inherit the main lessons from scenario grounding.

### No gold-conditioned selection

The reviewer must not receive:

- benchmark answer;
- desired verdict;
- score;
- instruction to make a current proof pass.

### Exact source provenance

Every reviewed fragment must retain:

- exact unsupported source text;
- source location/provenance;
- queried proposition;
- local supported rule context.

### Query-local effect only

A classification of `unrelated` should mean:

```text
this unsupported fragment does not block this query
```

not:

```text
delete this unsupported fragment from the policy
```

### Fail closed on uncertainty

Only high-confidence `unrelated` findings should relax a local gate.

`affects_query` and `uncertain` remain blocked.

### Dry-run first

As with Steps 19–20:

1. classify materiality;
2. preview the effect;
3. measure transitions and regressions;
4. only then design a persistent application path.

---

## 13. Experimental Questions for Step 21

The next experiment should answer:

1. How many of the ~60 policy-overlap gates are genuinely query-material?
2. How many are lexical/topical false overlaps?
3. How many reveal a representable policy rule that CAR missed?
4. How many current abstentions become committed correct answers if only source-supported `unrelated` fragments are ignored locally?
5. Does local gate relaxation create any FP/FN regressions?
6. What fraction of useful cases require CAR repair rather than gate refinement?

Useful transition metrics:

```text
VALID + blocked -> committed TP/TN
VALID + blocked -> still blocked
SAT -> unchanged
new FP/FN after local relaxation
```

A particularly important positive control is:

```text
dev-204
```

because scenario grounding has already established the missing antecedent and the solver now proves the query.

Negative controls should include unsupported fragments that clearly express:

- prohibitions;
- eligibility restrictions;
- deadlines;
- exceptions;
- actor/object restrictions;
- necessary conditions.

Those must remain fail-closed.

---

# 14. Longer-Term Direction After Step 21

The current sequence suggests a general progressive-verification architecture:

```text
cheap source-faithful formalization
        ↓
verification
        ↓
localize the blocker
        ↓
assign the blocker to its semantic owner
        ↓
perform one narrow source-backed refinement
        ↓
re-verify
```

Different verifier states call for different refinement owners:

```text
missing direct antecedent
    -> scenario grounding

detached/over-collapsed action
    -> CAR/action-family repair

unsupported source material near query
    -> policy materiality / local CAR repair

unmatched target
    -> question translation refinement

proof depends on risky structure
    -> proof-core audit
```

The important principle is:

> Do not strengthen the whole pipeline whenever verification fails. Use the verifier to identify the smallest source-backed semantic uncertainty that could actually change the result.

Scenario grounding is the first branch in this sequence that has now shown a clean end-to-end gain.

---

# 15. Current Checkpoint

The current benchmark state after Step 20 is:

```text
files                     : 285
solver reached            : 284/285

committed binary:
TP                         : 10
FP                         : 2
TN                         : 1
FN                         : 0
accuracy                   : 11/13 = 0.846
yes                        : 12
no                         : 1
abstain                    : 130

pre-gate binary:
TP                         : 24
FP                         : 6
TN                         : 2
FN                         : 1
ABSTAIN                    : 110

verifier:
VALID                      : 68
SATISFIABLE_BUT_NOT_ENTAILED: 58
INVALID                    : 152
IMPOSSIBLE_PREMISES        : 6

policy-overlap gates       : 60
scenario-unsupported gates : 9
question-unmatched gates   : 152
question-unsupported gates : 158
```

Step 21 query-local unsupported-policy materiality has now been run in dry-run mode. It classified 89 gating fragments across 36 conclusive items and would release 24 policy-overlap gates. The review found substantial safe coverage opportunity, but a blanket release would expose one binary FP (`dev-132`) and one FN (`dev-28`) because the underlying conclusive proof can be wrong even when the unsupported fragment is genuinely unrelated.

The immediate next experiment is therefore **Step 22 proof trust / target fidelity**. Materiality stays dry-run only; a gate release is previewed only when the selected question target and every load-bearing proof rule are independently source-faithful.

---

# 16. Main Research Takeaway

The experiments support a narrower and more useful role for progressive refinement than repeated global prompting.

The successful pattern is:

> **Verifier-localized uncertainty + source-backed semantic review + conservative commit + re-verification.**

For scenario grounding, this produced:

```text
16 candidate cases
2 source-supported proof repairs
2 additional pre-gate true positives
1 additional committed true positive
0 observed regressions
```

That is a small absolute gain, but it is scientifically meaningful because the improvement is attributable to a precise failure mode and a conservative repair mechanism rather than to broader prompting, answer-conditioned heuristics, or relaxed logical semantics.

The next question is whether the same pattern can safely recover valid answers currently hidden behind overly coarse unsupported-policy overlap gates.
