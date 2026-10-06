# PolicyProof: Global Experimental Results, Roadmap Alignment, and Remaining Work

**Audit checkpoint:** 2026-10-06  
**Scope:** ConditionalQA-derived 285-item corpus; 143 binary-answer items  
**Status:** current refinement/review frontier exhausted; final post-Step-24 ordinary benchmark measurement still outstanding

---

## 1. Executive conclusion

PolicyProof has reached an important engineering and research checkpoint, but two different notions of “finished” must be kept separate.

**The refinement workflow is currently closed.** The latest `prepare_next_fill_packs.py` pass traversed all 285 bundles and reported:

```text
packs: 0
failures: 0
```

Immediately before this closure, the active frontier was:

```text
core_check:                  9
refine_car:                  2
refine_scenario_grounding:   1
total:                      12
```

The two CAR reviews (`dev-3`, `dev-236`) were then passed through `--apply-refine-car` and both were semantic no-ops. The remaining nine core checks and one scenario-grounding review were filled. The subsequent 285-item frontier-generation pass produced no further packs.

This means that, under the **current refinement-generation rules and current live bundle state**, there is no additional review pack waiting to be filled.

It does **not** mean that the final benchmark accuracy has been measured, nor does it mean every dry-run review has been persistently applied. In particular:

- `core_check` is an audit/gating mechanism, not a theory rewrite;
- policy-materiality/proof-trust experiments remain dry-run-only;
- scenario-grounding has a separate controlled apply path and a filled review is not equivalent to a committed premise update;
- the latest zero-pack run is a frontier-generation run, not an ordinary benchmark run.

Therefore the most recent **clean ordinary benchmark measurement that can currently be cited as a measured aggregate result** remains the post-Step-20 checkpoint:

```text
files                       285
solver reached              284/285

committed binary:
TP                           10
FP                            2
TN                            1
FN                            0
accuracy                     11/13 = 0.8461538
yes                          12
no                            1
abstain                     130

pre-gate binary:
TP                           24
FP                            6
TN                            2
FN                            1
ABSTAIN                     110

verifier:
VALID                        68
SATISFIABLE_BUT_NOT_ENTAILED 58
INVALID                     152
IMPOSSIBLE_PREMISES           6
```

All later work should be interpreted as refinement, safety, lifecycle, and causal-diagnosis evidence until a fresh ordinary full-corpus run is performed.

---

## 2. Evidence classes used in this report

For audit purposes, results are separated into four evidence classes.

| Class | Meaning | Can be reported as final benchmark accuracy? |
|---|---|---:|
| **Ordinary measurement** | ordinary verification with no adaptive apply/refinement action | **Yes** |
| **Dry-run experiment** | reviews are consumed and a hypothetical effect is previewed without changing live semantics | **No** |
| **Adaptive item application** | a benchmark item is changed and immediately re-run after query-guided refinement | **No, not as one-pass aggregate evidence** |
| **Frontier/lifecycle measurement** | counts pending packs, stale state, failures, or current review workload | **No** |

This distinction is essential because several earlier apparent “no improvement” or “accuracy improvement” conclusions were later shown to be execution-stage or denominator effects rather than scientific results.

---

# 3. Global experimental trajectory

## 3.1 Refinement targeting became much more selective

The early progressive-refinement pipeline was intentionally broad. Subsequent verifier-guided selection reduced unnecessary work while leaving the logical result stable.

For the binary subset, broad refinement was reduced approximately from:

```text
~140 / 143 items
```

to:

```text
95 / 143 items
```

The purpose of these steps was not to improve TP/FP directly. Their success criterion was:

```text
stable logical results
+
fewer unnecessary refinement calls
```

This goal was achieved.

A related SAT-suspect CAR path was eventually reduced to effectively zero because SAT/non-entailment alone does not establish that the policy formalization is wrong.

### Interpretation

This is a positive result for scalability and experimental hygiene: solver evidence can localize where another semantic review may be useful, but it should not itself authorize a rewrite.

---

## 3.2 Action identity: useful diagnostically, unsafe as direct equivalence

The raw semantic-action frontier contained:

```text
249 candidate pairs / 74 items
```

Effect gating reduced it to:

```text
65 pairs / 28 items

34 alternate_sink
31 detached_restriction
```

Binary subset:

```text
49 pairs / 18 items
```

All 65 effect-relevant pairs were reviewed:

| Classification | Pairs |
|---|---:|
| `equivalent_proposition` | 2 |
| `same_action_family` | 0 |
| `same_action_constrained` | 34 |
| `distinct_action` | 23 |
| `uncertain` | 6 |
| **Total** | **65** |

Only:

```text
2 / 65
```

were judged safe proposition-level equivalences.

Only two hypothetical identity rewrites changed the verifier:

```text
dev-145: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-240: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

Critically, `dev-145` had binary gold `no`. The apparently natural equivalence would therefore have introduced a false positive.

### Interpretation

This falsified the idea that surface/action similarity can safely be turned into Boolean proposition identity.

The useful output was instead:

```text
34 same_action_constrained pairs
```

These identified shared action families whose actor, object, temporal, payment-method, eligibility, exception, or similar qualifiers had to remain explicit. They were routed to qualifier-preserving CAR repair rather than proposition aliasing.

This is a substantive negative result: **action identity is better used as a diagnostic/localization mechanism than as an inference rule.**

---

## 3.3 Large CAR/Phase-2 refinement round: coverage tradeoff, not a gain

Across accumulated runs:

```text
110 refine_car packs
```

were collected and filled.

An initial rerun showed no change, but that was later diagnosed as an execution error: `--refine-bundle` generated refinement work but did not apply filled CAR responses.

The application lifecycle was then repaired and CAR changes were actually promoted through:

```text
--apply-refine-car
    ->
fresh refine_scenario + refine_question
    ->
--apply-refine-all
```

The larger applied CAR/Phase-2 round moved the committed binary state from:

```text
TP=10 FP=3 TN=1 FN=0
```

to:

```text
TP=9 FP=2 TN=1 FN=0
```

This was not a strict improvement. One false positive disappeared, but one true positive also disappeared.

### Interpretation

The CAR/action-identity branch improved conservatism and exposed useful modeling defects, but did not establish an accuracy gain. It changed coverage.

This is why the roadmap moved away from further broad CAR/action-identity tuning.

---

# 4. Scenario grounding: the first strict end-to-end refinement gain

## 4.1 Candidate frontier

The verifier-guided scenario branch produced:

```text
17 raw scenario_near_miss occurrences
16 unique grounding candidates / 16 items
```

Review results:

```text
entailed       2
contradicted   2
not_stated    12
uncertain      0
downgraded     0
conflicts      0
```

Only two positive groundings changed the verifier:

```text
dev-120: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
dev-204: SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

The two contradicted candidates did not manufacture negative answers; they remained compatible with open-world reasoning because falsifying one sufficient route does not prove the queried proposition false.

## 4.2 Controlled Step-20 commit

Step 20 committed only reviews that were:

- `entailed` or `contradicted`;
- backed by exact scenario evidence;
- fresh with respect to CAR/scenario/question hashes;
- non-conflicting with the existing premise.

Importantly, the decision to commit did **not** depend on whether the solver improved.

### Before Step 20

```text
committed binary:
TP=9 FP=2 TN=1 FN=0
accuracy = 10/12 = 0.8333333
```

### After Step 20

```text
committed binary:
TP=10 FP=2 TN=1 FN=0
accuracy = 11/13 = 0.8461538
```

Pre-gate:

```text
before:
TP=22 FP=6 TN=2 FN=1 ABSTAIN=112

after:
TP=24 FP=6 TN=2 FN=1 ABSTAIN=110
```

Verifier:

```text
VALID                         66 -> 68
SATISFIABLE_BUT_NOT_ENTAILED 60 -> 58
```

Item effects:

```text
dev-120:
  SATISFIABLE_BUT_NOT_ENTAILED -> VALID
  committed abstain -> committed TP

dev-204:
  SATISFIABLE_BUT_NOT_ENTAILED -> VALID
  pre-gate -> TP
  committed -> still abstain
```

`dev-204` remained blocked by the independent unsupported-policy-overlap gate.

### Net Step-20 result

```text
2 SAT -> VALID transitions
2 additional pre-gate TPs
1 additional committed TP
0 additional FP/FN regressions
0 lost committed answers
```

### Interpretation

This is the strongest positive refinement result in the project so far.

It validates the roadmap principle:

> use verifier-localized uncertainty, require source evidence, make the smallest semantic repair, and re-verify.

It does **not** justify general premise inference. Twelve of sixteen candidates were correctly rejected as `not_stated`.

---

# 5. Step 21: query-local unsupported-policy materiality

After Step 20, the next observed bottleneck was:

```text
policy-overlap gates = 60
```

Their verifier states were:

```text
34 VALID
 2 INVALID
22 SATISFIABLE_BUT_NOT_ENTAILED
 2 IMPOSSIBLE_PREMISES
```

Step 21 began only with the 36 conclusive (`VALID`/`INVALID`) items.

All 36 materiality packs were filled. Across:

```text
89 exact unsupported-fragment candidates
```

the classifications were:

| Relation | Fragments |
|---|---:|
| `unrelated` | 71 |
| `affects_query` | 10 |
| `representable_missing_rule` | 8 |
| `uncertain` | 0 |
| validation downgrades | 0 |
| **Total** | **89** |

At item level:

```text
policy-overlap gate fully released: 24 / 36
preview verdicts:
  yes      21
  no        2
  abstain  13
```

One released item (`dev-22`) was still blocked by an independent unsupported-question gate.

Among 20 binary cases, 12 would have been released. Gold-conditioned evaluation *after* review showed:

```text
new TP   9
new TN   1
new FP   1  (dev-132)
new FN   1  (dev-28)
```

If applied naively to the Step-20 committed state, the projected binary totals would be:

```text
TP=19
FP=3
TN=2
FN=1
correct = 21 / 25 = 0.840
```

### Interpretation

Step 21 showed that lexical policy-overlap gating is substantially over-conservative:

```text
71 / 89 reviewed fragments were unrelated
```

But direct gate relaxation was unsafe. The policy gate had been shielding independent formalization defects:

- `dev-132`: question-target fidelity problem;
- `dev-28`: risky modal-sibling / proof-path problem.

Therefore Step 21 was correctly kept dry-run-only.

---

# 6. Step 22: proof trust and target fidelity

Step 22 reviewed the:

```text
24 Step-21 gate-release candidates
```

Results:

```text
target fidelity:
  faithful   17
  mismatch    7

core review:
  faithful    12
  unfaithful  12
  uncertain    0

overall trusted:
  true        10
  false       14

preview:
  yes          8
  no           2
  abstain     14
```

Binary releases would have been:

```text
TP: dev-6, dev-204, dev-244
TN: dev-245
FN: dev-28
```

Projected state:

```text
TP=13
FP=2
TN=2
FN=1
correct = 15 / 18 = 0.8333333
```

### Interpretation

Step 22 improved safety relative to Step 21 and blocked the `dev-132` false positive, but still exposed the `dev-28` false negative and discarded useful correct proofs.

The diagnosis was that proof provenance and semantic faithfulness had been conflated. Provenance should be reconstructed deterministically where possible, rather than re-decided semantically by an LLM.

No Step-22 release was committed.

---

# 7. Step 23: deterministic provenance + target fidelity

Step 23 separated:

```text
A. deterministic proof provenance
B. semantic target fidelity
```

Measured dry-run checkpoint:

```text
Step-21 release candidates        24
provenance trusted                 9
target fidelity faithful          12
combined release                   6
```

On the binary subset only:

```text
dev-6    TP
dev-204  TP
```

would be released.

The known bad controls remained blocked:

```text
dev-28   blocked
dev-132  blocked
```

Projected binary state if those two releases alone were committed:

```text
TP=12
FP=2
TN=1
FN=0
correct = 13 / 15 = 0.8666667
```

### Why this was still not accepted

An independent audit found that:

1. the Step-23 “provenance” check mostly compared compiler metadata with metadata derived from the same CAR;
2. source-text faithfulness was therefore not actually established;
3. Step-22 load-bearing core semantic faithfulness had dropped out of the release condition;
4. named positive/negative controls had already been repeatedly inspected and were development examples, not unbiased held-out evidence.

Consequently:

```text
no persistent Step-23 policy-release mechanism was implemented
```

This was the correct research decision.

---

# 8. Step 24: consolidation rather than another prompt phase

Step 24 changed direction from adding more review stages to fixing upstream trust and lifecycle issues.

## 8.1 Upstream action-scope protection

CAR extraction now rejects action identities that swallow scope such as:

```text
apart from ...
other than ...
... - only ...
... unless ...
... except ...
```

rather than silently treating the restriction as part of an unconditional action label.

This directly addresses the failure shape seen in examples such as `dev-28` and `dev-132`, but the rule itself is generic.

## 8.2 Compiler-native source lineage

Load-bearing rules now carry:

```text
source_atom_index
source_quote
source_transform
provenance.start
provenance.end
```

and source-lineage validation checks those fields against the current policy text.

## 8.3 Core semantic checking restored

The existing `core_check` source-semantic review is again load-bearing for the consolidated dry-run trust path.

## 8.4 Prompt proliferation stopped

The separate Step-23 proof-trust/target-fidelity runtime phases were retired from active generation.

This is aligned with the independent audit recommendation to **freeze new phases** and consolidate.

---

# 9. Step-24 lifecycle and operator correctness

Real application exposed several non-semantic problems:

- stale refinement generations could remain visible;
- historical ZIPs could be mistaken for current work;
- semantic no-ops could be mishandled;
- partial applications needed reliable restoration;
- stale action-identity/materiality artifacts could abort later work.

The workflow was hardened with:

```text
refinement_history/
backup-first restore
sanitize_refinement_state.py
prepare_next_fill_packs.py
manifest-defined workload
semantic no-op handling
stale-generation retirement
```

A particularly important incident was caused by constructing an application list from accumulated sibling ZIP files. Historical ZIPs are transport/archive artifacts and are **not** authoritative active state.

The corrected rule is:

```text
next_fill_manifest.csv + current live bundle state
=
authoritative frontier
```

not:

```text
glob(work-gpt8/*_refine_*.zip)
```

This distinction is now operationally validated.

---

# 10. Most recent adaptive application round

Three current CAR changes were fully applied through fresh Phase-2 rebuilds:

```text
dev-3
dev-236
dev-255
```

All three CAR changes were promoted.

Their immediate adaptive outcomes were:

## `dev-3`

```text
refine_car       changed
refine_scenario  changed
refine_question  semantically unchanged
final committed result: ABSTAIN
```

Blocking reasons included:

```text
unsupported policy fragment overlaps queried action
unsupported scenario fragment
```

## `dev-236`

```text
refine_car       changed
refine_scenario  changed
refine_question  changed
final committed result: ABSTAIN
```

It exposed a verifier-relevant scenario leftover and generated:

```text
1 refine_scenario_grounding candidate
```

It also remained blocked by unsupported policy/scenario evidence.

## `dev-255`

```text
refine_car       changed
refine_scenario  changed
refine_question  changed
final committed result: ABSTAIN
```

The key question-side diagnosis was:

```text
question:
  "Do I count as an agency worker under these circumstances?"

problem:
  no supplied outcome candidate represents the factual status
  "is an agency worker"
```

The current policy vocabulary contains normative rights/duties/permissions involving agencies, not the factual classification proposition requested by the question.

### Interpretation

These cases show three different limits:

```text
dev-3   -> scenario/policy evidence still insufficient
dev-236 -> scenario grounding remains the relevant owner
dev-255 -> representation/query-vocabulary limitation
```

They do not support another broad CAR-repair phase.

---

# 11. Final refinement-frontier closure on 2026-10-06

After the three adaptive applications, the authoritative current frontier was reduced to:

```text
packs: 12

core_check:                  9
refine_car:                  2
refine_scenario_grounding:   1

failures:                    0
```

The two CAR reviews were:

```text
dev-3
dev-236
```

Both were applied with `--apply-refine-car` and both were semantic no-ops:

```text
refine_car.json is semantically identical to formalize_car.json
```

The remaining:

```text
9 core_check
1 refine_scenario_grounding
```

reviews were filled.

The next frontier-generation pass visited all:

```text
285 / 285 items
```

and finished with:

```text
packs:    0
failures: 0
```

### What this proves

It proves:

1. the current review/refinement generation is at a fixed point;
2. there are no outstanding fill packs under the current selectors;
3. the previously problematic lifecycle can now traverse the entire corpus without a preparation failure;
4. repeated CAR refinement on `dev-3` and `dev-236` has converged to semantic no-op.

### What this does **not** prove

It does not prove:

- a new final TP/FP/TN/FN aggregate;
- that all dry-run policy releases are safe;
- that the final scenario-grounding review was persistently committed;
- that all 285 ordinary verifier executions now succeed;
- that Step-24 generalizes to untouched data;
- that the system has solved factual-status queries outside the policy outcome vocabulary.

---

# 12. How the results align with the roadmap

The roadmap that emerged from the experiments was:

```text
cheap source-faithful formalization
        ↓
verification
        ↓
localize the blocker
        ↓
assign it to its semantic owner
        ↓
perform one narrow source-backed refinement
        ↓
re-verify
```

The current evidence aligns with this roadmap strongly.

| Roadmap branch | Result | Current status |
|---|---|---|
| Selector pruning / cost control | large reduction in unnecessary refinement | **Achieved** |
| SAT-suspect CAR repair | non-entailment not reliable evidence of CAR defect | **Retired** |
| Action identity | 2/65 true equivalences; one hypothetical harmful merge | **Diagnostic only** |
| Qualifier-preserving CAR repair | changed coverage, no strict aggregate gain | **Available, not main lever** |
| Scenario grounding | 2 SAT→VALID, +1 committed TP, no observed regression | **Validated narrow repair** |
| Policy materiality | 71/89 overlaps unrelated, but direct release unsafe | **Diagnostic/dry-run only** |
| Proof trust / target fidelity | improved safety but still misclassified controls | **Superseded** |
| Deterministic provenance | initial version insufficiently source-grounded | **Reworked in Step 24** |
| Source-native lineage | exact quote/span/compiler lineage | **Implemented** |
| Core semantic audit | restored as load-bearing | **Implemented** |
| New prompt phases | independent audit recommended stopping proliferation | **Frozen/consolidated** |
| Operator lifecycle | stale generations / historical ZIP ambiguity fixed | **Substantially achieved** |
| Active fill frontier | 0 packs, 0 preparation failures | **Closed** |
| Final unbiased ordinary evaluation | not yet run after final state | **Missing** |

---

# 13. What we have achieved globally

The strongest global achievements are not a large accuracy increase. They are a combination of **sounder experimental methodology, a validated narrow repair mechanism, and a much more controlled system architecture.**

## 13.1 We established one genuine refinement gain

Scenario grounding produced:

```text
2 additional true-positive entailments
1 additional committed true positive
0 observed regressions
```

This is the only recent refinement branch with a demonstrated strict end-to-end gain under controlled commit semantics.

## 13.2 We ruled out several tempting but unsafe directions

The experiments provide concrete negative evidence against:

- treating similar action phrases as equivalent propositions;
- assuming SAT/non-entailment means CAR is wrong;
- globally relaxing unsupported-policy gates;
- using a single semantic proof-trust review as an automatic release rule;
- proliferating additional LLM review phases without independent evidence.

These are scientifically useful results.

## 13.3 We separated localization from authorization

The current design increasingly distinguishes:

```text
"where should we inspect?"
from
"what are we allowed to change?"
```

Verifier evidence is used to localize uncertainty. Source evidence determines whether a semantic change is accepted.

That is a much stronger methodological position than answer-conditioned repair.

## 13.4 We made refinement recoverable and generation-aware

The refinement history now supports rollback, stale-state retirement, and generation-specific application.

This is necessary for externally auditable adaptive experiments.

## 13.5 We reached a stable refinement frontier

The current generation has:

```text
285 items traversed
0 pending packs
0 preparation failures
```

This is the first point at which a final ordinary post-refinement evaluation is operationally justified.

---

# 14. What is still missing

## 14.1 The final ordinary 285-item measurement

This is the most important missing result.

The latest zero-pack run is **not** an accuracy run.

A final ordinary run must be performed with:

```text
no --refine-bundle
no --apply-refine-car
no --apply-refine-all
no --apply-scenario-grounding
no preview/release application
```

and summarized independently.

Until that exists, the final post-Step-24 values of:

```text
TP
FP
TN
FN
ABSTAIN
VALID
INVALID
SATISFIABLE_BUT_NOT_ENTAILED
IMPOSSIBLE_PREMISES
solver reached
```

are unknown.

## 14.2 Final `dev-236` scenario-grounding review: resolved no-op

The last active frontier contained one `refine_scenario_grounding` review for `dev-236`. That review is now resolved exactly as:

```json
{
  "candidate_id": "has_you_live_part_of_the_year_abroad:true",
  "relation": "not_stated",
  "evidence": "",
  "reason": "The scenario says the person lives abroad, but it does not state that they live only part of the year abroad; the duration/part-year qualifier is missing."
}
```

This is a **reviewed no-op** under the Step-20 grounding rule. The scenario establishes residence abroad, but not the stronger proposition that the person lives abroad only part of the year. Promoting that missing qualifier would infer an unstated fact and violate the fail-closed grounding contract.

Therefore:

```text
no --apply-scenario-grounding action is justified for dev-236
no new premise literal should be committed
live semantic state can now be frozen for the final ordinary benchmark
```

This also explains why the final frontier can legitimately be zero even though no grounding commit followed the last review: `not_stated` is a terminal reviewed outcome, not pending semantic work.

## 14.3 Unbiased held-out evaluation of release logic

Steps 21–23 were developed while repeatedly inspecting named examples.

Therefore their projected improvements are development evidence, not unbiased estimates.

A persistent gate-release mechanism should not be added until the frozen Step-24 rule is evaluated on a genuinely untouched split or corpus.

Required reporting should include at least:

```text
release precision
release recall
false-release count
correct-release count
Wilson confidence intervals
deterministic baseline
```

## 14.4 Factual-status questions outside the policy outcome vocabulary

`dev-255` exposes a representation limitation.

The question asks for:

```text
"is this person an agency worker?"
```

while the policy formalization exposes normative outcomes about agency-worker rights and duties.

This is not safely repaired by mapping the question onto the nearest normative sink.

A future extension needs a principled way to represent **descriptive classification/status predicates** when they are explicitly defined by the policy, while preserving the existing normative-heads discipline.

This should be treated as a representation extension, not as another question-refinement prompt.

## 14.5 Remaining open-world / complex-condition abstentions

Even after successful grounding, many SAT/non-entailed cases are expected to remain genuine open-world cases or involve complex unresolved antecedents.

The system should continue to abstain on these unless explicit source/scenario evidence closes the gap.

Higher coverage by inference from unstated facts would directly weaken the current soundness story.

## 14.6 Final verification of the historical `dev-224` issue

At the Step-20 clean checkpoint:

```text
solver reached = 284/285
```

with `dev-224` being the known offline question-repair compatibility problem.

The latest frontier-generation run traversed all 285 bundles with zero preparation failures, which is encouraging but does **not** establish:

```text
solver reached = 285/285
```

Only the final ordinary benchmark can close this point.

## 14.7 Helper-code fixes identified at frontier closure

Two operator-helper issues remain worth fixing even though the current frontier is already closed.

### Exact bundle identity

Both `prepare_next_fill_packs.py` and `sanitize_refinement_state.py` selected directories with:

```python
work.glob("dev-*")
```

This admits non-bundle directories such as:

```text
dev-284_refine_question
```

and previously caused a spurious 286th “bundle.” The helper should accept only canonical names matching:

```text
^dev-[0-9]+$
```

### Filled CAR lifecycle

The original pack-preparation helper could see a filled current `refine_car.json`, run another `--refine-bundle`, and leave the explicit split application lifecycle to the operator. This was the source of repeated CAR work and manual orchestration errors.

The corrected helper behavior is:

```text
current filled refine_car
    -> --apply-refine-car
    -> if CAR changed: collect fresh refine_scenario/refine_question
    -> on next invocation, if the CAR preview and both Phase-2 fills are complete:
       --apply-refine-all
    -> inspect only the fresh current manifest
```

A live `.refinement_preview` is treated as a transaction-in-progress and is handled before `--advance-bundle`, so the helper cannot accidentally rebuild Phase 2 against the old live CAR.

The application commands remain the authority for freshness and semantic validation; the helper does not bypass those checks.


---

# 15. Required next experiment

The next experiment should **not** add another refinement mechanism.

The correct next step is:

1. **freeze the current semantic state**; the final `dev-236` grounding review is `not_stated` and requires no application;
2. run the complete 285-item ordinary benchmark with no refinement/application flags;
3. summarize it independently;
4. compare it against the clean Step-20 checkpoint and, where meaningful, the pre-Step-20 state;
5. inspect every changed item before making any final accuracy or coverage claim;
6. only after that measurement decide whether a new representation extension (for example explicit descriptive/status predicates) is justified.

The comparison should report exact item-level transitions, not only aggregates.

At minimum:

```text
ordinary files completed
solver reached
status counts
verdict counts
score counts

committed:
TP FP TN FN ABSTAIN
accuracy among committed binary answers
coverage among 143 binary answers

pre-gate:
TP FP TN FN ABSTAIN

verifier:
VALID
INVALID
SATISFIABLE_BUT_NOT_ENTAILED
IMPOSSIBLE_PREMISES

changed items:
old verifier -> new verifier
old committed score -> new committed score
old gate reasons -> new gate reasons
```

---

# 16. Audit-safe bottom line

The defensible high-level claim at this checkpoint is:

> PolicyProof's progressive-refinement experiments did not show that repeated LLM repair broadly improves policy QA. Instead, they identified which refinement classes are unsafe or low-value, reduced unnecessary refinement substantially, and isolated one narrow mechanism—source-evidenced scenario grounding—that produced a strict measured gain: two additional valid entailments and one additional committed true positive with no observed regression. Subsequent materiality and proof-trust experiments exposed substantial recoverable coverage but were not safe enough to commit and were therefore kept diagnostic. Step 24 consolidated the system around source-native lineage, load-bearing core checks, upstream scope protection, and generation-safe refinement lifecycle. The current 285-item refinement frontier is exhausted (`0` pending packs, `0` preparation failures), and the final `dev-236` grounding decision is a resolved `not_stated` no-op. The semantic state is therefore ready to freeze, but the final post-Step-24 ordinary benchmark has not yet been run, so no new final accuracy figure should be claimed.

This wording preserves the strongest positive result while avoiding unsupported claims about final accuracy or held-out generalization.

---

# 17. Exact numerical checkpoint table

| Measurement | Exact result | Evidence type |
|---|---:|---|
| Corpus items | 285 | corpus |
| Binary items | 143 | corpus |
| Raw action-identity candidates | 249 pairs / 74 items | measured frontier |
| Effect-relevant identity candidates | 65 pairs / 28 items | measured frontier |
| Proposition-level identity reviews | 2 / 65 | semantic review |
| Constrained-action identity reviews | 34 / 65 | semantic review |
| Scenario-grounding reviews | 16 | measured frontier |
| Scenario grounding: entailed | 2 | semantic review |
| Scenario grounding: contradicted | 2 | semantic review |
| Scenario grounding: not stated | 12 | semantic review |
| Scenario grounding: SAT→VALID | 2 | dry-run + committed validation |
| Step-20 committed TP change | 9 → 10 | ordinary measurement |
| Step-20 committed FP | 2 → 2 | ordinary measurement |
| Step-20 committed TN | 1 → 1 | ordinary measurement |
| Step-20 committed FN | 0 → 0 | ordinary measurement |
| Step-20 accuracy | 10/12 → 11/13 | ordinary measurement |
| Step-20 pre-gate TP | 22 → 24 | ordinary measurement |
| Step-20 VALID | 66 → 68 | ordinary measurement |
| Step-20 SAT/non-entailed | 60 → 58 | ordinary measurement |
| Policy-overlap gated items | 60 | measured checkpoint |
| Step-21 conclusive materiality items | 36 | dry-run frontier |
| Step-21 fragment candidates | 89 | dry-run review |
| Step-21 unrelated | 71 | dry-run review |
| Step-21 affects query | 10 | dry-run review |
| Step-21 representable missing rule | 8 | dry-run review |
| Step-21 released items | 24 / 36 | dry-run preview |
| Step-21 binary projected new TP/TN/FP/FN | 9 / 1 / 1 / 1 | dry-run projection |
| Step-22 target faithful/mismatch | 17 / 7 | dry-run review |
| Step-22 core faithful/unfaithful | 12 / 12 | dry-run review |
| Step-22 trusted items | 10 / 24 | dry-run review |
| Step-22 preview yes/no/abstain | 8 / 2 / 14 | dry-run preview |
| Step-23 provenance trusted | 9 / 24 | dry-run review |
| Step-23 target faithful | 12 / 24 | dry-run review |
| Step-23 combined releases | 6 / 24 | dry-run preview |
| Step-23 binary releases | 2 TP (`dev-6`, `dev-204`) | dry-run preview |
| Recent current CAR changes applied | 3 (`dev-3`, `dev-236`, `dev-255`) | adaptive application |
| Those three becoming committed answers | 0 / 3 | adaptive application |
| Penultimate current frontier | 12 packs | lifecycle measurement |
| Penultimate core checks | 9 | lifecycle measurement |
| Penultimate CAR packs | 2 | lifecycle measurement |
| Penultimate grounding packs | 1 | lifecycle measurement |
| Final current frontier | 0 packs | lifecycle measurement |
| Final preparation failures | 0 | lifecycle measurement |
| Final bundles traversed | 285 / 285 | lifecycle measurement |
| Final post-Step-24 ordinary benchmark | **not yet measured** | outstanding |

---

## 18. Recommended publication/reporting language

Safe:

> Progressive refinement improved targeting and produced one narrow, source-backed end-to-end gain through scenario grounding. Other investigated refinements primarily improved diagnosis, conservatism, or workload selection and did not establish a broad accuracy gain. The final consolidated system reached a zero-pending-review frontier; a fresh ordinary benchmark is required to quantify its final performance.

Not safe yet:

> Step 24 improved accuracy.

Not safe yet:

> The final system achieves 84.6% accuracy.

The 84.6% figure is the **post-Step-20 clean ordinary committed-answer accuracy (11/13)**, not yet the final post-Step-24 result.

Not safe:

> Policy materiality safely recovers nine additional TPs.

That is a **dry-run projection** and also exposed one FP and one FN before later trust gates.

Not safe:

> Step 23 reaches 86.7% accuracy.

`13/15 = 86.7%` was only a development-set projected result for two dry-run releases, and the Step-23 design was subsequently rejected by independent audit.

---

**End of audit checkpoint.**
