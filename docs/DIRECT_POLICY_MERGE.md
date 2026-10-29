# Direct shared-policy merge candidate — 0.12.30

Historical release: the run is now complete and failed coverage. See
[the frozen measurement](DIRECT_POLICY_FINAL_MEASUREMENT.md) and the
[0.12.31 repair-agenda candidate](BATCH_REFINEMENT.md). The source-pack next steps
below describe the original release and are not current filling instructions.

This is an unqualified candidate on the 0.12.28 source tree. It preserves the
existing compiler, verifier and historical workflows. It does not deploy the
0.12.29 blanket restoration, remove recent source code, or claim a new accuracy
result from fixtures. The old recording and recent frozen measurement remain
comparison baselines.

## What the comparison established

The September recording contains 285 items, 284 complete decisions and one
missing question reply. An exact replay recovered 1,237 calls without fresh
generation. On the same 106 official single-unconditional Boolean items:

| Recorded proposals / implementation | TP | TN | FP | FN | Abstain | Conditional | Error | Coverage | Correct/wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| September reasoning, reproduced in 0.12.29 | 19 | 3 | 4 | 0 | 80 | 0 | 0 | 24.53% | 5.5 |
| Frozen 0.12.27 experiment | 0 | 0 | 0 | 0 | 68 | 1 | 37 | 0% | undefined |
| September runner/proposals + seven recent kernel files | 16 | 2 | 3 | 0 | 85 | 0 | 0 | 19.81% | 6.0 |
| 0.12.30 direct candidate | — | — | — | — | — | — | — | unmeasured | unmeasured |

Only the third row is a controlled code-component comparison using the same
proposals and dependent requests. The first two also differ in translation
requests, responses and policy formatting. They do not isolate a causal
architecture or model effect. The seven-file replay changed no recorded request.

Correct labels are not certificates of source-faithful proofs. Three of four
old FPs have a literal TRUE premise, but so do thirteen of the twenty-two
correct commitments. A blanket empty-premise veto would discard many correct
answers while leaving a scenario-dependent error. Source qualifications, actors
and exceptions need to be represented, rather than patched by that shape.

The kernel-only change removes one old wrong commitment and four old correct
commitments. All five are losses to newly detected inconsistencies. A separate
diagnostic recovered the four correct commitments by dropping disconnected
contradictions; that behavior is not shipped. All executable rules remain in the
candidate's final theory.

Across the 106 unconditional items, the component replay has no verification
query for 55 items, 23 non-entailed queries, six impossible premises, 19 VALID
queries and three INVALID queries. One conclusive query is withheld by an old
answer gate. The largest problem is missing/incorrect translations before the
solver, not solver strength.

The 37 official conditional items stay separate. The September interface
supplies no conditional branches and has zero strict conditional matches.
First-branch label agreement is not TP/TN. The other 142 items do not enter this
Boolean denominator. The old aggregate 30 TP pooled eleven conditional items.

## Keep and change

| Evidence | Retain | Candidate change |
|---|---|---|
| Old path reaches useful heads with a small number of translation steps | Direct executable source rules and simple phase ownership | One shared document interpretation, not several catalogs/assemblies/programs of the same meaning |
| Old CAR can turn missing conditions into unconditional grants | Recent explicit rule force, actor/object/decision levels, exact quotes | Signed SourceRule heads; complete applicability occurs once in `condition` |
| Recent kernel detects modal and naming errors | Collision-safe solver names, independent witness/core checks, consistency | Typed identities control the direct frontend; arbitrary symbol-ID spelling adds no modal bridge |
| Both tracks lose target meanings | Explicit missing-target diagnostics | One document-wide batch repair before any scenario work, followed by dependency-bound rebinding |
| Missing facts and uncertain semantics are different | Typed diagnostics and factual-only observations | Missing observations stay free; no blanket unsupported-narrative veto on an independent proof |
| Full source completeness matters | Independent full-document review | Review one executable model without a second per-line/construct catalog |
| Recent experiments preserve attempt ownership | Immutable requests/replies, actual filling metadata, freeze before score | One source repair per document, one structural question repair per item, no scenario retries |
| Conditional answers must be proofs | Existing conditional kernel and factual-completion totality checks | Reuse the same answer implementation across frontends |

The direct source envelope reuses `DecisionSymbol`, `TargetIdentity` and
`SourceRule`. SourceRule direction is code-owned: sufficient `C => H`, necessary
`H => C`, explicit equivalence `C <=> H`. Necessary restrictions are joined into
each sufficient normative grant for that same signed target and remain as
constraints. Open sufficient routes do not acquire a negative closure.

Exceptions are represented inside the single applicability condition as the
absence of their trigger. There is no additional exception field that is negated
again by the compiler. Factual equivalences can define acyclic classifications;
those derived outputs cannot be asserted by scenario translation. Primitive
cards are computed from declarations and source heads; surplus facts do not fail
a model-authored partition. Primitive inputs used by the retained rules/gaps and primitive factual query
inputs are available to scenario grounding. Unused declarations do not create
extra observation work.

The direct frontend uses opaque internal symbol names. A source-forced negative
permission excludes a duty for the exact same typed actor/action/object. Merely
failing to prove permission does not establish a prohibition. There is no
must-to-may or not-required-to-forbidden bridge. Unresolved English equivalence
between different labels still needs translation evidence.

## Finite algorithm

1. Group public inputs by the exact complete document hash. Generate one source
   policy with symbols, typed targets, executable rules and precise cited gaps.
2. Validate structure, citations, units, rule directions, identity and definition
   cycles. Unique exact quotations may repair offsets; raw replies and every
   offset alignment remain recorded. No fuzzy quote repair is performed.
3. Independently review the full source against that model. Include source-only
   feasibility diagnostics for inconsistent theory/dead conditions. These
   diagnostics do not reverse a literal or decide what the English means.
4. Structural defects or material review findings get at most one source repair
   for the document, then a bound source review. A repeated defect stops. A
   correctly represented gap stays a runtime blocker where relevant.
5. Interpret all questions for the document with copied typed identities and an
   explicit YES proposition. Unknown prerequisites are not question defects.
   Each question gets at most one structural repair. Non-Boolean questions stop
   as unsupported; missing meanings get `missing_target`, never a guessed target.
6. After all bindings return, aggregate missing targets for that document. If
   its source repair budget is unused, make one source repair containing those
   question meanings and no scenario facts or evaluator labels. A changed model
   invalidates every dependent question binding before observations start.
   Identical complete requests reuse their accepted original reply with lineage.
7. Request primitive observations once per supported item, without the question,
   source rules or desired outcome. Missing facts stay unknown. Empty primitive
   vocabularies complete locally. Invalid observations are terminal errors.
8. Keep the whole theory, check consistency and entailment/refutation, and check
   all factual completions for any released conditional branch. Stop on actual
   missing information. Never repeat scenario translation until it says Yes/No.
9. Freeze every item before opening evaluator annotations. Report errors,
   abstentions, conditional answers and unconditional commitments separately.

This is not English-source certification. Reviews are model proposals. Scoped
gaps are claims about complete affected scope, not automatically discovered
truth. Unknown gap scope remains blocking; known excluded scope has exact source
evidence and conservative structural dependency closure. Schema/fixture success
cannot establish fresh model quality or held-out generalization.

## Run the candidate

Use the exact saved release for a run; the controller rejects source-code drift.
It makes no provider/API calls. Public JSON is a list of `id`, `policy_text`,
`question`, `scenario`; evaluator fields are refused and unused metadata is not
passed to models. Use a new output directory:

```bash
python bench/direct_measurement.py --action prepare --input public.json \
  --out /operator/direct-run --baseline-freeze /frozen/september/decision-freeze.json
python bench/direct_measurement.py --action export --out /operator/direct-run \
  --archive /public/direct-sources.zip
```

Fill `tasks/*/response.json` from each unchanged request. Record the actual
provider/interface, model and settings (or explicitly unavailable values).
Preserve the first reply even if invalid; return the whole ZIP. A new dependent
task is not a refill of an old response.

For every returned wave:

```bash
python bench/direct_measurement.py --action import --out /operator/direct-run \
  --archive /returned/filled.zip
python bench/direct_measurement.py --action advance --out /operator/direct-run
python bench/direct_measurement.py --action status --out /operator/direct-run
python bench/direct_measurement.py --action export --out /operator/direct-run \
  --archive /public/next-pending-tasks.zip
```

Export only while status reports pending tasks. Submitted archives, first
responses, validation failures and repairs remain in the private operator run.
Changing a prompt, schema, dependency hash or previously recorded reply is refused.
Imports validate the entire intake before changing task states.

After all items are terminal:

```bash
python bench/direct_measurement.py --action freeze --out /operator/direct-run
python bench/direct_score.py --run /operator/direct-run \
  --annotations /private/official-annotations.json \
  --baseline-freeze /frozen/september/decision-freeze.json \
  --report /operator/direct-comparison.json
```

Promotion requires both greater committed coverage and a greater
`(TP+TN)/(FP+FN)` ratio on the same unconditional cohort. For this historical
106-item comparison that means more than 26 commitments and a ratio above 5.5.
Zero commitments do not define perfect precision. A run is not qualified merely
by changing errors into abstentions. Conditional branches require independent
semantic alignment to all official conditions; the Boolean scorer leaves that
strict score unmeasured instead of pretending first-label agreement is correct.

The release's public source pack has 59 document tasks covering the 285 original
inputs. The operator checkpoint and official annotations are private evidence,
not filling packs and not for commit. This is an adaptive development comparison;
the repeatedly inspected development items are not a new held-out test.

## Files and historical state

`backend/app/translation/direct_policy.py` owns the source contract and lowering;
`direct_service.py` owns requests, review and exact quote alignment;
`bench/direct_measurement.py` owns the offline journal and finite dependencies;
`bench/direct_score.py` is evaluator-only. The existing conditional answer body
is extracted into `decide_compiled`; the historical route wrapper calls it with
the same arguments, checks and results. It does not bypass route preflight.

The separate 0.12.28 fifteen-item qualification checkpoint remains paused. Its
eight pending scenarios have not been fabricated or silently completed, and its
expected answers remain sealed. The new candidate is a different experiment.
