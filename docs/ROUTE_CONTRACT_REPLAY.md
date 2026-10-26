# Bound declaration compatibility and code replay — 0.12.21

A source-policy proposal may list only additional declarations or repeat the
question's declarations to be self-contained. The JSON schema permits both.
Previously the runtime rejected even exact imported copies, stopping an entire
batch before source support could be checked. Requiring a model to refill the
same policy content does not fix that interface disagreement.

## Deterministic compatibility algorithm

1. Parse the existing typed goal and policy schemas, including their defaults.
2. Reject repeated symbol IDs or target IDs inside the policy's own lists.
3. For each symbol sharing an ID with the goal, require equality of every typed
   field: kind, sort, unit, actor, object and description. Remove its identical
   copy from the policy's additional-declaration list. A difference is an error.
4. Apply the same rule to bound targets, including actor, action, object and
   decision level. Additional targets retain all original validation rules.
5. Compile and check headings, factual guards, necessary constraints, routes,
   source support and scenario observations as before. Route formulas, force,
   citations and meaning are never rewritten by this normalization.

The normalizer is idempotent and shared by compilation, response validation,
semantic fingerprints and scenario vocabulary construction. Identical imported
copies cannot cause duplicate scenario symbols or a spurious semantic change.
Conflicting definitions, invented bridges, unsupported routes and unknown facts
are still rejected or stopped under their existing rules.

No generation prompt or model-facing schema changed in this release. Previously
filled replies can be reused only when their complete bound request is unchanged.
The separate possible_route/proposition-kind restriction is not changed here.

## Preserve the first pass; start a separately identified replay

Use the old implementation to validate its completed parent checkpoint. Never
overwrite that run or relabel its execution errors as abstentions. From the new
source tree:

```bash
python bench/route_measurement_replay.py \
  --parent /path/to/frozen-parent/run \
  --parent-source /path/to/exact-parent-source \
  --out /path/to/new-code-replay/run
python bench/route_measurement.py --action export \
  --out /path/to/new-code-replay/run --archive /path/to/new-scenario-tasks.zip
```

The replay algorithm:

1. Verify the parent's manifest, inputs, intake bindings, result inventory and
   final decision freeze using its exact original source in an isolated process.
2. Copy its public/evaluation input bytes and original request/response receipts.
   Evaluation content is not parsed during replay. Seal the old receipt hashes,
   parent identity and current implementation in a new experiment manifest.
3. Advance dependencies in their ordinary order. Reuse a reply only when the
   entire current request equals its original request. Keep the original reply
   values and actual reported model/provider, with a separate replay admission.
   An incompatible request stays pending for a new fill; no hash is rebound.
4. Preserve validation errors. Run ordinary support preflight before exporting
   scenario tasks. A missing proof route is a terminal structural abstention;
   scenario evidence cannot invent an omitted source rule or grant discretion.
5. Continue filling pending tasks. Freeze all terminal decisions before scoring,
   then report this as code replay with reused replies, not a fresh model-quality
   experiment. The full original cohort remains in its declared denominators.

Only the exported task pack enters a filling session. Both operator checkpoints
contain private evaluation material and stay outside filling sessions and Git.
The cumulative source ZIP is the repository update; task/operator ZIPs are data.

## Next implementing action

Validate returned scenario replies and finish scoring the code replay before
making further semantic changes. Aggregate source gaps, discretionary-only
translations, observation failures and residual-condition projection failures.
Choose the next general representation change from that evidence. Do not refill
policies merely to repeat identical declarations or manufacture missing facts.
