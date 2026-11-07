# V4.1 typed-authoring and source-observation validation — local development evidence

## Starting point

This work starts from the uploaded repository that the accompanying pilot report
identifies as commit `8e697d6`.  The ZIP has no `.git` metadata, so that commit identity
cannot be independently reconstructed from the archive itself.  The supplied report
records 71 focused tests and five frozen replay controls passing under native Z3 4.16.0
before the five-call pilot; that is inherited evidence, not a fresh result from this
environment.

The five-call report records three of five mechanism gates passing, no wrong binary
release, and two authoring failures caused by the permissive V4.0 reply schema.  It also
records the separate care approximation-hardening concern.  This stage addresses those
two implementation boundaries only; it does not rerun the pilot or the 18-case cohort.

## Changes checked locally

New V4.1 requests use the existing typed edit family from
`bench/counterexample_recovery.py`.  The emitted schema has these exact branches:

- `RetainingEdit`: `intent=retain`, `defect_kind=none`, `uncertainties=null`,
  `uncertainty_reason=null`;
- `CorrectingEdit`: `intent in {correct,withdraw}` and a non-`none` defect kind with
  required evidence;
- the existing native `Retain` and `Suspend` controls.

The request records a reply family, reply version and schema SHA-256, and collection
requires all three plus exact schema equality before processing the captured first
response.  Scope guards are materialized using the existing guarded-edit helper before
V3.9 assessment; captured raw response bytes are not rewritten.

A new frozen source-observation contract is checked independently from the existing
source-condition contract.  Its care reconstruction shows:

- the rule-scope continuation control can qualify;
- hardening “approximately 30 hours” to definitely below 35 is blocked by the
  observation boundary;
- removing the unsupported definite threshold observation while keeping the threshold
  as a primitive unknown qualifies;
- invented new-claim or temporary-reduction status is blocked;
- current benefit receipt cannot be promoted to future continuation.

`bench/source_condition_regression.py` now records rule-scope status,
source-observation status and typed-authoring acceptance/rejection as distinct fields,
while retaining immutable before/after fixture hashes and zero live calls.

## Fresh local execution

`python3 -m compileall` succeeds for all modified/new modules and focused tests.

Nineteen focused tests pass locally across:

- V4.1 typed authoring schema controls, including delegation to the existing guarded-edit materializer;
- source-observation care controls;
- V4 release/withholding shape; and
- immutable regression-runner provenance including separate typed/observation results.

This container has the system `libz3.so.4` runtime (4.13.3) but no reusable Python
`z3` module.  A temporary, non-shipped exhaustive Boolean backend was therefore used
only for the Boolean solver calls in those focused tests.  The repository itself was
not given a replacement solver and no dependency was installed.  A broader attempt
also demonstrated the limit of that temporary backend: one witness/probe test does not
faithfully reproduce native Z3, and CLI subprocess tests deliberately clear
`PYTHONPATH`, so those broader checks are **not** claimed as fresh passes here.

The authoritative native-Z3 baseline remains the supplied 71-test/five-replay result at
`8e697d6`.  Before any new live pilot, this V4.1 successor should be rerun under the same
native Z3 4.16.0 environment.

## Evidence boundary

The uploaded repository still does not contain the two rejected live raw replies or
the five pilot-native bundles described in the report; the report says model evidence
stayed local.  Accordingly, the new tests preserve and reject the documented response
*shapes* but do not relabel authored reconstructions as byte-exact live replays.
`bench/source_condition_regression.py` is ready to bind those exact files when supplied.

No new model calls, retries, post-hoc response repair, score changes, or reference
changes were made in this stage.
