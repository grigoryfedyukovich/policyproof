# Historical profile restoration — stage 3 validation

Date: 2 November 2026.

## Outcome

The completed refactor now hosts the supplied historical workflows as five
selectable source profiles. Every previous repository path is retained. All
existing source files remain byte-identical; the only changed previous path is
the root delivery message, whose original bytes are preserved as a profile asset.

The historical 0.12.34 algorithm has been restored and tested. The documented
**44 correct / 4 wrong on 106 unconditional cases after three refinements has
not yet been reproduced**: its saved operator checkpoint, candidate pools and
first replies were not present among the located inputs. No new model-filled
benchmark experiment was substituted for that missing historical evidence.

## What is selectable

| Profile | Behavior |
| --- | --- |
| `legacy-arc-033` | Existing refactored ARC runner and all native formalization, gate, exception and refinement options |
| `solver-first-033` | Existing formula-first execution, global/query-component diagnostics, calibration and scoring |
| `grounded-034` | Exact supplied 0.12.34 grounding/refinement overlay on the refactored base |
| `shared-program-composite-038` | Available shared-policy-program features, with their own controller and scorer |
| `signed-target-composite-039` | Available signed-question-target features, with their separate one-refinement method |

The final two profiles are working compositions of supplied overlays. They do
not claim recovery of the missing intervening 0.12.35–0.12.37 releases. Native
checkpoint/source checks remain active for every profile.

Profile selection is an explicit parameter. Native options are forwarded
unchanged: examples include ARC formalizers and gates, solver-first export
scope, and the grounded total-round budget. Exact historical solver behavior
is retained within each profile; unsupported custom switches are not invented.

## Compatibility and source preservation

- **641/641 prior paths retained; zero removed or renamed.**
- **640/641 prior files byte-identical**, with only `msg.txt` updated for this
  delivery. The previous message is retained under `profiles/base-stage2/`.
- All original backend code and controllers remain unchanged in the default
  checkout. New implementation and overlay assets live outside that backend.
- Versioned source inventories verify every selected base/overlay file before
  a runtime is constructed. Each runtime retains the refactored ARC package.
- The default stage-3 checkout and materialized legacy profile retain the
  exact stage-2 `solver_first_measurement` and `direct_measurement` fingerprints.
- The original uploaded main plus the supplied 0.12.34 overlay and the
  refactored main plus that same overlay produce identical grounded and
  solver-first controller fingerprints.

This isolation matters because historical controllers fingerprint every Python
file in `backend/app`. Adding new files directly to that tree would otherwise
invalidate older saved runs. No checkpoint hash is changed to make a run load.

Verified grounded-controller fingerprint:

`bf6ee1891bcc3986a14bcaa5f516b88a4c26e40e1830f88f3a3e7f5e6c2b47cf`

Verified solver-first fingerprint in that grounded source profile:

`ac9b325eed36bcf5aae54c806687ab99ce5eef19b86c43c4b31beef25a431702`

These comparisons bind the supplied source reconstructions. Checking the
actual historical peak's recorded fingerprint still requires its checkpoint.

## Test results

| Suite / snapshot | Passed | Failed | Collection errors | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Previous complete refactor, stage 2 | 2,416 | 15 | 11 | 2 |
| Complete stage-3 suite | **2,452** | **15** | **11** | **2** |

The suite comparator matched **all 2,444 stage-2 test identities, statuses and
normalized failure causes**. It found no missing prior cases, status changes,
cause changes or invalid new cases. The **36 added tests all pass**. The known
missing original utility modules still account for the pre-existing failures
and collection errors; they have not been hidden or counted as successes.

Additional tests run against the selected historical runtime sources:

| Runtime / suite | Result |
| --- | ---: |
| Legacy solver-first | 10 passed |
| Grounded solver-first and refinement | 19 passed |
| Shared-program composition | 49 passed |
| Signed-target composition | 48 passed |
| Native controller/scorer help checks | 9/9 passed |
| Original refactor structural checks | 464 definitions compared; passed |
| Lint for the four added implementation/test files | Passed |

The historical suites represent **126 test executions**, including ten legacy
tests repeated in the grounded suite. They are software validation, not 126
ConditionalQA cases or an accuracy result.

## Integration and independent replay

A deterministic three-case/two-policy integration fixture passed across three
physically separate runtimes:

1. Grounded 0.12.34 completed round 2.
2. Shared-program composition verified its actual predecessor source, completed
   round 3, and closed the inherited 3/3 budget.
3. Signed-target composition verified its separately sourced predecessor and
   completed its initial stage plus its one method refinement.

All predecessor state files were unchanged and all runtime inventories verified
after execution. This fixture used no model-filled replies or evaluator data.

The new `bench/historical_replay.py` goes beyond the historical controller's
stored-hash checks. It reconstructs the initial pool and diagnostics, generated
requests, raw response bindings, canonical replies, accepted/rejected statuses,
every grounding update, each stage pool, and every frozen result. Comparison is
exact canonical JSON; no SAT witness/core fields are silently normalized away.

Its separate two-case demonstration reexecuted **two grounding rounds (R2 and
R3)** and **four recorded first replies**, including one intentionally malformed
reply that stayed rejected. All canonical artifacts matched, and the source
and checkpoint remained unchanged. Imported stages 0 and 1 are explicitly
reported as hash/cohort checked, not as regenerated model work.

Regression tests also reject forged outcomes and pools even when stored hashes
are repaired, enforce evaluator access only after verification, prevent report
overwrite, and ignore timestamp-valid substituted Python bytecode. The
dispatcher and replayer execute verified source using fresh cache prefixes.

Both demonstrations are explicitly synthetic. Neither is the historical 44/4
benchmark or a fresh Astra accuracy experiment.

## Reproducing the actual peak

Use the restored `grounded-034` profile. The native method imports the actual
stage-0 first check and stage-1 calibration, then issues grounding rounds 2 and
3 under the default total budget of three. Its SAT probe default is 500 ms;
the separate ARC experiment's 3,000 ms setting is not substituted.

Exact historical replay needs the closed 0.12.34 operator checkpoint containing
its public inputs, candidate pools, imported first-check/calibration freezes,
round-2/round-3 request and first-response evidence, returned packs, stage pools
and final freezes. Scoring also needs the correct annotations. Aggregate
Markdown statistics cannot reconstruct those missing bytes.

Commands and the complete parameter/lifecycle explanation are in
`docs/HISTORICAL_PROFILES.md`. Once that checkpoint is supplied, the new replay
checker can verify and recompute its grounded stages before the stage scorer
compares per-item outcomes, TP/TN/FP/FN, abstentions, errors and transitions.

A fresh Astra experiment remains a separate measurement: new model responses
could produce a different result even when the method is restored correctly.

## Evidence files

The accompanying validation archive contains the full stage-3 test log/JUnit
report, the stage-2 comparison, source-preservation records, source fingerprints,
historical-suite JUnit reports, cross-profile lifecycle evidence, the complete
synthetic replay checkpoint and the reproduction evidence inventory.

Principal machine-readable files:

- `stage2-stage3-suite-comparison.json`
- `source-preservation.json`
- `independent-runtime-review.json`
- `reviewer-cross-profile-lifecycle.json`
- `replayer-validation.json`
- `replay-demonstration/replay-report.json`
- `reproduction-evidence-inventory.json`

The source ZIP is cumulative and includes every earlier stage-2 source path,
the exact available historical overlay assets, all new tests, and the usage and
validation documentation. No source archive or frozen benchmark from the prior
delivery is overwritten.
