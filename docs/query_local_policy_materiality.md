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

## 12. Measured Step-21 result

All 36 isolated materiality packs were filled and consumed in dry-run mode.
The 89 reviewed unsupported fragments were classified as:

| Relation | Fragments |
|---|---:|
| `unrelated` | 71 |
| `affects_query` | 10 |
| `representable_missing_rule` | 8 |
| `uncertain` | 0 |
| validation downgrades | 0 |
| **Total** | **89** |

At the item level, the query-local overlap gate would be fully released on
**24/36** conclusive items. Preview verdicts were:

```text
yes      21
no        2
abstain  13
```

One released item (`dev-22`) remains blocked by an independent unsupported-
question gate, so 23 items would actually become newly committed if the
materiality preview were made persistent without any additional acceptance
criterion.

The ordinary benchmark aggregate correctly remained unchanged because Step 21
is dry-run only.

### 12.1 Binary projected effect

Twenty reviewed items are binary-answer cases. Twelve of them would have their
policy-overlap gate released. Comparing the preview with held-out gold *after*
the review gives:

```text
new TP   9
new TN   1
new FP   1   (dev-132)
new FN   1   (dev-28)
```

A blanket materiality commit would therefore move the committed binary state
approximately from:

```text
TP=10 FP=2 TN=1 FN=0    11/13 correct = 0.846
```

to:

```text
TP=19 FP=3 TN=2 FN=1    21/25 correct = 0.840
```

Coverage would increase substantially, but two wrong answers would become
committed. That violates the intended fail-closed safety criterion.

### 12.2 What the materiality classifier got right

The unsafe previews are **not** evidence that the materiality classifier itself
failed. It correctly kept several known pre-gate false positives blocked:

```text
dev-19   -> affects_query -> gate retained
dev-59   -> affects_query -> gate retained
dev-281  -> affects_query -> gate retained
```

It also safely released a true-negative case (`dev-245`) and the Step-20
positive control (`dev-204`).

The failure is that source completeness and proof trust are independent. An
unsupported fragment can genuinely be unrelated while the already-computed
solver conclusion is wrong for another reason.

### 12.3 Unsafe control: `dev-132`

`dev-132` asks whether Annual Investment Allowance can still be used in the
stated purchase/loan situation. The selected formal conclusion is:

```text
may You claim AIA on these items apart from cars
```

The runner already reports that this conclusion shares no content tokens with
the question. The unsupported fragment reviewed by Step 21 is nevertheless
query-unrelated, so the materiality gate would be released and expose the
underlying pre-gate false positive.

The policy-overlap gate was acting as an accidental safety net for a **question-
target fidelity error**.

### 12.4 Unsafe control: `dev-28`

`dev-28` asks whether responsibility as a property-and-affairs deputy may be
passed to the user's brother. The selected formal target is a generated
permission sibling:

```text
may You hand over management of the account - only the Court of Protection can appoint a new deputy
```

The core diagnostics already flag:

```text
query target ... is a modal sibling, not a source-backed sink
```

and the load-bearing core rule also required audit. Step 21 correctly judged the
unsupported fragment unrelated, but releasing the policy gate would expose a
pre-gate false negative.

This is a **proof/target trust** problem, not a materiality problem.

## 13. Research conclusion from Step 21

Step 21 successfully answers one narrow question:

> Is the unsupported fragment itself material to this query?

It does **not** establish the independent claim:

> Is the definite solver conclusion trustworthy enough to commit once that
> fragment is ignored?

Therefore the correct release condition is conjunctive:

```text
all query-overlap fragments are safely reviewed unrelated
AND
question target + load-bearing proof are source-trustworthy
```

No persistent `--apply-policy-materiality` command should be added yet.
Step 21 remains diagnostic/dry-run state.

## 14. Step 22 proof trust / target fidelity

Step 22 is now implemented as a second, independent dry-run acceptance layer for
the 24 materiality-released items.

It should review two things.

### 14.1 Question-target fidelity

Check whether the natural-language question actually asks the selected formal
proposition, including:

- action identity;
- actor and object;
- modality (`may`, `must`, `must_not`);
- temporal/amount/eligibility qualifiers;
- whether a generated modal sibling is a faithful query representation;
- whether the target is merely topically related.

A lexical mismatch is a diagnostic, not an automatic failure: `dev-204` is a
known paraphrase case (`opt out of VAT` vs `cancel your registration`) and must
remain reviewable rather than being rejected by token overlap alone.

### 14.2 Load-bearing proof faithfulness

For every policy rule in the UNSAT core, check whether the compiled rule is
faithful to the source CAR/policy text:

- correct source rule/action;
- correct `enables` vs `necessary` direction;
- complete condition and polarity;
- correct modality;
- guards/exceptions/qualifiers preserved;
- no detached or synthetic rule path masquerading as source support.

The existing core-check machinery and deterministic risk reasons should be
reused rather than creating a second unrelated proof-audit vocabulary.

### 14.3 Step-22 acceptance rule

Step 22 remains dry-run only. A materiality release may preview a committed
answer only when:

```text
materiality_gate_released == true
AND target_fidelity == faithful
AND every load-bearing policy rule == faithful
```

`mismatch`, `unfaithful`, and `uncertain` remain fail-closed.

The immediate experimental goal is to retain the safe release opportunities
while keeping at least `dev-132` and `dev-28` deferred.

A successful result would recover most of:

```text
9 TP + 1 TN safe binary opportunities
```

without exposing:

```text
dev-132 -> FP
dev-28  -> FN
```

The implementation emits isolated `refine_proof_trust` packs and a combined
materiality+trust preview; there is still no persistent exemption command. Only
after that dry-run is measured should a persistent query-local exemption mechanism
be considered.

## 15. Research takeaway

The progressive-refinement sequence now exposes three distinct trust questions:

```text
scenario grounding:
    did the scenario explicitly establish a missing antecedent?

policy materiality:
    can this untranslated source fragment change the query?

proof trust / target fidelity:
    is the already-definite formal answer itself a faithful representation
    of the question and source policy?
```

These should remain separate. A positive answer to one is not evidence for the
others.

The main lesson from Step 21 is therefore:

> **Removing one conservative gate is safe only when the proof it exposes has
> been independently justified.**

## 16. Step-22 result and revised roadmap

Step 22 was measured and is not safe to apply. It blocked `dev-132` but still
released `dev-28`, and it rejected several correct TP opportunities. The projected
binary releases were 3 TP, 1 TN, and 1 FN.

The next acceptance layer is therefore Step 23, which separates deterministic proof
provenance from semantic target fidelity. The persistent materiality exemption remains
deferred until the Step-23 dry run shows no newly exposed FP/FN controls.
