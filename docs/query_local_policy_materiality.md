# Query-Local Unsupported-Policy Materiality

_Last updated: 2026-10-02 — Step 21 dry-run branch_

## 1. Motivation

Step 19/20 scenario grounding repaired two missing scenario antecedents and moved
both corresponding solver results from `SATISFIABLE_BUT_NOT_ENTAILED` to
`VALID`. One of them (`dev-120`) became a new committed true positive. The
other (`dev-204`) remained an abstention for a different reason:

```text
unsupported policy fragment overlaps queried action
```

This isolates the next bottleneck. The accepted formal theory already proves the
query, but the answer layer correctly refuses to treat that proof as complete
when untranslated source text might still restrict or qualify the same action.

The current overlap gate is deliberately fail-closed. Its weakness is that the
localizer is lexical: two pieces of text can share a distinctive topic/action
word while governing different events. For example, a statement about the time
taken to receive a VAT **registration certificate** can overlap a proposition
about **cancelling registration** even though they are different policy events.

The goal of Step 21 is not to weaken unsupported-policy handling globally. It is
to answer a narrower source question:

> Does this exact unsupported source fragment have the ability to change this
> resolved queried proposition?

## 2. Starting frontier

After the Step-20 controlled grounding commit, the benchmark state is:

```text
files                     285
solver reached             284/285

committed binary
TP                          10
FP                           2
TN                           1
FN                           0
accuracy                    11/13 = 0.846

pre-gate binary
TP                          24
FP                           6
TN                           2
FN                           1
ABSTAIN                    110

policy-overlap gates        60
```

The 60 overlap-gated items are not equally useful for this experiment:

```text
34 VALID
 2 INVALID
22 SATISFIABLE_BUT_NOT_ENTAILED
 2 IMPOSSIBLE_PREMISES
```

Step 21 deliberately begins with the **36 conclusive items** (`VALID` or
`INVALID`). In these cases the unsupported-policy gate is actually hiding a
definite solver result, so a safe query-local materiality decision can change
commitment. Releasing the gate on a SAT/non-entailed item would not produce an
answer and therefore does not justify another LLM review yet.

Among the 36 conclusive items, 20 are binary-answer benchmark items. Their
pre-gate labels include 14 TP, 4 FP, 1 TN, and 1 FN. Gold labels are used only
for later evaluation; they are not supplied to candidate generation or review.

## 3. Candidate localization

The branch reuses the existing fail-closed overlap selector. It does **not**
generate a new fuzzy frontier.

A materiality candidate must already be one of the exact unsupported fragments
returned by:

```text
unsupported_fragments_overlapping_query(...)
```

For every such fragment the isolated review pack contains:

```text
candidate_id
fragment_text
fragment_reason
bounded source_context
query_proposition
query_symbol_ids
```

It does not contain:

```text
gold answer
desired verdict
benchmark score
question text
scenario text
```

The resolved formal proposition is supplied because materiality is inherently
query-local. The source fragment and its nearby policy context remain the only
authority for deciding what the source governs.

## 4. Review classification

Step 21 introduces:

```text
refine_policy_materiality.prompt.txt
refine_policy_materiality.json
```

Every candidate is classified as exactly one of four relations.

### `affects_query`

The unsupported source unit governs, restricts, enables, prohibits, qualifies,
excepts, or supplies a necessary condition for the same queried action/outcome.

Effect:

```text
remain fail-closed
```

### `unrelated`

The overlap is lexical/topical, but the source clearly governs a different
action, object, actor, procedural stage, document/certificate, timing event, or
other outcome that cannot alter the queried proposition.

Effect in Step 21:

```text
ignore this fragment for this query only, in dry-run
```

The fragment remains unsupported policy text and is not deleted or globally
reclassified.

### `representable_missing_rule`

The fragment is material to the query and contains policy content that the CAR
schema should be able to represent.

Effect:

```text
remain fail-closed
record as a future targeted CAR-repair route
```

This classification is important because some overlap gates are not overly
conservative at all; they expose an actual missing rule.

### `uncertain`

The source does not support a safe decision.

Effect:

```text
remain fail-closed
```

## 5. Evidence validation

For every non-`uncertain` decision, the reviewer must copy exact evidence from
the supplied local source context. If the evidence is missing or is not an exact
substring, the decision is deterministically downgraded to `uncertain`.

Candidate-set mismatches are hard errors, because they indicate that a review
belongs to a stale refinement generation.

The review therefore follows the same pattern that worked for scenario
grounding:

```text
mechanical localization
    -> narrow semantic review
    -> deterministic evidence validation
    -> dry-run effect measurement
```

## 6. Dry-run semantics

Step 21 does not change CAR atoms, SMT rules, scenario facts, question
translation, or live unsupported fragments.

For preview only:

1. start from the exact unsupported fragments currently triggering the query gate;
2. remove only candidates validated as `unrelated` from that query-local set;
3. keep `affects_query`, `representable_missing_rule`, and `uncertain` fragments;
4. rerun the answer-layer abstention computation with the reduced local overlap set;
5. report whether the policy-overlap gate would disappear and whether another
   independent gate would still force abstention.

The preview records:

```text
ignored unrelated fragments
remaining overlapping fragments
representable missing-rule fragments
gate_released
preview verdict (yes/no/abstain)
remaining gate reasons
```

A `gate_released=true` result is therefore not automatically a committed answer.
A question, structural, fragmentation, semantic-audit, or other independent gate
can still keep the preview deferred.

## 7. Why generic CAR fallback is paused for this cohort

Before Step 21, a conclusive answer with query-overlapping unsupported policy
text could also be routed directly into generic unsupported-policy CAR
refinement.

For the 36 conclusive materiality cases, Step 21 takes ownership first. This
avoids spending a CAR rewrite call before distinguishing:

```text
false lexical overlap
actual material unsupported rule
uncertain source relation
```

If the review says `representable_missing_rule`, that fragment becomes a
principled target for the next CAR-repair stage. Inconclusive overlap cases keep
the existing policy-refinement behavior because they are outside the first
materiality cohort.

## 8. Lifecycle safety

`refine_policy_materiality` is an auxiliary dry-run generation, like action
identity and the original Step-19 grounding review.

The runner:

- keeps a filled current review after its dry-run;
- retires stale top-level materiality prompt/JSON/preview/zip generations;
- retires materiality state before a CAR preview rebuild;
- archives it before `--apply-refine-all` so it is never mistaken for a
  promotable base phase;
- invalidates it if a committed scenario-grounding change makes the verifier
  state stale.

There is intentionally **no materiality application command in Step 21**.
Application is justified only after measuring the dry-run classifications and
regression risk.

## 9. Expected experiment procedure

Run the ordinary refinement pass over all items:

```bash
for i in $(seq 0 284); do
  python bench/arc_bench.py \
    --base ../ConditionalQA/v1_0 \
    --item "dev-$i" \
    --formalize-mode car_monolithic \
    --refine-bundle "work-gpt8/dev-$i"
done
```

Then inspect the isolated materiality packs:

```bash
ls work-gpt8/dev-*_refine_policy_materiality.zip
```

On the current Step-20 state, approximately 36 items are expected to be eligible,
although the number of candidate fragments can be larger because one item may
have several overlapping unsupported units.

Fill every isolated pack and place the answer at:

```text
work-gpt8/dev-N/refine_policy_materiality.json
```

Then rerun the same `--refine-bundle` command. Do **not** apply or edit any live
policy file yet.

## 10. Measurements

The summarizer reports:

```text
policy materiality candidates
review affects_query
review unrelated
review representable_missing_rule
review uncertain
validation downgrades
preview ignored fragments
preview remaining fragments
gate_released items
preview verdict counts
```

The main research measurements are:

```text
# lexical false-overlap fragments
# truly material fragments
# representable missing rules
# uncertain fragments
# items whose policy-overlap gate can be released
# items that would become committed TP/TN
# items that would become committed FP/FN
# items still blocked by another gate
```

Gold is used only in this final evaluation analysis.

## 11. Positive and negative controls

`dev-204` is the primary positive control. The solver is now `VALID`, but the
current overlap fragments concern registration-certificate timing and another
registration-related process. If the source review establishes that all current
overlap fragments govern different events, the preview should release the
policy-overlap gate.

Negative controls are fragments that express genuine query-relevant:

- prohibitions;
- exceptions;
- eligibility restrictions;
- deadlines or thresholds;
- actor/object restrictions;
- necessary conditions.

Those must classify as `affects_query`, `representable_missing_rule`, or
`uncertain`, never be silently ignored.

The four pre-gate binary false positives in the cohort are especially important
regression controls. A materiality mechanism that simply releases most gates
would expose them as committed false positives. Step 21 is successful only if
source-backed classification preserves those protective gates where the omitted
source is genuinely material.

## 12. Decision rule after Step 21

### If unrelated reviews safely release correct answers

Add a Step-22 controlled query-local materiality application path. The commit
would store the reviewed local exemption in history/manifest state without
altering the policy source or CAR, and would revalidate fragment/review/base
fingerprints before allowing a gate exemption.

### If many candidates are `representable_missing_rule`

Do not relax the gate. Route those exact fragments into a new targeted CAR
repair that receives only the missing source unit and nearby context.

### If most candidates are `affects_query` or `uncertain`

The current fail-closed overlap gate is doing useful work. Further lexical gate
tuning should stop; policy extraction/representation is the real bottleneck.

### If unrelated classifications expose false positives

The semantic review is not safe enough for automatic gate release. Keep it as a
diagnostic only or require a stronger deterministic/source-structural acceptance
criterion.

## 13. Research hypothesis

Step 21 tests whether the successful progressive-refinement pattern generalizes
from missing scenario facts to policy-completeness gates:

> verifier-localized uncertainty + exact source unit + narrow semantic review +
> fail-closed validation + dry-run measurement

The experiment is intentionally asymmetric. It is easy for a review to keep the
gate; only a source-supported `unrelated` classification can weaken one local
gate contribution. This preserves the main PolicyProof principle: a definite
solver result is trustworthy only relative to the formalized theory, while
source completeness must be established separately.
