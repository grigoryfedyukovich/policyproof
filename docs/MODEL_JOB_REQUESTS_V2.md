# Native v3.9 model-request collection

`bench.model_job_requests_v2` is an additive, explicitly v3.9-bound operator
interface. It distinguishes
the file actually dispatched to the model from `native_job/request.json` and
extracts the native payload from either a direct native request or the new
`cross-policy-review-guided-v39-input-v1` repair wrapper. Frozen native v3.9,
transport rules, certificate semantics and historical study helpers are unchanged.
The original `bench.model_job_requests` remains v3.8-only. Identical authoring
schemas do not make the native protocols interchangeable: this successor
rejects v3.8 jobs and wrappers, and the original adapter rejects v3.9 jobs.
There is no automatic engine selection or certificate migration.

```python
from bench.model_job_requests_v2 import collect_job, load_job_requests

context = load_job_requests(
    native_job=job_directory,
    model_request_path=model_request_file,
    native_request_path=job_directory / "request.json",
    expected_model_request_sha256=dispatch_model_request_file_hash,
    expected_registration_sha256=dispatch_native_registration_file_hash,
    # Required only for a review-guided repair wrapper:
    # review_request_path=parent_comparison_request_file,
    # review_response_path=parent_raw_review_response_file,
)
payload = context.native_payload
collected = collect_job(context, report_path=new_derived_outcome_file)
native_result = collected.native_result
if collected.binary_review_eligible:
    # Build the fixed-v3 child comparison from this exact candidate,
    # certificate, observation ledger, public input and sealed target.
    pass
```

The two expected hashes are SHA-256 hashes of actual file bytes. The caller
must obtain them from its trusted, frozen dispatch registration and verify that
registration's own provenance. Computing them from the current files immediately
before calling the loader is useful only for local consistency checking; it does
not establish the intended dispatch. Request self hashes also establish
consistency, not authenticity. This module does not dispatch models or validate
an external campaign's budget, source qualification, dispatch ledger or identity.
The campaign should also freeze the adapter and native source identities before
dispatch; this operator interface does not extend the native certificate's
semantic source identity with operator helper code.

`load_job_requests` reads without writing. It checks:

- The explicit native path is the job's actual `request.json`; path checks reuse
  the native protections against symlinks, code roots and Python environments.
- Both trusted byte hashes, native registration source identity, registered
  request-byte hash, attempt budget and development settings, and native request
  self hash, protocol, kind, prompt, schema, public input, frozen target and quote
  options. Repair authoring views and supplied parent certificates run through
  the existing native verifiers. The diagnostics remain the frozen native data;
  no alternative solver witness or core is substituted.
- A direct request uses the same model and native file. A wrapper has exactly
  the existing protocol's fields, a valid self hash, the exact nested native JSON
  object and schema, and the actual native file-byte hash. Canonical JSON
  comparisons distinguish numbers from Booleans. A wrapper must wrap a repair
  with a certified parent.
- A wrapper supplies both external parent-review files. Existing fixed-v3
  verification validates the comparison request and recommendation. The context
  must match the actual raw reply bytes, recommendation and catalogs, and its
  public input, target, parent candidate, certificate and observation ledger must
  match the native repair. This validates bindings and review consistency;
  reviewers' English-source judgments remain fallible.

The frozen `JobRequestContext` retains immutable request bytes and explicit paths
and hashes. Its `native_request`, `native_payload` and `model_request` properties
return fresh dictionaries. `collect_job` revalidates the context and all supplied
files **before** calling unchanged `native.collect`. This is an operator
consistency boundary, not protection against an adversarial concurrent process
rewriting files after checks. Keep a frozen job directory under one operator.

`CollectedJob.native_result` returns the unchanged native result as a fresh
dictionary. `binary_review_eligible` requires a yes/no answer, no native errors
and independent replay of the result certificate against the native payload and
revocations, including agreement with its answer. `certificate_replayed` reports
replay separately: a failed transport can preserve a valid parent certificate
while remaining ineligible. A clean `RETAINED_VALIDATED_PARENT` is eligible even
with `applied=False` and `newly_validated=False`; its derived outcome explicitly
records retention and does not claim a new repair. Eligibility is mathematical
admissibility for another review, not source truth or successful semantic repair.

`report_path` is optional, must be outside the native job, and is exclusively
created before collection. Existing derived reports fail before native collection
and remain unchanged; choose a new versioned path after an operator failure.
A native collection exception leaves a failure report and is reraised. Native
collection still exclusively captures the first response and checks cached
artifacts; this adapter never rewrites the raw response or native artifacts.
Generated reports, logs and evaluation evidence belong in ignored local evidence
directories rather than Git.

The offline regression in `tests/test_model_job_requests_v2.py` authors a synthetic
source/program with an explicit unknown Int tally and a correct continuing-only
policy rule that is inactive for the current new claim. It collects a direct
Initial, prepares and binds a review-guided applicability-guard edit, collects
it, writes a new derived outcome and verifies its fixed-v3 child comparison.
The correct inactive rule, typed unknown and observation ledger remain intact;
the v3.9 individual and joint proofs admit the unchanged negative answer.
Separate controls cover clean Retain versus failed transport with a preserved
certificate, wrong-version jobs/wrappers, stale or malformed bindings, missing
files and exclusive report paths. No historical evidence files or live model
calls are used. Passing these controls establishes collection behavior and
mathematical replay, not model repair effectiveness or English-source truth.
