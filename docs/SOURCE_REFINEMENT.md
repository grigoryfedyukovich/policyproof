# Bounded source-owned refinement (0.12.17)

The source service and the legacy CAR harness use different translation
representations. Both now use `app.refinement.controller.Controller` for finite
owner requests. The source adapter is
`app.translation.decision_refinement.DecisionRefinement`; it does not add another
controller or interpret benchmark labels. `bench/source_refinement.py` supplies
atomic persistence, live callbacks and independent offline frontiers.

## Algorithm

1. Validate and bind the original policy, question and scenario plus a complete
   initial goal/theory/observation generation. Keep it in generation history.
2. Verify consistency and both query polarities. Retain model-relative finding,
   answer, typed issue/gap dispositions and query-coverage diagnostics separately.
3. Select one owner in dependency order: unresolved target/reference → goal;
   active source gap or an unconnected nonfactual query → policy; unresolved
   observation translation → scenario. A missing fact alone is not a repair
   trigger. Non-entailment alone is not a policy defect. Stop on genuine unknown
   information, inconsistency, unsupported complexity or unresolved verification.
4. Reserve an idempotent request using the existing controller. Default limits
   are six issued targeted requests total and two per owner. Goal maps to the
   existing question owner, policy to CAR, and observations to scenario. These
   count issued reviews, not unobservable external model calls.
5. Send only that owner's public input, its previous proposal and source-owned
   defect focus. No label, desired answer or solver verdict is sent. Policy
   repair receives the policy and fixed goal, without scenario/context quotes.
   Scenario repair receives scenario/vocabulary, without question or rules.
6. Validate the whole response, types, citations, scope and owner bindings. A
   normalized no-op stops immediately. Otherwise stage a goal repair's new
   policy and scenario, or a policy repair's new scenario. The old complete
   generation remains live during all mandatory dependency rebuilds. These
   rebuilds belong to the original owner request and do not spend more reviews.
7. Verify candidate consistency. Accept independently of its yes/no/abstain
   result. Reject invalid candidates and repeated normalized generations without
   changing the live base. Commit generation, history and controller together in
   one atomic session JSON replacement. Then verify and route again until the
   controller stops or an independent reply is pending.

`semantic_view` ignores rule/issue ids, citation offsets, ordering of rules,
observations and symbols, and rephrased rule/issue explanations. It retains
logical expressions, typed symbol meaning, source quotations, question bindings
and release-relevant diagnostics/scopes. This detects normalized repetitions,
not all semantic equivalences. The finite budget remains necessary.

## Issue and gap semantics

New goal/scenario proposals must have an empty historical `issues` array.
`diagnostics` records an id, owner, kind, declared symbols, reason and exact input
evidence where meaning is unresolved. `missing_fact` must name factual symbols;
it does not create facts or override an undecided solver result. Wrong references,
unsupported meaning and ambiguous stated observations remain blocking.
Historical string issues stay blocking until a bound owner proposal replaces
them. There is no keyword-based migration or deletion of accepted old warnings.

New policy gaps always have `affects_query=true`; unrelated passages should not
be reported as gaps. An optional `applies_when` has a cited source restriction
and uses only factual symbols. The solver excludes a gap only if the scenario
observations alone prove this condition false. Missing scope values, constant
false conditions, normative heads, or policy rules that manufacture exclusion do
not dismiss a gap. Scope interpretation and factual paraphrase remain translator
judgments: exact quotations and solver proofs do not certify English fidelity.

## Offline operation

An initial source-first run has per-item `goal.response.json`,
`policy.response.json` and `scenario.response.json` receipts. A completed old
0.12.16 source run can seed repair without relabelling its fills as new outputs.
The CLI preserves its values in the initial generation and binds their hashes.
It also requires the original phase request files, verifies receipt/request
hashes and checks exact policy, question, scenario, fixed-goal and vocabulary
dependencies. Quotations that still happen to match do not permit reuse after
an input change. New v2 baseline receipts must satisfy their current wire schema.

```bash
python bench/source_refinement.py --action prepare \
  --public /path/to/public.json --baseline /path/to/experiment/source \
  --out /path/to/new-repair
python bench/source_refinement.py --action export \
  --out /path/to/new-repair --archive /path/to/repair-round-1.zip
```

Each opaque task folder is one independent filling session. Record the actual
filling model/provider/settings in its receipt. Unknown settings stay unknown.
The archive omits item mappings, evaluator material, results and sibling inputs.

```bash
python bench/source_refinement.py --action import \
  --out /path/to/new-repair --archive /path/to/returned-round-1.zip
python bench/source_refinement.py --action advance --out /path/to/new-repair
python bench/source_refinement.py --action export \
  --out /path/to/new-repair --archive /path/to/repair-round-2.zip
```

Whole-bundle preflight precedes reply writes. Stale requests, edited prompts,
duplicate/extra ZIP entries, different overwrites and altered admitted receipts
are rejected. Empty templates remain pending. A complete session snapshot lets
resumption continue a staged dependency rebuild. A directory lock prevents
concurrent edits; after an interrupted process, verify it exited before removing
the leftover lock. Atomic file replacement does not claim power-loss durability
for every filesystem or the entire multi-item run.

Source implementation, public inputs, initial receipt hashes, review budgets and
requested output cap are frozen per run. Explicitly changing limits on resume is
refused. Prepare a new output directory after a protocol or source change.
Do not commit generated runs or filling/evidence ZIPs into the source repository.

## Live continuation and limits

`--action run --out /path/to/new-repair` uses the existing configured structured
provider. It requests the frozen output cap and records provider/model, usage and
response identifiers. Transport behavior belongs to the existing provider;
unknown decoding settings remain unknown. Provider failures are terminal `error`
states and are not silently retried as abstentions on resume. No provider was
configured or called while implementing this release.

This is an adaptive post-baseline experiment. It has no built-in gold scorer;
evaluate only completed terminal results in a separate operator step and retain
errors and pending work distinctly. Candidate acceptance never checks label
agreement or whether an answer becomes conclusive. Report source-reviewed gains
separately from first-pass accuracy and from earlier interactive pilots.

## Next implementing action

The fixed 30-case 0.12.17 repair is complete, with no pending replies. Its source,
translations and stop states stay frozen in the separate replay checkpoint.
Version 0.12.19 implements [typed source/query routes, conditional answers and
support-directed review](ROUTED_DECISIONS.md). Its route protocol uses one bounded
source support review before scenario generation, and stops missing-information
cases without requesting another rewrite. This historical refinement adapter is
not the route protocol's persistence format.

Next: freeze new first-pass route generations and evaluate source fidelity plus
unconditional accuracy before repair. Measure conditional branches/conditions
separately; the paired binary runner does not score the conditional track. Use
aggregate support failures to select compiler fixes. Do not reopen the completed
per-case loop or launch another whole-corpus refill from old replies.
