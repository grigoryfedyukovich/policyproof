# Whole-construct bindings and phase replay — 0.12.23

Source binding `condition_id` addresses a guard for `prerequisite`, `scope` and
`exception` bindings. For a whole construct (a necessary constraint, grant,
coverage, definition, factual card or gap), the typed owner identifies the complete
relation. A supplied condition hint is unused; it cannot change the executable
formula. Distinct hints naming the same whole owner/unit coalesce into one
coverage reference. Literal duplicate bindings still fail validation.

Version 0.12.22's schema allowed those hints but its inventory checker treated
them as different foreign keys. Returned necessary-constraint proposals could
therefore fail before compilation even though the executable constraint and
its citations were valid. The 0.12.23 checker canonicalizes the coverage key;
it does not edit the response, add facts, change a relation, or alter citations.

Owners, relation kinds and evidence-unit intersections remain exact. Guard
bindings still require their real condition ID. Out-of-unit gap evidence is not
repaired or ignored. Query-relevant gaps and ordinary source-support checks retain
their existing effect. This change establishes compatibility, not source fidelity.

## Sealed replay at a phase boundary

A compatibility correction can be evaluated before pending scenario replies exist:

```bash
python bench/route_measurement_replay.py --parent /old/run \
  --parent-source /exact/old/source --allow-pending-parent --out /new/replay
```

The helper verifies the original journal with its exact source, hashes every
parent run file, copies the original bound receipts, checks that the parent did
not change during copying, and seals that snapshot in the new manifest. The
lineage is explicitly `phase-replay-v1`, with `parent_complete: false` and no
parent decision-freeze hash. Pending work is never declared complete or scored.
Without the explicit flag, the existing completed-parent requirement remains.

Every reused reply must retain its complete original request frame and values.
The old phase journal and its errors remain intact. A replay recomputes decisions
under the new implementation with its own identity; it is not a fresh model
generation or a retroactive rewrite of the original first pass.

Continue with the exported scenario frontier, then freeze terminal decisions
before scoring. Where old and new scenario requests are identical, a later intake
can reuse the same returned receipt by exact request identity in each run.
Different experiment frontiers must still be validated and explicitly re-indexed;
their hashes and response values must never be rebound to different requests.
