# Historical workflows as selectable source profiles

The stage-3 addition restores the supplied historical workflows alongside the
completed refactor. Existing entry points, options and implementations remain
available. The top-level backend and original controllers retain their bytes;
the default `bench/arc_bench.py` behavior is unchanged.

The reported historical peak, **44 correct / 4 wrong on 106 unconditional
ConditionalQA items**, came from the 0.12.34 grounded hypothesis-pool workflow
after three recorded refinements. It was not produced by switching on a gate or
refinement flag in the legacy ARC runner. That result is an inherited report,
not a newly reproduced score in this release.

## Selectable workflows

The separately added `commitment-repair-034-v1`, `commitment-repair-034-v2`,
`commitment-repair-034-v3`, `commitment-repair-034-v31`,
`commitment-repair-034-v32`, `commitment-repair-034-v33`,
`commitment-repair-034-v34` and `commitment-repair-034-v35` are development repair
components. See the [base contract](COMMITMENT_REPAIR.md),
[quote-authored contract](COMMITMENT_REPAIR_V3.md),
[source-owned schema contract](COMMITMENT_REPAIR_V31.md),
[parent-bound v3.2 contract](COMMITMENT_REPAIR_V32.md),
[ledger-authored v3.3 contract](COMMITMENT_REPAIR_V33.md),
[bound measurement v3.4 contract](COMMITMENT_REPAIR_V34.md), and
[saved-evidence authoring v3.5 contract](COMMITMENT_REPAIR_V35.md).
The development profiles `commitment-repair-034-v36` and
`commitment-repair-034-v37` add the
[numeric proof policy and initial-authoring guidance](COMMITMENT_REPAIR_V36_V37.md).
The successor `commitment-repair-034-v38` adds the
[conjunctive observation validation policy](COMMITMENT_REPAIR_V38.md), preserving
all prior profile inventories and the v3.7 prompts.
All historical definitions below remain unchanged.

| Profile | Available behavior | Provenance |
| --- | --- | --- |
| `legacy-arc-033` | Refactored ARC runner, all original formalizers, gates, exception modes and bundle/refinement options | Exact completed stage-2 source inventory |
| `solver-first-033` | Formula execution, global/query-component diagnostics, snapshot, one calibration, freeze and scoring | Exact completed stage-2 source inventory |
| `grounded-034` | Live-predicate grounding, retained/revised/rejected hypotheses, conflict abstention, bounded rounds and stage metrics | Refactored base plus the exact supplied 0.12.34 overlay |
| `shared-program-composite-038` | Shared-policy programs and their separate measurement/scoring controller | Explicit composition of the available 0.12.34 and 0.12.38 overlays |
| `signed-target-composite-039` | Signed question targets and their separate one-refinement method | Explicit composition of the available 0.12.34, 0.12.38 and 0.12.39 overlays |

The latter two are useful runnable compositions of the supplied features. They
are not represented as recovered original 0.12.38/0.12.39 source releases: the
intervening 0.12.35–0.12.37 releases were not supplied. Historical checkpoints
still have to pass their native code-fingerprint checks. A mismatch is not
permission to edit a checkpoint or substitute a recorded hash.

The versioned overlay files live outside the live `backend/app` directory.
Selecting one profile does not delete any other profile or feature.

## Why profiles use isolated source directories

Several historical controllers fingerprint every Python file in `backend/app`.
Simply adding a new translation module there would invalidate old saved runs,
even if no existing function changed. Importing different release modules in
one Python interpreter also risks sharing bare-import caches.

`bench/policyproof_profiles.py` therefore verifies a base inventory and ordered
overlay inventories, constructs an explicit runtime directory, verifies that
directory before use, and invokes the selected controller in a subprocess.
The controller then performs its own original state/source checks. Hash checks
are not disabled or rewritten. The runtime includes the refactored ARC package.

The source inventories bind file content; the dispatcher also rejects unsafe
paths, profile mismatches and changed required source files. A runtime is a
reproducible execution view. Keep private run data and reports outside it.

The successor `bench/policyproof_profiles_v2.py` can recover a non-base overlay
from its existing registered ZIP when the working-tree source has changed or
been removed. It verifies the pinned archive hash and each member's original
path, size and content hash. It materializes the original bytes, preserving the
profile inventory and runtime identity; it never substitutes the updated live
implementation. Base executable sources retain their existing strict checks.

In particular, `commitment-repair-034-v39` remains the frozen numeric-uncertainty
profile. The current checkout's authoring-replay fix and
[counterexample recovery workflow](COUNTEREXAMPLE_RECOVERY.md) are separately
identified by their current source hashes and do not upgrade historical jobs.

## List, inspect and materialize

Run from this repository using the project's Python environment:

```bash
python bench/policyproof_profiles.py list
python bench/policyproof_profiles.py show grounded-034
python bench/policyproof_profiles.py materialize grounded-034 \
  --runtime /absolute/new/grounded-runtime
python bench/policyproof_profiles.py verify grounded-034 \
  --runtime /absolute/new/grounded-runtime
```

Use a new runtime directory. Materialization must not overwrite an unrelated
checkout or reuse a directory for a different profile.

Native controller arguments follow `--`; they retain their native meaning.
Use absolute paths for inputs, checkpoints, archives and reports because the
child process runs with the selected runtime as its working directory.

```bash
python bench/policyproof_profiles.py run legacy-arc-033 \
  --runtime /absolute/legacy-runtime --command arc -- --help

python bench/policyproof_profiles.py run grounded-034 \
  --runtime /absolute/grounded-runtime --command controller -- --help
```

Materialize each selected profile before running it. A run receipt can be
requested with `--receipt /absolute/new/invocation.json` before `--`; it records
the selected source/profile identity, command, arguments and process outcome.
The receipt path must be outside both the source checkout and the materialized
runtime. Existing receipt files are never overwritten.

## Parameters and historical defaults

Profile selection chooses an implementation rather than removing behavior.
Existing native options are forwarded unchanged.

| Parameter or feature | Where selected | Historical behavior |
| --- | --- | --- |
| Pipeline | Profile identifier | ARC, solver-first, grounded, shared-program or signed-target |
| Formalizer | ARC `--formalize-mode` | `monolithic`, `car_monolithic`, `preprocess` remain available |
| Exception semantics | ARC `--exception-default` | `classical` and `normal-case` remain available |
| Gates | Existing ARC gate options | Original strictness, relevance, fragmentation, ambiguity and overlap options remain available |
| ARC refinement | Existing bundle/apply/session options | Existing defaults and budgets remain unchanged |
| Calibration coverage | Solver-first `--scope` at export | `executable` or `all` |
| Grounded total budget | Grounded `--max-rounds` at prepare | Default 3; native accepted range 2–5 |
| Grounded update actions | Historical reply schema | Retain/ground, complete semantic revision and cited rejection all remain available |
| Formula query scope | Bound by the exact historical implementation | Global result first, then a provisional query-component result |
| Formula solver timeout | Bound by the exact historical implementation | 500 ms per native SAT probe |
| Candidate arbitration | Bound by the exact historical implementation | Conflicting active decisive candidates abstain |

The last three are recorded historical semantics, not invented native CLI
switches. Changing them requires a separately registered implementation/profile
and a new run identity. In particular, the 3,000 ms solver timeout in the earlier
ARC Astra experiment is not the formula workflow's 500 ms SAT default.

Changing a native parameter does not rewrite an existing run. Round budgets
are established at preparation, then enforced by the saved controller state.
An already closed run is not reopened by passing a larger argument later.

## Exact historical reproduction

An exact replay of the peak requires the actual public-input/candidate pool,
stage-0 and stage-1 freezes, round-2/round-3 requests and first replies, returned
archives, saved pools, frozen outcomes and scoring annotations. The supplied
source overlays and aggregate result paragraphs do not contain those artifacts.

The available inputs at this integration step were:

- The complete refactored 0.12.33 source and original baseline.
- Exact 0.12.34, 0.12.38 and 0.12.39 source overlays.
- The official 285-case ConditionalQA development data and annotations.
- The completed new first-pass Astra evidence, which belongs to a different
  protocol and is not substituted for the historical grounded replies.
- Historical Markdown describing the 44/4 result, but no located peak operator
  checkpoint with its first replies and candidate pools.

Once the peak checkpoint is supplied, first use the historical controller's
read-only verification. Do not call `prepare` or export new packs against a
completed historical checkpoint.

```bash
python bench/policyproof_profiles.py run grounded-034 \
  --runtime /absolute/grounded-runtime --command controller -- \
  --action verify --out /absolute/peak-checkpoint
```

Then independently recompute the grounded stage chain:

```bash
python bench/historical_replay.py \
  --runtime /absolute/grounded-runtime \
  --run /absolute/peak-checkpoint \
  --report /absolute/new/peak-reexecution.json \
  --annotations /absolute/official-annotations.json
```

The replay utility is read-only with respect to the source runtime and saved
checkpoint. It reruns the grounded updates and SAT results from the recorded
first replies rather than merely rescoring saved answers. It reports imported
stage-0/stage-1 freezes as hash-verified history; their earlier generation cannot
be recomputed from grounded-stage receipts alone. Annotations are read only
after the replay verification succeeds. Use a new report path.

The original stage scorer remains selectable independently:

```bash
python bench/policyproof_profiles.py run grounded-034 \
  --runtime /absolute/grounded-runtime --command progress -- \
  --run /absolute/peak-checkpoint \
  --annotations /absolute/official-annotations.json \
  --report /absolute/new/stage-scores.json \
  --markdown /absolute/new/stage-scores.md
```

The primary comparison must include per-stage and per-item TP/TN/FP/FN,
abstentions, errors, transitions and reply counts. Matching only 44/4 is not
sufficient to establish reproduction.

## Preparing a genuinely new grounded experiment

The native grounded controller begins **after the first calibration**. Its
`prepare` requires the actual public candidate pool and SHA-bound stage-0 and
stage-1 histories, initializes `round=1`, and then issues rounds 2 and 3 under
the default total budget. It is not an empty-pool generation command.

```bash
python bench/policyproof_profiles.py run grounded-034 \
  --runtime /absolute/grounded-runtime --command controller -- \
  --action prepare \
  --input /absolute/public-candidate-pool.json \
  --history /absolute/actual-first-check-and-calibration.json \
  --out /absolute/new/grounded-run --max-rounds 3
```

Thereafter use the native `export`, `import`, `advance`, `verify` and `status`
actions. Preserve first replies and all protected request/pack bytes. A new
request should be filled by a fresh GPT-6 Astra subagent when running the user's
subagent workflow; no evaluator labels or private operator files are filling
inputs. Exact replay consumes existing replies and does not request new ones.

A fresh Astra generation/calibration is a new experiment. It can test the
restored method, but it cannot recover missing historical response bytes or
guarantee the same 44/4 score.

## Validation and delivery

The subsequent repository cleanup packs retired documentation/validation
artifacts into `profiles/base-stage2/retired-artifacts.zip`. The dispatcher
validates those members against the unchanged base manifest and restores their
original paths in historical runtimes. Current documentation can therefore be
updated without rewriting old source identities. See
[the archive description](../profiles/base-stage2/README.md).

The cumulative stage-3 ZIP retains every previous repository path. Its root
`msg.txt` describes this stage; the prior message remains available in the
source-profile inventory. No removal or rename is required.

Run the original generated-code verifier, the new profile/replay tests, and the
historical tests inside their selected runtimes. Historical overlay tests are
not silently collected against a different backend. Validation measurements
and the remaining exact-reproduction evidence gap are reported separately from
the inherited peak claim.
