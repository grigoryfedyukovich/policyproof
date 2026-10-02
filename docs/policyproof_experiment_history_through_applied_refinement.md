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
