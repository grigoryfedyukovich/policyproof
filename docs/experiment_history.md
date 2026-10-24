# PolicyProof / ConditionalQA Refinement Experiment History

_Last updated: 2026-10-02_

## Purpose

This document records the refinement work carried out on the PolicyProof / ConditionalQA pipeline, including the selector-pruning experiments, verifier-guided repair attempts, action-identity work, CAR/Phase-2 application lifecycle fixes, and the first fully applied refinement round. The goal is to preserve not only what was changed, but also what each experiment was meant to test, what it actually changed, and why the overall benchmark did not improve.

The main lesson is that several different questions were investigated in sequence:

1. **Can the first pass be simpler and cheaper without making reasoning less safe?** Yes.
2. **Can refinement be made selective instead of nearly universal?** Yes.
3. **Can SAT/UNSAT evidence identify the owner of a translation defect?** Partly.
4. **Can action-identity analysis directly repair the logic?** Rarely and unsafely if treated as proposition aliasing.
5. **Can identity-guided, qualifier-preserving CAR repair improve benchmark accuracy once actually applied?** Not in the first complete round. It mainly changed coverage and conservatism.
6. **What remains?** Scenario/antecedent grounding and translation coverage now look like the larger bottlenecks.

---

# 1. Baseline and progressive first-pass redesign

The binary ConditionalQA subset contains **143 yes/no items**. Before the refinement work summarized here, the important solver-level state was approximately:

```text
pre-gate:
TP=22
FP=5
TN=2
FN=1
ABSTAIN=113
```

The committed system was much more conservative:

```text
committed:
TP=10
FP=3
TN=1
FN=0

yes=13
no=1
abstain=129
```

The progressive redesign simplified the initial CAR/scenario/question passes and moved stronger reasoning/repair into later local refinement. This reduced prompt cost and unsupported first-pass material while preserving question-blind policy extraction. It also increased the number of plausible question matches, but did **not** materially increase the number of first-pass proofs. The main diagnosis was that the bottleneck moved: question targeting improved, while many matched queries still lacked enough grounded antecedent information to entail the answer.

This matters for interpreting all later experiments: many early refinement changes were designed to improve **selection and cost**, not TP/FP directly.

---

# 2. Early correctness and lifecycle fixes before refinement tuning

Several implementation problems had to be fixed before refinement results could be trusted.

## 2.1 Provenance-aware leak checking

Legitimate policy text sometimes contains the same string as a held-out answer. A strict substring firewall initially rejected such source-derived text. The leak checker was therefore made provenance-aware: it still rejects forbidden benchmark fields and real cross-phase leakage, but it does not treat deterministic policy-derived metadata or secondary repair artifacts as gold simply because they contain the same phrase.

This fixed false leak alarms without exposing gold to the model.

## 2.2 `must normally` safeguard

A deterministic CAR safeguard incorrectly downgraded hard normative phrases such as `must normally X` because of the word `normally`. The rule was changed so local hard normative force dominates the frequency qualifier when they govern the same clause. This restored source-backed obligations and exceptions that had been accidentally removed.

## 2.3 Dependency-based Phase-2 reuse

Prompt hashes and candidate universes were initially treated too strictly: harmless prompt/candidate changes could invalidate scenario/question fills even if every proposition they actually referenced remained valid. Reuse was changed to dependency-based compatibility, reducing unnecessary regeneration.

## 2.4 Query-shape and fragmentation safety

Two soundness risks were also hardened:

- ordinary yes/no questions cannot silently broaden to a weaker multi-sink `OR`/`AND` target;
- ambiguous CAR fragmentation is inspected only when it is load-bearing for a proof, rather than globally reinterpreting independent rules as conjunctions.

These fixes were about preventing false certainty, not increasing coverage.

---

# 3. Refinement selector pruning: what was tried

At the start, refinement was triggered for nearly every binary item. The next sequence deliberately tried to make refinement evidence-driven. During these steps, stable TP/FP/TN/FN was expected because the underlying CAR/scenario/question JSON and verifier semantics were intentionally left unchanged.

## 3.1 Blocking ambiguity only

Nonblocking ambiguity notes stopped triggering refinement. This produced essentially no aggregate change, showing that ambiguity arrays were not the main source of refinement volume.

## 3.2 Information-gap SAT filter

A non-firing rule was no longer automatically treated as a CAR defect when the missing prerequisite was simply absent from the scenario under open-world semantics.

```text
SAT CAR suspects:
35 items / 42 rules
    ->
16 items / 17 rules
```

The solver scores stayed unchanged. This was a success: many apparent CAR defects were ordinary missing facts.

## 3.3 Risk-gated proof-core audit

Definite answers stopped receiving an automatic proof-core audit unless the core had deterministic risk features. At that stage all surviving cores were still risky, so this produced little visible reduction. The no-op result was informative: core auditing was not the largest source of avoidable refinement.

## 3.4 Policy-overlap materiality filter

Unsupported policy fragments that were clearly descriptive/procedural stopped vetoing deontic answers solely because of topical overlap. Hard restrictions remained fail-closed.

This released several already-decided answers:

```text
yes      9 -> 13
no       0 -> 1
abstain 134 -> 129
```

The pre-gate solver state did not change. This improved committed coverage by changing a gate, not the formal theory.

## 3.5 SAT owner routing

Remaining non-firing SAT rules were routed to the likely owner:

- ordinary missing fact -> information gap, no refinement;
- scenario near-miss -> scenario refinement;
- policy-derived structural defect -> CAR refinement;
- otherwise -> no SAT refinement.

This eliminated SAT-suspect CAR refinement:

```text
16 items / 17 rules
    ->
0 items / 0 rules
```

Again, TP/FP/TN/FN stayed stable by design. The system had stopped treating `SATISFIABLE_BUT_NOT_ENTAILED` itself as proof of a CAR bug.

## 3.6 Unsupported-question relevance

Unsupported question text became actionable only when it was relevant to the selected target. This reduced some unnecessary retries but was not the dominant frontier.

## 3.7 Positive evidence for unmatched-question refinement

Unmatched questions stopped receiving a stronger question pass when the available source-backed candidates gave no plausible evidence that a better prompt could find the missing target.

```text
binary refinement packs: 128/143 -> 108/143
no-pack terminal:          15     -> 35
question refinements:      34     -> 14
```

This showed that many earlier “refinements” were repeated questioning against an unpromising vocabulary.

## 3.8 Predicate evidence for unmatched-policy refinement

Weak topical overlap was replaced by predicate/action-level evidence. Policy refinement fell while some items rerouted to question refinement:

```text
binary packs:            108 -> 104
policy refinement:        56 -> 41
question refinement:      14 -> 25
```

Across all 285 items, refinement volume fell substantially.

## 3.9 Stronger predicate/object evidence for question refinement

Question refinement was tightened again to require action/predicate structure plus distinctive object/modifier evidence rather than generic overlap such as `pay`, `account`, or `support`.

The binary refinement frontier eventually fell to roughly:

```text
95 / 143 items
```

and the full 285-item frontier to roughly:

```text
190 / 285 items
```

### Why these steps did not improve accuracy

They were not supposed to. They changed **which items deserved another LLM call**, not the already-generated formalization or solver semantics. Their success criterion was:

```text
TP / FP / TN / FN stay stable
while
refinement volume falls
```

That is what happened. These experiments improved refinement targeting and cost, but they did not test whether refinement itself could repair an item.

---

# 4. Stronger refinement classes that were attempted

After selector pruning, the remaining refinement frontier consisted mainly of:

- unsupported-policy repair;
- risky proof-core audit;
- scenario repair;
- question repair;
- SAT-counterexample-guided CAR repair;
- later, semantic action-identity analysis.

The first four are local translation/coverage repairs. The SAT CAR path was progressively reduced to zero because non-entailment alone did not establish a policy-formalization defect.

A key general lesson emerged: **local verifier evidence can identify where to inspect, but it does not itself prove how natural-language semantics should be rewritten.**

---

# 5. Action-identity refinement

Action identity was introduced for cases where the policy may contain a relevant rule under a different formal action symbol.

Example pattern:

```text
A -> may_get_time_off
query = may_take_time_off
```

This is different from a missing antecedent. The condition can be satisfied while the rule produces a semantically related but formally distinct sink.

The SAT witness was used only as localization evidence. It did **not** decide that two action phrases were equivalent.

## 5.1 Raw and effect-relevant frontiers

The raw action-identity frontier contained:

```text
249 pairs / 74 items
```

Step 16 reduced it to effect-relevant candidates:

```text
65 pairs / 28 items

34 alternate_sink
31 detached_restriction
```

Binary subset:

```text
49 pairs / 18 items
```

The two candidate types were intentionally asymmetric:

- `alternate_sink` required direct premise entailment, compatible modality, and predicate/action structure;
- `detached_restriction` looked for restrictions that could already matter to the current premise.

## 5.2 Semantic review results

All 65 pairs were reviewed. The classifications were:

| Classification | Pairs |
|---|---:|
| `equivalent_proposition` | 2 |
| `same_action_family` | 0 |
| `same_action_constrained` | 34 |
| `distinct_action` | 23 |
| `uncertain` | 6 |
| **Total** | **65** |

Only **2/65** were judged safe proposition-level equivalences.

## 5.3 Dry-run logical effect

Only two hypothetical equivalence rewrites changed the verifier result:

```text
dev-145: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-240: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

`dev-145` had binary gold `no`, so the apparently natural alias would have created a false positive.

### Why direct action aliasing did not work

Surface/action equivalence is not enough to justify Boolean proposition equivalence. A shared action phrase may carry different temporal, actor, object, payment-method, eligibility, or exception scope. One of only two useful-looking aliases was already harmful.

The action-identity mechanism was therefore reinterpreted as a **diagnostic** rather than an inference rule.

---

# 6. Qualifier-preserving CAR repair from constrained identity

The most useful action-identity result was the **34 `same_action_constrained` pairs**. These represented the same broad action family with distinctions that must remain explicit.

Binary cases included:

```text
dev-38   5 pairs
dev-40   5
dev-58   5
dev-60   1
dev-61   1
dev-78   1
dev-202  2
dev-217  2
dev-231  1
dev-281  1
```

Important examples:

- `dev-202`: general Corporation Tax payment vs restrictions on payment method;
- `dev-281`: permission to complain vs a usual 12-month complaint restriction.

These were routed to targeted CAR repair with explicit instructions to preserve qualifiers instead of aliasing propositions.

At that stage, committed false positives included:

```text
dev-47
dev-202
dev-281
```

The fact that `dev-202` and `dev-281` were independently routed to constrained repair looked promising.

---

# 7. The 110 accumulated `refine_car` packs and the first false negative conclusion

Across several runs, **110 isolated `refine_car` packs** were accumulated and filled.

The benchmark was rerun with `--refine-bundle`, and the headline metrics did not move. Initially that looked like evidence that CAR refinement had failed.

It had not been tested yet.

Inspection showed that `--refine-bundle` regenerated/refined the frontier but did **not** apply the filled CAR answers. The logs explicitly instructed:

```text
fill refine_car.json
then --apply-refine-car
```

followed by rebuilt Phase-2 fills and `--apply-refine-all`.

### Lesson

An unchanged benchmark after `--refine-bundle` was an execution-stage artifact, not an experimental result. We had to separate:

```text
refinement generation
from
refinement application
```

before drawing conclusions about refinement efficacy.

---

# 8. Refinement lifecycle failures discovered during real application

The first attempt to apply the refinements exposed runner/lifecycle problems rather than semantic results.

The 285 items partitioned into deterministic control-flow paths including:

- items with nothing current to apply;
- semantic no-op CAR fills treated as hard errors;
- stale `refine_action_identity.json` files rejected as unsupported;
- changed CARs missing required rebuilt Phase-2 fills;
- a small number of partially promoted bundles.

This made the aggregate mostly `incomplete` and unusable as a benchmark result.

The lifecycle was fixed so that:

1. `--apply-refine-car` persistently emits and validates both `refine_scenario` and `refine_question` prompt/JSON/ZIP packs;
2. auxiliary action-identity artifacts are archived rather than blocking `--apply-refine-all`;
3. semantic no-op refinement is a successful reviewed no-op, not an exception;
4. empty/no-op bulk application continues into a normal verifier pass instead of producing incomplete logs;
5. partially promoted bundles can be restored from `refinement_history` with a backup-first recovery utility.

After this fix, **41 CAR changes** produced exactly:

```text
41 refine_scenario ZIPs
41 refine_question ZIPs
```

for **82 Phase-2 packs**, and the scenario/question ID sets matched exactly.

This was the first point at which the CAR experiment could actually be completed.

---

# 9. First fully applied CAR + Phase-2 refinement round

The 82 rebuilt Phase-2 packs were filled and the 41 changed-CAR bundles were committed with `--apply-refine-all`. A clean all-285 measurement was then run.

## 9.1 Before applied refinement

```text
Aggregate:
status:              abstain 247, ok 37, fail 1
score:               ABSTAIN 247, MISMATCH 24, FP 3, TP 10, TN 1
solver checks:       UNSAT 212, SAT/SAT 73
question matched:    False 139, True 146
policy-overlap gate: 73
question unmatched:  139
question unsupported:145
unsupported policy:  4320
scenario unsupported:1
mean unsupported CAR:28.0%

Binary committed:
TP=10 FP=3 TN=1 FN=0
accuracy among committed = 11/14 = 0.786

Binary pre-gate:
TP=22 FP=5 TN=2 FN=1 ABSTAIN=113
```

## 9.2 After applied refinement

```text
Aggregate:
status:              abstain 251, ok 33, fail 1
score:               ABSTAIN 251, MISMATCH 22, FP 2, TP 9, TN 1
solver checks:       UNSAT 224, SAT/SAT 60, none 1
question matched:    False 152, True 132, none 1
policy-overlap gate: 60
question unmatched:  152
question unsupported:158
unsupported policy:  4264
scenario unsupported:45
mean unsupported CAR:27.6%

Binary committed:
TP=9 FP=2 TN=1 FN=0
accuracy among committed = 10/12 = 0.833

Binary pre-gate:
TP=22 FP=6 TN=2 FN=1 ABSTAIN=112
```

## 9.3 Why the apparent accuracy increase is not a real improvement

Committed accuracy increased from:

```text
11/14 = 78.6%
```

to:

```text
10/12 = 83.3%
```

but committed coverage fell from **14** binary answers to **12**, and the number of correct committed answers fell from **11 to 10**.

The main transitions were:

| Item | Before | After | Interpretation |
|---|---|---|---|
| `dev-281` | FP | ABSTAIN | removed a false positive by becoming more conservative |
| `dev-231` | TP | ABSTAIN | lost a correct answer by the same conservative mechanism |

Both remain `VALID` before the final gate. `dev-281` is still a pre-gate FP and `dev-231` is still a pre-gate TP. Both are now blocked by:

```text
unsupported policy fragment overlaps queried action
```

So the underlying reasoning error in `dev-281` was **not repaired**; the system merely stopped committing it.

At the same time, pre-gate false positives increased:

```text
FP: 5 -> 6
```

with `dev-132` appearing as a new pre-gate FP that is also hidden by the overlap gate.

The two original committed FPs:

```text
dev-47
dev-202
```

remain committed false positives.

`dev-202` is especially informative: its attempted CAR refinement was effectively a no-op, so the identity/CAR branch did not repair it.

---

# 10. Downstream coverage became more conservative, not more complete

Some policy-level diagnostics improved slightly:

```text
unsupported policy total: 4320 -> 4264
mean unsupported CAR:      28.0% -> 27.6%
policy-overlap warnings:      73 -> 60
```

But downstream translation coverage became worse:

```text
question unmatched:          139 -> 152
question unsupported:        145 -> 158
scenario unsupported total:    1 -> 45
scenario-unsupported gate:      0 -> 9
```

The three Gift Aid cases we particularly hoped might improve:

```text
dev-38
dev-40
dev-58
```

remain `SATISFIABLE_BUT_NOT_ENTAILED` abstentions and now carry scenario-unsupported gating material.

### Interpretation

The applied refinement round did not add the missing entailment structure. It reduced some policy-level unsupported material while making downstream translators more cautious. The observed metric gain was therefore primarily **selective abstention**, not better proof construction.

---

# 11. `dev-224`: one post-refinement pipeline failure

The post-refinement aggregate initially reached the solver on only **284/285** items. `dev-224` failed before verification.

The refined question JSON contained:

```text
ambiguities: ["plain string ..."]
```

where the schema expected an ambiguity object. Pydantic correctly produced a validation error. The repair path then serialized that error with Pydantic's JSON representation, which includes a framework documentation field named:

```text
url
```

The benchmark leak firewall intentionally forbids any nested `url` field in LLM payloads, so the question-repair call was rejected before it ran:

```text
Question encoding failed schema validation
Attempting Phase 2b repair pass
Question repair also failed:
... contains held-out field $.validation_error[0].url
```

This was a pipeline bug, not a semantic benchmark outcome.

## 11.1 Sanitization fix

All repair payloads now project Pydantic validation diagnostics to only:

```json
{
  "loc": [...],
  "msg": "...",
  "type": "..."
}
```

and explicitly drop framework/raw fields such as:

```text
url
input
ctx
```

This is implemented once in `_safe_validation_error_details(...)` and used at all five repair-payload construction sites.

A regression test reproduces the `dev-224` shape (`ambiguities` containing a plain string), confirms that ordinary Pydantic JSON contains `url`, confirms the sanitized form does not, and verifies that the benchmark leak guard accepts the repair payload.

The fix does not weaken the leak firewall; it removes irrelevant framework metadata before the firewall sees the repair diagnostics.

---

# 12. What actually worked

Several parts of the research program were useful even though benchmark accuracy did not improve.

## Selector pruning worked

Refinement became much more targeted. In particular:

```text
SAT CAR suspects:
35/42 -> 16/17 -> 0/0
```

and binary refinement volume fell from almost every item to a substantially smaller evidence-backed frontier.

This reduced unnecessary LLM work and stopped confusing ordinary open-world uncertainty with a formalization defect.

## Progressive first-pass simplification worked

The first pass became cheaper, more source-faithful, and less structurally risky while retaining comparable solver-level behavior.

## Action identity worked as a diagnostic

The 65-pair review showed empirically that most apparent action overlap is **not** proposition equivalence:

```text
2 equivalent
34 same-action constrained
23 distinct
6 uncertain
```

That is useful evidence against global fuzzy action merging.

## Lifecycle hardening worked

The split application workflow now distinguishes generation, preview, downstream rebuild, and atomic commit. The 41 changed CARs successfully generated both persistent Phase-2 pack sets, allowing the first actual refinement-efficacy experiment to run.

---

# 13. What did not work, and why

## 13.1 More selector tuning did not improve answers

Because selector tuning changed only who received another call. It improved cost/frontier quality but could not change the current proof until refinement outputs were actually consumed.

## 13.2 SAT-counterexample CAR repair was too broad

A non-firing rule often reflected an unknown input, not a broken policy translation. This path was correctly pruned to zero rather than forced to produce edits.

## 13.3 Proposition-level action aliasing was unsafe

Only 2/65 reviewed pairs looked equivalent, and one of two dry-run logical changes would have created a false positive. Semantic similarity cannot safely be treated as Boolean identity.

## 13.4 Qualifier-preserving CAR repair did not fix the key logical errors

Once applied for real, it removed one committed FP only by causing abstention, lost one TP by the same mechanism, left `dev-47` and `dev-202` as FPs, and increased pre-gate FPs from 5 to 6.

The formal theory therefore did not become more accurate on the binary benchmark.

## 13.5 Rebuilt Phase-2 translation became more conservative

Scenario/question unsupported and unmatched counts increased. This indicates that stronger rebuilding often recognized uncertainty rather than grounding the missing antecedent needed for proof.

## 13.6 The remaining problem is not primarily action naming

The earlier blocker analysis already suggested that many SAT cases are dominated by:

```text
open inputs
scenario near-misses
complex unresolved antecedents
```

The applied refinement result strengthens that conclusion. Cleaning CAR/action identity did not unlock those cases.

---

# 14. Research conclusion from the refinement program

The current evidence supports the following interpretation:

> **Action identity is useful primarily as a diagnostic mechanism for detecting over-collapsed or under-qualified CAR actions, not as a logical aliasing rule. Qualifier-preserving CAR refinement can make the system more conservative, but in the first fully applied round it did not improve solver-level binary accuracy and reduced committed coverage.**

The experiment also separates two kinds of “no result” that should not be conflated:

1. **Selector-pruning no result:** expected, because those experiments were optimizing when to refine, not the theory itself.
2. **Applied-refinement no result:** substantive. Once 41 changed CARs and 82 rebuilt Phase-2 packs were actually applied, correct committed answers decreased from 11 to 10 and pre-gate FPs increased from 5 to 6.

Therefore the action-identity/CAR-refinement branch is now sufficiently explored for this benchmark.

---

# 15. Next branch: scenario / antecedent grounding

After rerunning `dev-224` with the sanitization fix to restore a clean **285/285** measurement, the next research branch should focus on **scenario/antecedent grounding**.

The target failure mode is no longer:

```text
"the right action exists under the wrong symbol"
```

but more often:

```text
"the right rule exists, but one or more of its required facts are not faithfully grounded from the scenario/policy chain"
```

The next branch should therefore distinguish at least:

- explicit scenario fact missed by translation;
- paraphrase/near-match to a policy antecedent;
- derived antecedent that should come from another policy rule;
- genuinely open information that must remain unknown;
- complex antecedent/exception structure that the current propositional translator cannot faithfully ground.

A useful acceptance criterion is not merely “more matched questions”. It should measure whether grounding changes:

```text
SATISFIABLE_BUT_NOT_ENTAILED -> VALID/INVALID
```

without increasing FP/FN or manufacturing facts that are not explicit/entailed.

---

# 16. Current checkpoint

Before moving on:

1. keep the applied-refinement results above as the endpoint of the CAR/action-identity branch;
2. rerun `dev-224` after the validation-error sanitizer;
3. regenerate the clean aggregate only to confirm `solver reached = 285/285`;
4. do not continue tuning action-identity selectors based on this same dev set;
5. begin the scenario/antecedent-grounding branch from the repaired post-refinement state or from a clearly recorded restored baseline, depending on the experimental comparison being run.

The main historical takeaway is:

> We successfully made refinement selective and operational, but the first complete refinement round did not improve the underlying binary reasoning. The remaining frontier is dominated by grounding and antecedent coverage, so further CAR/action-identity tuning is unlikely to be the highest-value next step.

---

# 17. Step 19 — scenario / antecedent grounding branch

The next branch was started after the first fully applied CAR/action-identity refinement round failed to improve solver-level binary reasoning. The branch intentionally does **not** broaden action identity or rerun generic whole-scenario repair. Instead it asks whether the SAT frontier contains missing antecedent literals that the original scenario actually states but `scenario.json` failed to ground.

## 17.1 Starting blocker distribution

Re-parsing the 285 post-refinement logs with the existing SAT-blocker diagnostics (284 solver-reached; `dev-224` still failed at the separate offline question-repair hop) gave:

```text
SATISFIABLE_BUT_NOT_ENTAILED items : 60
items with direct SAT blockers     : 57
open_input blockers                : 62
scenario_near_miss blockers        : 17
policy_derived blockers            : 0
explicit contradictions            : 3
complex unresolved terms           : 8
```

The 17 `scenario_near_miss` blockers occurred on 16 items. This supported a deliberately narrow first experiment: review those near misses only. The much larger `open_input` population remains ordinary open-world silence and does not justify another LLM call by itself.

Manual inspection also showed that the old lexical `scenario_near_miss` label was not precise enough to be treated as truth. Some candidates were genuine paraphrases, but others merely shared topic words while differing in a material duration, threshold, eligibility status, causal claim, or required prior step. This explains why routing such signals directly into a generic `refine_scenario` call was too coarse.

## 17.2 New isolated grounding review

The runner now emits an auxiliary:

```text
refine_scenario_grounding.prompt.txt
refine_scenario_grounding.json
```

only when a matched SAT/non-entailed conclusion has a direct-rule dependency classified as `scenario_near_miss`.

Each candidate is identified by the missing `(symbol_id, desired polarity)` and carries the direct target rule ids, dependency location (`antecedent`, `guard`, or `exception`), a human-readable proposition, and the scenario sentences that triggered the lexical near-miss proposal. Duplicate blockers shared by multiple target rules are collapsed.

The external reviewer receives the scenario and those policy-derived candidates, but **not** the question, gold answer, gold evidence, or desired solver verdict. It must classify each candidate as:

```text
entailed
contradicted
not_stated
uncertain
```

The distinction is intentionally stricter than lexical overlap. Thresholds, dates, durations, actors, objects, eligibility statuses, causal relations, prior procedural steps, exceptions, and similar qualifiers must all be preserved. `entailed` and `contradicted` additionally require an exact quotation from the scenario. If the quotation is absent or invented, the runner downgrades that row to `uncertain` rather than accepting the fact.

## 17.3 Dry-run only

Validated grounding decisions are not committed to `scenario.json` in Step 19.

For an in-memory preview:

```text
entailed     -> add the requested literal
contradicted -> add the opposite literal
not_stated   -> add nothing
uncertain    -> add nothing
```

A reviewed assignment that conflicts with an already explicit premise literal is not added. The verifier is rerun against the temporary premise and the runner records:

```text
added literal count
conflict count
old finding -> preview finding
```

This makes the first experiment falsifiable before introducing another application lifecycle. If the near-miss reviewer mostly returns `not_stated`, the correct conclusion is that the remaining information is genuinely absent rather than that scenario translation needs to become more aggressive.

## 17.4 Lifecycle and measurement support

`refine_scenario_grounding` is treated like the action-identity review: it is auxiliary verifier state, not a promotable base phase. Stale generations are archived, `--apply-refine-car` retires obsolete grounding reviews before rebuilding Phase 2, and `--apply-refine-all` archives a current filled grounding review instead of rejecting it as an unknown refinement file.

The log summarizer now parses grounding frontier size, review classifications, validation downgrades, dry-run added literals/conflicts, and verifier transitions. The detailed design and experimental decision rule are in:

```text
docs/scenario_antecedent_grounding.md
```

## 17.5 Experimental decision rule

The next run should freeze the current CAR/action-identity logic and evaluate only this grounding review:

1. run `--refine-bundle` over all 285 items;
2. collect the emitted `dev-*_refine_scenario_grounding.zip` packs;
3. fill only those packs;
4. put the completed JSONs back into the corresponding bundles;
5. rerun `--refine-bundle` without applying the grounding decisions;
6. summarize classification counts and dry-run verifier transitions.

Interpretation:

- mostly `not_stated` / `uncertain` → the remaining SAT frontier is genuinely missing information; stop strengthening scenario translation;
- many `entailed` but `SAT -> SAT` → scenario recall is real but another blocker remains, so move to multi-hop/complex antecedents;
- useful `SAT -> VALID/INVALID` transitions without harmful gold-side changes → scenario grounding deserves a controlled commit path;
- many `contradicted` reviews → the larger issue is whether the policy encoding can derive definite negative answers from explicitly false sufficient conditions, not scenario recall itself.

---

# 18. Step 19 result and Step 20 controlled scenario-grounding application

## 18.1 What the grounding review actually found

The Step-19 selector emitted 16 isolated grounding packs. The 17 raw
`scenario_near_miss` blocker occurrences collapsed to 16 unique
`(symbol_id, desired polarity)` candidate facts.

After the 16 packs were filled and rerun in dry-run mode:

```text
entailed      = 2
contradicted  = 2
not_stated    = 12
uncertain     = 0
downgraded    = 0
conflicts     = 0
```

Only two reviews changed the verifier:

```text
dev-120: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-204: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

Both are gold-YES cases, although gold was not part of candidate generation or
review. `dev-120` grounded the scenario's explicit inability to afford the
relevant payment. `dev-204` grounded the scenario quantity against the existing
threshold antecedent. These are the first refinement results in this sequence
that recover additional true-positive entailments rather than merely changing
coverage/gating.

Two other candidates (`dev-153`, `dev-217`) were explicitly contradicted by the
scenario but remained SAT after adding the opposite literal. That is not a
failure: falsifying a sufficient route does not prove the queried proposition
false. The remaining 12 candidates were `not_stated`, confirming that most
lexical near misses are genuine information gaps and should not be promoted by a
more aggressive scenario translator.

The ordinary aggregate remains unchanged at this stage because Step 19 is
strictly dry-run-only:

```text
committed: TP=9 FP=2 TN=1 FN=0
pre-gate : TP=22 FP=6 TN=2 FN=1 ABSTAIN=112
solver reached: 284/285
```

The persistent 284/285 issue remains the separate `dev-224` offline
question-repair compatibility problem, not a scenario-grounding failure.

## 18.2 Why a commit path is now justified

The branch met the predeclared decision rule: a small evidence-backed subset of
near misses changed SAT to a definite proof, while most candidates were rejected
as not stated and no review had to be downgraded for fabricated evidence.

The commit path must not overfit to those successful verifier transitions.
Therefore Step 20 commits **all** source-valid `entailed`/`contradicted`
decisions and commits none of the `not_stated`/`uncertain` decisions. The
`SAT -> VALID` transition is an evaluation measurement, not an acceptance gate.

## 18.3 Step 20 implementation

A new CLI action was added:

```text
--apply-scenario-grounding DIR
```

The Step-20 dry-run preview now fingerprints:

```text
source scenario text
formalize_car.json
scenario.json
question.json
refine_scenario_grounding.json
candidate set
```

and stores the exact validated candidate/decision set. Application aborts before
mutation if any base phase, source scenario, review, or candidate fingerprint is
stale. Exact evidence is validated again, and a premise conflict is a hard
failure.

Accepted literals are folded into the existing `scenario.json/premise` only.
The full prior base generation and the consumed review are archived under the
next `refinement_history/round-NNNN`, so the change can be restored with the
existing recovery utility. If the premise changes, all visible query-guided
refinement packs are archived as stale because their target selection was made
against the old premise/verifier state; a later refinement run must regenerate
any still-justified work.

A reviewed batch containing no new literal is a successful no-op and is still
recorded in history. The application criterion never uses the gold answer and
never filters on whether the dry-run improved the verifier.

After committing, the CLI runs an ordinary consume/verify pass rather than
immediately entering another refinement round. This provides a clean adaptive
post-grounding measurement and avoids regenerating the same reviewed
`not_stated` candidates in the same command.

## 18.4 Next measurement

Install Step 20, rerun the 16 filled grounding reviews once so their previews
are regenerated under the new freshness schema, then run
`--apply-scenario-grounding` on those same 16 bundles.

The predicted logical effect from the dry-run is that `dev-120` and `dev-204`
will move from SAT/non-entailed to VALID. Whether each becomes a *committed*
answer still depends on independent policy/question/scenario gates; in
particular, a solver improvement must not bypass a separate policy-incompleteness
gate.

The decisive measurement is therefore both:

```text
pre-gate TP/FP/TN/FN and ABSTAIN
committed TP/FP/TN/FN and answer coverage
```

plus item-level transitions for all four accepted grounding facts, not only the
two successful dry-runs.

---

# 19. Step 21: Query-local unsupported-policy materiality

After the controlled scenario-grounding commit, the benchmark improved from
`TP=22` to `TP=24` pre-gate and from `TP=9` to `TP=10` committed, with no new
FP/FN regression. `dev-204` became `VALID` but stayed deferred because retained
unsupported policy text still strongly overlapped its queried cancellation
proposition.

This motivates a new branch: determine whether each exact unsupported fragment
that triggers the policy-overlap gate is actually capable of changing the
resolved query. The branch does **not** relax unsupported-policy handling
globally and does not modify the solver theory.

## 19.1 Initial frontier

The Step-20 aggregate contains 60 policy-overlap gates:

```text
VALID                           34
INVALID                          2
SATISFIABLE_BUT_NOT_ENTAILED    22
IMPOSSIBLE_PREMISES              2
```

Step 21 begins only with the 36 conclusive (`VALID`/`INVALID`) items, because a
query-local gate review can actually change commitment there. The remaining 24
items cannot become committed merely by removing this gate and therefore do not
justify another semantic review yet.

Twenty of the 36 conclusive items are binary-answer cases. Their current
pre-gate labels are 14 TP, 4 FP, 1 TN, and 1 FN. Those labels are evaluation
metadata only and are not included in the review prompts.

## 19.2 Review design

Step 21 adds an isolated auxiliary phase:

```text
refine_policy_materiality.prompt.txt
refine_policy_materiality.json
```

Candidates are exactly the unsupported fragments already selected by the
existing `unsupported_fragments_overlapping_query` gate. The reviewer receives
the exact unsupported text, its retention reason, bounded neighboring policy
context, and the resolved formal query proposition. It does not receive the
benchmark gold answer, desired verdict, question text, or scenario text.

Each fragment is classified as:

```text
affects_query
unrelated
representable_missing_rule
uncertain
```

Only `unrelated` is allowed to disappear from the query-local overlap set in the
dry-run. Every other classification remains fail-closed. Non-uncertain decisions
require an exact source-context quotation; invalid evidence is downgraded to
`uncertain`.

## 19.3 Dry-run effect

No live source/CAR/translation file changes. The runner recomputes only the
answer-layer gate with reviewed `unrelated` fragments excluded from this one
query. It records:

```text
ignored fragments
remaining fragments
representable missing-rule fragments
gate released or retained
preview yes/no/abstain
remaining independent gate reasons
```

The generic unsupported-policy CAR fallback is paused for this conclusive cohort
until materiality review distinguishes false lexical overlap from a true missing
rule. A `representable_missing_rule` decision remains blocked and becomes a
principled future CAR-repair target.

The lifecycle treats policy-materiality reviews as auxiliary verifier state:
stale generations are archived, CAR preview/Phase-2 rebuilds retire them, and
`--apply-refine-all` archives them rather than treating them as promotable base
JSON. Step 21 deliberately has no application command.

## 19.4 Decision criterion

The next measurement should determine whether source-backed `unrelated`
classifications recover correct committed answers without exposing current
pre-gate false positives. `dev-204` is the primary positive control; genuine
unsupported restrictions/exceptions are negative controls. Only after the
full dry-run transition table is known should a persistent query-local gate
exemption be considered.


## 19.5 Step-21 measured materiality result

All 36 materiality packs were filled and consumed in dry-run mode. Across 89
exact gating fragments the reviews were:

```text
unrelated                    71
affects_query                10
representable_missing_rule    8
uncertain                     0
validation downgrades         0
```

The policy-overlap gate would be fully released on 24/36 items. Preview
verdicts were 21 yes, 2 no, and 13 abstain. One released item (`dev-22`) still
had an independent unsupported-question gate.

Among the 20 binary cases, 12 gates would be released. Gold-conditioned
*evaluation only after review* shows the projected newly committed outcomes:

```text
9 TP
1 TN
1 FP  (dev-132)
1 FN  (dev-28)
```

So Step 21 is not safe to commit directly. It substantially increases coverage,
but would expose two wrong conclusive solver results.

The important diagnosis is that the materiality judgments themselves are not
the main failure. They correctly retained gates for `dev-19`, `dev-59`, and
`dev-281`, and safely released cases such as `dev-204` and `dev-245`.
`dev-132` is instead a question-target fidelity problem, while `dev-28` uses a
risky modal-sibling/core path. The policy gate was accidentally shielding those
independent formalization defects.

Therefore Step 21 remains dry-run only. No persistent materiality exemption is
applied.

# 20. Step 22: Proof trust and question-target fidelity

The next experiment adds an independent acceptance layer on top of Step-21
materiality. It is evaluated only where the materiality preview fully releases
the policy-overlap gate.

A preview may expose the solver verdict only when both are true:

```text
question target is source-faithful to the natural-language question
AND
all load-bearing policy rules in the proof are faithful to source
```

The review must remain gold-blind. The question text may be used because this is
a post-verification query-guided audit, but benchmark answer/evidence labels are
not supplied. Policy-rule review uses the source policy and the exact UNSAT-core
rules/CAR atoms.

The branch should reuse existing deterministic diagnostics (question lexical
relevance, source-backed-vs-modal-sibling target status, core-rule risk reasons)
as localization signals, not as automatic truth judgments. In particular,
`dev-204` demonstrates that lexical mismatch alone cannot reject a target: “opt
out of VAT” is a valid paraphrase of cancelling VAT registration.

Step 22 remains dry-run only. The primary safety controls are:

```text
dev-132: materiality releases, but target fidelity should fail/uncertain
dev-28 : materiality releases, but target/core trust should fail/uncertain
```

while safe opportunities such as `dev-204` and `dev-245` should remain eligible
when their source-backed proof is judged faithful.


## 20.1 Step-22 implementation

Step 22 is implemented as a dry-run-only auxiliary phase:

```text
refine_proof_trust.prompt.txt
refine_proof_trust.json
proof_trust_preview.json
```

It is emitted only for Step-21 items whose filled materiality review fully releases
the query-local policy-overlap gate. On the measured Step-21 frontier this is
expected to be 24 items.

The audit independently checks question-target fidelity and every load-bearing
policy rule in the UNSAT core. Exact source evidence is required; invalid evidence
is downgraded to `uncertain`. A combined preview releases the policy gate only when
materiality is fully unrelated **and** target/core trust are all faithful.

As part of this work, the core-rule-to-CAR mapper was corrected for Boolean-tree
conditions: `compose_envelope_from_atoms` names those rules with the literal
`Boolean condition`, while the old mapper expected a condition label and therefore
incorrectly marked many load-bearing rules as unmappable.

The branch remains diagnostic. No persistent proof-trust/materiality exemption is
applied until the 24 reviews are filled and the safety controls (`dev-132`,
`dev-28`) are shown to remain deferred without unnecessarily losing safe cases such
as `dev-204` and `dev-245`.

# 21. Step 22 measured result and Step 23 redesign

## 21.1 Step-22 result

The 24 materiality-release candidates were reviewed with the Step-22 combined
question-target/core trust audit. Results:

```text
target: faithful 17, mismatch 7
core:   faithful 12, unfaithful 12, uncertain 0
trusted items: 10/24
preview: yes 8, no 2, abstain 14
```

On the binary subset, Step 22 would release:

```text
TP: dev-6, dev-204, dev-244
TN: dev-245
FN: dev-28
```

It successfully keeps `dev-132` deferred, but still exposes the wrong `dev-28`
NO and over-prunes several correct TP opportunities. Consequently Step 22 remains
dry-run only.

Two independent causes were identified:

1. **Core provenance was being treated as a semantic review problem.** Many rules
   can be traced deterministically through compiler metadata; asking an LLM to
   re-establish that lineage creates avoidable false uncertainty.
2. **Target fidelity for modal siblings was too coarse.** `dev-28` demonstrates
   that a generated `may_X` sibling can share words with a source prohibition
   while `X` itself contains swallowed actor/scope/restriction language that does
   not faithfully represent the natural-language question.

## 21.2 Step-23 implementation

Step 23 separates the two concerns.

### Deterministic proof provenance

For every load-bearing policy rule, the runner now records and checks:

```text
verifier rule id
raw CAR atom index
full compiler rule name
CAR relation vs Rule.source_relation
CAR action modality vs Rule.source_outcome
Rule.source_condition / Rule.source_outcome
Rule.provenance span ids
```

The core is trusted only when all load-bearing policy rules pass these deterministic
checks. The audit also fixes the long-rule-name mapping bug: expected rule names are
no longer truncated to 80 characters.

### Target-only semantic fidelity

A new isolated phase is emitted:

```text
refine_target_fidelity.prompt.txt
refine_target_fidelity.json
```

It receives the question/scenario, policy source, selected target, source-backed
modal family, governing rule context, and structural scope cues. It does not receive
gold, desired verdict, materiality classification, or solver correctness labels.

The review classifies only:

```text
faithful | mismatch | uncertain
```

with exact question and policy evidence for non-uncertain decisions.

### Step-23 dry-run rule

```text
release policy-overlap gate only if:
  materiality gate fully released
  AND deterministic proof provenance trusted
  AND target fidelity faithful
```

No live policy/CAR/question/scenario files or gates are changed. The next experiment
should fill the new target-fidelity packs and rerun the same `--refine-bundle` pass.
The success criterion is zero newly exposed binary FP/FN controls, specifically
keeping `dev-132` and `dev-28` deferred while retaining safe opportunities such as
`dev-6`, `dev-204`, `dev-244`, and `dev-245`.

# 22. Independent Step-23 audit and Step-24 consolidation

An independent audit of the Step-23 code/docs changed the next action. It correctly
identified that the original deterministic provenance check mostly compared CAR
metadata with compiler metadata derived from the same CAR, that Step-22 core semantic
faithfulness had dropped out of the release rule, and that the named Step-23 controls
had become development examples rather than unbiased evaluation cases. We therefore
did **not** add a persistent policy-release command.

The measured Step-23 dry run had 24 materiality-release candidates: provenance was
trusted for 9, target fidelity was faithful for 12, and 6 passed the combined preview.
On binary items only `dev-6` and `dev-204` passed; `dev-28` and `dev-132` remained
blocked. Those outcomes are retained as development diagnostics, not held-out evidence.

Step 24 consolidates the branch. The CAR safeguard now rejects action labels that
swallow restrictions such as `apart from` or a punctuation-delimited `only/...`
clause. The monolithic compiler records exact source lineage on every emitted rule
(`source_atom_index`, exact `source_quote`, exact span offsets, and
`source_transform`). Proof-lineage validation checks those fields against the current
policy text. The existing `core_check` source-semantic review is load-bearing again
and is automatically requested for materiality-release candidates. The separate
Step-23 target-fidelity runtime is retired; a narrow deterministic target-structure
check rejects source action identities that still contain embedded scope.

The consolidated release condition remains dry-run only:

```text
materiality released
AND exact compiler/source lineage
AND clean source-backed target structure
AND every load-bearing core rule reviewed faithful against source
```

Before any apply path, freeze this condition and evaluate it on a pre-registered
held-out item set. All repeatedly inspected controls are excluded from the fresh
estimate. Report release precision/recall and confidence intervals, plus a
fully-deterministic baseline. See `docs/step24_consolidation_and_heldout_protocol.md`.

<!-- step24-2026-10-06-controlled-car-commit -->
# 23. Step-24 controlled CAR commit after frontier cleanup (2026-10-06)

After sanitizing stale refinement state and regenerating an authoritative
manifest-defined frontier, the current workload contained 86 isolated packs:

```text
core_check:                  14
refine_car:                   7
refine_policy_materiality:   19
refine_question:             41
refine_scenario_grounding:    5
total:                       86
failures:                     0
```

All current packs were filled. The seven current CAR reviews were then handled
separately through `--apply-refine-car`, using the manifest rather than
historical sibling ZIP files. Four were semantic no-ops (`dev-34`, `dev-62`,
`dev-188`, `dev-217`). Three changed the formalized policy and therefore
required fresh Phase-2 rebuilds: `dev-3`, `dev-236`, and `dev-255`.

The six fresh Phase-2 scenario/question files were filled and the three batches
were committed with `--apply-refine-all`. All three CAR promotions succeeded.
`dev-3` changed CAR and scenario while its question stayed semantically
unchanged; `dev-236` and `dev-255` changed CAR, scenario, and question.

The immediate adaptive post-commit runs produced no committed benchmark gain:

```text
dev-3    gold=yes  -> ABSTAIN
dev-236  gold=yes  -> ABSTAIN
dev-255  gold=no   -> ABSTAIN
```

These are adaptive item-local runs and must not be treated as a new corpus-level
accuracy measurement.

## What the three cases show

### `dev-3`: remaining bottleneck is scenario evidence, not CAR syntax

The solver still has an open-input blocker for the eligibility rule requiring
severe disability and vaccine causation. The scenario describes symptoms but
does not explicitly establish the formal severe-disability/cause proposition.
The strict gate also sees unsupported policy/scenario overlap. The fresh run
emitted another CAR-repair pack, but repeatedly rewriting CAR cannot manufacture
missing scenario facts. This item is evidence against continuing generic CAR
repair as the default response to every abstention.

### `dev-236`: scenario grounding remains the actionable branch

The committed rewrite still abstains, but the verifier now exposes one
scenario-grounding candidate. This is exactly the failure class targeted by the
Step-19/20 grounding mechanism and should be handled there before another CAR
rewrite is considered. The run also selected an unsupported witness-related
policy fragment as overlapping the pension-bank-account query; this is a useful
materiality/overlap diagnostic and should not by itself justify another CAR
rewrite.

### `dev-255`: factual-status questions expose a representation boundary

The question asks whether the person *counts as an agency worker*. The current
policy vocabulary contains normative permissions, duties, and prohibitions, but
no source-backed factual status predicate equivalent to `is_an_agency_worker`.
The question translator therefore remains unmatched and the strict gate
abstains. This is not primarily a CAR-repair failure. Under the current
normative-heads-only design it is a principled abstention; answering such cases
would require an explicit extension for descriptive/status heads rather than a
query-local workaround.

## Updated interpretation

The controlled round reinforces the existing Step-24 conclusion: refinement is
now mostly finding representation and grounding boundaries rather than simple
missing CAR rewrites. Of seven current CAR reviews, only three changed policy
semantics, and none of those three changes yielded an immediate committed
answer. More adaptive CAR cycling is therefore low priority.

The next meaningful experiment is to stabilize the current manifest-defined
frontier and then run an ordinary 285-item measurement with no apply/refinement
flag. Only that ordinary run should be compared with the stable benchmark
checkpoint.


# 24. Source-first decision development pilot (0.12.15)

The next architecture experiment bypasses the legacy CAR output inventory when
defining a question goal. A fixed, source-stratified 30-policy development cohort
was translated interactively into distinct fact, eligibility, permission and
obligation propositions, then compiled into the existing verifier. See
[SOURCE_FIRST_DECISIONS.md](SOURCE_FIRST_DECISIONS.md) for the exact algorithm.

Frozen legacy fills produced TP1/TN0/FP0/FN0/ABSTAIN29; source-first interactive
proposals produced TP9/TN5/FP0/FN0/ABSTAIN16. Sixty fresh legacy runs reproduced
both archived modes. The new path performs one classical verification without
normal-case defaults. Thirteen additional correct commitments were observed.

This is adaptive feasibility evidence: the assistant knew prior project context,
performed source review and generated new translations. It was not a blinded
staged API run, a same-model architecture ablation or a 285-item improvement.
All pilot responses were frozen before scoring; no production item/policy
branches were added. The next evaluation is a fixed-cohort automated comparison
using an actual configured provider, before another full-corpus rebuild.


# 25. Fresh paired generation protocol (0.12.16)

The source-first pilot’s TP9/TN5/ABSTAIN16 result remains adaptive development
evidence. It did not compare two fresh model generations. The new paired runner
uses the same provider/configuration for fresh legacy and source-first replies,
or generates a dependency-aware independent-session offline frontier. It retains
the existing ordinary legacy consume semantics and source-first verifier.

A further 30 distinct-policy cases are selected, excluding the earlier 30 items.
They are development cases, not an unseen set. No provider is configured here;
the initial 60-task frontier is prepared with zero model calls. No new accuracy
result or full-285 improvement is claimed. Synthetic provider doubles validate
the complete orchestration and three-round offline import/export as controls.

See [PAIRED_DECISIONS.md](PAIRED_DECISIONS.md). The next implementing-agent task is
to complete both fresh arms, score the fixed cohort, review new commitments
against source and report coverage, errors and generation usage/cost.
