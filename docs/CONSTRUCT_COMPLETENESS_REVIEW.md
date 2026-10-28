# Bounded source-completeness review — 0.12.24

The compiler validates the proposed inventory and proves its formulas. Those
checks cannot establish that all relevant English qualifications were translated.
The reviewed controller therefore checks the whole source before any proof can
become a returned yes/no/conditional decision. Successful first-pass proofs are
reviewed as well; review selection never uses a label, item-specific rule or a
previous answer.

`app.translation.construct_review.run_reviewed` is the shared pure controller.
Standalone offline/live use and frozen-cohort refinement use the same state
machine. A caller supplies public input and a callback accepting bound requests.
There is no evaluator input in this API.

## Algorithm and bounds

1. Validate the question contract. An invalid goal gets one `goal_repair`, with
   exact target-kind diagnostics. The existing question schema is preserved;
   no possibility/permission/eligibility reinterpretation is automatic. A changed
   contract invalidates the dependent policy request.
2. Validate the source proposal. Invalid inventory or fact-card partition gets
   one `policy_repair`. Diagnostics list expected/provided bindings, exact
   owner/guard/unit keys, out-of-unit evidence and missing/extra factual cards.
   They are read-only; no evidence intersection, unsupported-unit obligation,
   semantic constraint or compiler check is relaxed.
3. Obtain one `policy_review` over the entire source and frozen target. The
   request includes the candidate, exact source units and a checklist of necessary
   conditions, exceptions, scope/time, definitions, procedure versus eligibility,
   discretion and alternative routes. It contains no scenario observations,
   previous solver outcome or evaluator reference.
4. A successful review assesses every original unit exactly once. Applicable
   roles/owners must match actual executable source bindings. Exclusions require
   an explicit source/target distinction and relevance boundary. Grouping remains
   allowed when those explanations match. An approved review cannot contain a
   hidden replacement; a revision requires a complete validated replacement,
   resolved findings and a changed candidate. Unresolved meaning or target
   ambiguity stops as an owned abstention.
5. Run source support preflight. An unsupported route stops; the controller never
   calls the scenario grounder to compensate for a source defect.
6. Ground primitive observations and prove. Reuse a parent scenario only if its
   complete newly generated request equals the parent's complete request. New
   primitive cards, observation questions, types or units cause a new dependent
   scenario task. Unknown facts remain unknown; no second scenario rewrite is
   scheduled to invent information.

Each repair and semantic review has budget one. An identical invalid repair, an
identical claimed revision, an invalid repair/review, unresolved meaning or
exhausted dependency chain terminates. The graph has six possible request names:
`goal`, `goal_repair`, `policy`, `policy_repair`, `policy_review`, `scenario`.
Each can be consumed at most once per item. First attempts remain immutable.
Metadata-only structural progress is allowed; an identical semantic-revision
object cannot be presented as a correction. Missing-information outcomes do not
re-enter the graph.

A structured review remains a model's source-fidelity proposal. The runtime
checks coverage, binding consistency, target identity, dependency identity and
finite control flow. It cannot prove an English exclusion rationale correct or
guarantee that the reviewer found every omission. Accuracy must be measured.

## Standalone use

This historical reviewed path is selected explicitly with `constructs-reviewed`.
Since 0.12.27, new standalone runs default to [typed clause plans](CLAUSE_PLANS.md).
The [source-obligation assembly path](SOURCE_OBLIGATIONS.md) remains explicit:

```bash
python bench/source_decision.py --protocol constructs-reviewed --input public.json --out /new/reviewed --action prepare
```

Fill the emitted response in a separate session, recording the actual provider
and model, then repeat `--action prepare` to generate the next dependency. Use
`--action consume` when all current responses exist or `--action live` with a
configured provider. The live path uses the same finite controller.

The input allows only id, policy_text, question and scenario. A changed caller
answer mode or an existing unreviewed output directory requires a new directory.
Explicit `--protocol constructs`, `routes` and `legacy` retain their earlier
contracts. Historical first-pass measurements do not silently become reviewed.

## Review a frozen development cohort

Keep the exact old source beside the old run. Prepare a child under the new code:

```bash
python bench/construct_refinement.py --action prepare \
  --parent /old/run --parent-source /exact/old/source --out /new/review-run
python bench/construct_refinement.py --action export \
  --out /new/review-run --archive /new/current-review-tasks.zip
```

The parent is verified with its own source in a separate process. Its full file
inventory, manifest and decision freeze are sealed. Original request/response
pairs are copied unchanged. Evaluator files are copied opaquely; neither task
selection nor request construction parses them. All cohort IDs remain in the
denominator, including invalid goals and policies.

The first frontier contains semantic reviews for valid policies, structural
repairs for invalid policies and goal repairs for invalid goals. These tasks are
independent. A repaired policy must subsequently pass its own completeness
review; a repaired goal needs a new dependent policy if its request changed.

```bash
python bench/construct_refinement.py --action import \
  --out /new/review-run --archive /returned/replies.zip
python bench/construct_refinement.py --action advance --out /new/review-run
python bench/construct_refinement.py --action export \
  --out /new/review-run --archive /new/next-dependencies.zip
```

Import verifies saved frontier identity, complete request and prompt frames,
request/response binding and actual reported model/provider before writing any
reply. Invalid replies are preserved. Runtime validation is recorded by advance;
it never silently requests a second attempt at the same repair or review.

When every item is terminal, decision artifacts freeze before scoring:

```bash
python bench/construct_refinement.py --action score --out /new/review-run
```

The unreviewed measurement runner refuses to advance, import, export or score a
reviewed child. Parent checkpoints are never overwritten. Scoring uses the same
unconditional/conditional tracks and preserves errors, abstentions and conditional
answers separately. Report review cost and new false commitments as well as
additional correct commitments. A development-cohort result is not a held-out
quality claim. Source and fixture tests alone establish no TP/TN improvement.
