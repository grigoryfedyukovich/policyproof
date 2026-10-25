# Cohort failure patterns and the missing compiler stages

Historical 0.12.18 audit of the completed, frozen 0.12.17 cohort. Version 0.12.19
implements [typed routes, conditional output and support-directed review](ROUTED_DECISIONS.md).
The measurements below remain unchanged; they are not results of the new compiler.

## Main conclusion

The largest shared problem is a mismatch between the task being evaluated and
the theorem being proved. ConditionalQA supplies answer branches and their
conditions. The reconstructed corpus flattened these to the first answer token;
the source verifier then tried to prove an unconditional Boolean answer.
Repeated scenario refinement cannot repair that contract mismatch.

There is also a genuine translation problem after correcting the evaluation
subset: query occurrence is being mistaken for proof support. A necessary
condition, an adjacent permission, or a rule about a completed administrative
outcome does not supply a grant for the question actually asked.

The 0.12.17 run is complete. No more filling packs are needed for it. Its 86
admitted replies, 47 targeted reviews, 39 dependency replies and 32 generation
promotions produced four No answers and 26 abstentions. The four No answers
match the frozen labels; no Yes was released. This is an adaptive development
experiment using offline fills, not a held-out API-quality estimate.

## 1. The evaluation contract was lossy

The official [ConditionalQA release](https://github.com/haitian-sun/ConditionalQA)
stores complete `[answer, conditions]` branches and an answerability flag. The
[paper](https://aclanthology.org/2022.acl-long.253/) explicitly defines conditional
answers. The official development file was retrieved and compared by item id:
all 285 question, scenario and URL fields match the reconstructed corpus exactly.
This is an annotation loss on the same public examples, not a different cohort.

| Official development track | Items |
| --- | ---: |
| Single unconditional Yes/No | 106 |
| Conditional or multiple-branch Yes/No | 37 |
| Unanswerable | 14 |
| Other answer types | 128 |

The old 143-item binary selection includes those 37 conditional/multiple-answer
items. In the additional 30-case cohort, 13 are conditional and three have both
Yes and No branches. All 13 conditional cases abstained in the completed run.
Their expected output is not necessarily an unconditional Yes or No.

`bench/paired_decision.py` previously selected `answers[0][0]` and used a missing
`not_answerable` field as false. The reconstructed rows had one-element answer
entries, no condition lists and no answerability flags. Selecting the first
branch also makes its order look like a truth label when alternatives exist.
It can turn a legitimate conditional Yes into an apparent error against a
conditional No branch, or penalize an appropriately unresolved unconditional
query against a conditional Yes.

Version 0.12.18 fixes the new paired-run contract: original annotation shape is
required; conditional, multiple-answer, unanswerable and flattened rows cannot
enter an unconditional binary experiment. Selected annotations are sealed
alongside labels. `bench/conditionalqa_contract.py` exports the full annotations
separately from label-free public inputs and records all four tracks. The old
experiment's labels and source remain frozen; they have not been silently edited.

| Evaluation of unchanged predictions | TP | TN | FP | FN | Abstain | Coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical flattened 30-case contract | 0 | 4 | 0 | 0 | 26 | 13.3% |
| Truly unconditional 17-case subset | 0 | 4 | 0 | 0 | 13 | 23.5% |

The second row is a post hoc contract correction with a different denominator,
not a model improvement. Its labels contain seven Yes and ten No items. None of
the seven Yes items was answered. Conditional answer/condition accuracy has not
been measured because the current output representation cannot return those
branches. Historical pilot and first-label TP/TN figures require this same
qualification before being compared with faithful ConditionalQA evaluation.

## 2. Blockers are not the main remaining explanation

The following ablations retain every translated rule and observed fact. They
only remove specified issue/gap vetoes on isolated copies; no variant was admitted
to the run or substituted for its predictions.

| Diagnostic variant, historical 30-case contract | TP | TN | Abstain |
| --- | ---: | ---: | ---: |
| Actual release logic | 0 | 4 | 26 |
| Remove policy vetoes | 0 | 5 | 25 |
| Remove goal/scenario vetoes | 0 | 4 | 26 |
| Remove all vetoes | 1 | 6 | 23 |

Removing every blocker recovers only three additional commitments. Even their
label agreement does not establish English fidelity. In particular, one theory
derives an unstated factual deadline prerequisite from its normative rules. A
grant followed by a necessary constraint can logically manufacture that fact;
the source grant should instead have been compiled with the complete governing
guard. This is why restoring coverage by deleting gates globally is unjustified.

## 3. Many fixed theories cannot support the query

The audit asks whether **any consistent factual completion** can make the fixed
theory entail Yes, and separately No. Normative variables stay universally
quantified: choosing the query's truth in one satisfying model is not a proof.
For theory T, observations O, factual variables F and normative variables N:

`exists F: (exists N: T and O) and (forall N: (T and O) implies Q)`

The consistency conjunct prevents vacuous success from an inconsistent completion.
The same test is run for `not Q`, and both tests are repeated without observations
to distinguish structural limitations from information already supplied.
Fourteen exhaustive small Boolean controls cover necessary, sufficient,
equivalent, absent-rule, auxiliary and inconsistent-completion cases. All 240
cohort polarity/completion checks across initial and final generations returned
SAT or UNSAT; none timed out or returned unknown.

Among the 26 current abstentions:

| Mechanism under the current fixed theory | Cases |
| --- | ---: |
| Neither answer can be forced by any factual completion | 7 |
| Only the negative answer has a completion proof route | 8 |
| Additional factual information or a corrected query contract could support an answer | 8 |
| Underlying result is conclusive but blocked | 3 |

On the old first-label projection, 16 of 30 annotated polarities are unreachable
regardless of factual completion. After restricting to the 17 genuinely
unconditional questions, eight annotated polarities are still unreachable. This
is a real compiler/target issue independent of the conditional-data error. It
does not prove that every corresponding annotation is semantically correct.

Before refinement, 13 theories supported neither answer; afterwards, seven still
do. The number with some positive completion increased from five to nine, but
this did not produce an actual Yes. Acceptance of schema-valid semantic changes
and finite stopping rules are not sufficient measures of repair progress.

The test permits the sorts and constraints actually declared in the translation;
it does not certify that a satisfying factual assignment is realistic or stated
in the source. SAT is an optimistic possibility diagnostic, not a new scenario
observation or a licence to answer Yes. UNSAT establishes an impossibility for
that fixed translated theory, not impossibility in the English policy.

## 4. Missing stages and the replacement algorithm

### A. Compile the question's decision contract

Proposition kind alone (fact, permission, eligibility, obligation) is insufficient.
Resolve whether the question asks for a permitted application, a possible route,
eligibility under conditions, an already approved outcome, or a duty. Make the
answer form explicit: determinate answer or conditional branches. Cite the
question/context binding. Do not use the gold answer or conditions to choose it.

Currently a goal description can say “might be available” while the only compiled
operation still demands unconditional entailment of one eligibility Boolean.
That discrepancy must be resolved before building the policy theory.

### B. Assemble source-backed decision routes before compiling rules

Use an intermediate route with actor, action, decision level, source force,
governing prerequisites, exceptions, factual scope and source evidence. Join
headings, lists and restrictions before producing an executable grant. Distinguish
permission to apply from approval, and eligibility from payment. Preserve genuine
discretion without weakening every definite conditional grant into necessity.

Compile a sufficient grant only when the source supports it, with its full
governing guard. Retain explicit necessary constraints for refutation. Prohibit
source-unsupported modal/actor/action bridges. Do not force both polarities to
be reachable: an unconditional source rule can legitimately exclude one answer.

The official source documents retain heading markup for all 30 cohort policies;
the frozen policy strings retain it for none. Heading words may still be present,
but their structural role has been flattened. The restored data includes original
documents. The next compiler should preserve their parent-section scope before
building route guards. Raw and normalized source bytes are distinct inputs;
do not rebind old citation receipts to the restored markup automatically.

### C. Run support preflight before scenario repair

Use reachability as a source-compilation diagnostic. If a source-supported
decision route has no proof path to its bound query, send it back to query/policy
compilation. Merely finding the query symbol somewhere in a rule is inadequate.
Do not send a scenario model to repair missing rules or unmatched actions.

Version 0.12.18 provides `bench/source_support_audit.py` for this diagnostic and
the blocker/prerequisite audits. It does not yet change the repair router or
silently relax release semantics. The next compiler change should integrate
source-backed support obligations with the route representation.

### D. Return residual conditions instead of guessing facts

For an applicable source route, remove prerequisites already established by the
scenario and retain the unknown factual guard as a conditional answer. Check
that adding the guard is consistent and entails the branch, using source-cited
factual conditions rather than assuming the query itself. Opposite conditional
branches can coexist. Do not equate failure of one sufficient route with No
unless explicit negative evidence or source-certified exhaustive alternatives
justify it. Numeric observations need supported bounds, not only exact values.

For determinate questions, identify only the missing facts that distinguish
countermodels. Ask for those facts or return structured missing information;
repeatedly rewriting the scenario cannot create them.

### E. Refine only a diagnosed semantic defect, then measure once

Record whether the requested source defect was resolved and how support changed.
Keep bounded no-op/cycle checks and atomic generation histories, but avoid
dependent rebuilds when the relevant phase input is demonstrably unchanged.
Never accept a change because it agrees with a label or becomes conclusive.

Freeze the revised contract and a first-pass measurement before any refinement.
Report unconditional decisions separately from conditional answer/condition
quality, unanswerable detection and other answer types. The 106/37/14/128 split
is not one interchangeable binary denominator. This cohort has already been
adaptively inspected and is not a fresh held-out evaluation.

## Reproduce the diagnostics

Run the support audit against the exact source required by the saved run:

```bash
python bench/source_support_audit.py \
  --source /path/to/exact-frozen-source \
  --run /path/to/completed-repair-run --out /new/current-audit.json
```

Add `--generation initial` for the bound original translations. The audit verifies
implementation/input/admission hashes and leaves the run unchanged. Export
lossless data using `bench/conditionalqa_contract.py`; keep its evaluation folder
away from filling models. The separately delivered evidence contains the frozen
run, scores, complete per-item matrix and reproducible controls.

This release fixes a measurement contract and makes a structural diagnosis
repeatable. Conditional output compilation and query/route fidelity remain the
next work. It does not claim new TP/TN gains or require another 285-item refill.
