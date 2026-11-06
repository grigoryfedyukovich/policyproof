# V3.9 wrapper collection and recovered profiles

The additive operator path consists of `bench.model_job_requests_v2`,
`bench.policyproof_profiles_v2` and `profiles/registry-v2.json`. The original
adapter, profile loader, registry, source inventories and archives remain fixed.
The previously documented direct-v3.9 implementation remains unchanged.

## Collection API

The new adapter is explicitly bound to v3.9. It accepts either the actual direct
native request or a `cross-policy-review-guided-v39-input-v1` wrapper containing
the unchanged native repair request and its bound fixed-v3 parent review. Its
API matches the v3.8 adapter:

```python
from bench.model_job_requests_v2 import collect_job, load_job_requests

context = load_job_requests(
    native_job=job_directory,
    model_request_path=actual_dispatched_request,
    native_request_path=job_directory / "request.json",
    expected_model_request_sha256=frozen_dispatch_request_file_hash,
    expected_registration_sha256=frozen_native_registration_file_hash,
    # Required for a review-guided wrapper:
    # review_request_path=parent_comparison_request,
    # review_response_path=parent_first_raw_review,
)
collected = collect_job(context, report_path=new_exclusive_outcome_path)
if collected.binary_review_eligible:
    # Use this exact candidate/certificate/observation ledger for fixed-v3 review.
    result = collected.native_result
```

Expected hashes must come from the trusted frozen dispatch registration. A
self hash or a hash recomputed from current files establishes consistency only.
The loader verifies the actual/native request roles and hashes, native source
identity and schema, wrapper/context/review bindings and the exact parent before
collection. Identity comparison distinguishes Boolean flags from integers.
V3.8 requests and wrappers are rejected by v2; the old adapter remains v3.8-only.

Native collection and transport rules are unchanged. A clean binary result needs
independent certificate replay before review. Retain can preserve a valid parent
without constituting a newly successful repair; rejected transport cannot become
review-eligible merely because it preserves a parent certificate. Derived reports
are exclusive and outside the native job. First raw replies and earlier reports
remain unchanged. See the separate `MODEL_JOB_REQUESTS_V2.md` contract for details.

## Historical metadata recovery

The old stage2 working-tree mismatch scan listed five files. Four already resolve
through the strict existing `retired-artifacts.zip` loader. The active blocker
was `CHANGELOG.md`: the current document differs from its registered historical
version. The new archive contains exactly that original 65,235-byte document,
matching base SHA-256
`795c35c753761ab99e0da07b1250350af6d97a9d6059323365f13327d34ad05a`.

`registry-v2.json` pins the complete parent registry and the recovery archive.
It adds new profiles and source descriptors without replacing any historical
entry. The new loader permits only a single regular, unencrypted `CHANGELOG.md`
member with the exact original base path, size and hash. Other or duplicate
members, path aliases, symlinks, changed bytes and archive drift fail before
materialization. Backend, bench and script code cannot use this new fallback;
their registered working-tree bytes remain mandatory.

Historical effective files, definitions, descriptors and runtime metadata keep
their original identities. In particular, the v3.8 inventory remains
`4e12c5a6c1501475e429dfeed2c625b87789877a533141bef943d54b44009529`.
The old loader still reports its existing CHANGELOG mismatch. Select the new
loader explicitly to recover historical profiles without editing the live
document or concealing that old behavior.

## Isolated v3.9 profile

`commitment-repair-034-v39` extends the preserved v3.8 profile with six sources:
the two v3.9 native modules, the v2 adapter, and all three fixed-v3 source-review
modules. Its source archive and manifest are deterministic. No generated model
reply, benchmark result or new audit log is included in those source artifacts.

```sh
.venv/bin/python -B tools/build_repair_v39_profile.py --check
.venv/bin/python -B bench/policyproof_profiles_v2.py show commitment-repair-034-v39
.venv/bin/python -B bench/policyproof_profiles_v2.py materialize \
  commitment-repair-034-v39 --runtime /absolute/new-runtime
.venv/bin/python -B bench/policyproof_profiles_v2.py verify \
  commitment-repair-034-v39 --runtime /absolute/new-runtime
.venv/bin/python -B bench/policyproof_profiles_v2.py run \
  commitment-repair-034-v39 --runtime /absolute/new-runtime -- identity
```

Materialization is exclusive. Runtime verification checks the actual registered
files, rejects unregistered Python sources, and does not trust self-rehashed
runtime metadata. Execution forwards native arguments and exit status, uses a
fresh bytecode-cache prefix, and does not change Python executable permissions.
The builder verifies immutable metadata on every check; its optional
`--historical-changelog` input is needed only for the first archive construction.
It never overwrites a differing existing output or modifies the parent registry.

The native source identity belongs to the selected runtime. Backend overlays can
make it differ from the checkout's identity even when the two v3.9 module bytes
match. Import the adapter, native verifier and fixed-v3 review stack **inside the
same verified runtime**. A checkout adapter must reject a differently sourced
profile job; do not relax that check or reuse its certificates as checkout parents.
Operator helpers should run in fresh isolated processes, insert only the selected
runtime paths and use `-B` plus a new empty `-X pycache_prefix=...` for imports.
Freeze those helpers and their actual dispatch inputs separately. The profile's
registered command is the native repair controller; the adapter is an operator API.

## Qualification

Synthetic controls exercise real guard edits and clean retention while retaining
a correct inactive numeric rule, the explicit unknown and owned observations.
They replay resulting certificates and construct exact fixed-v3 child packets.
Isolated-runtime tests exercise this complete path from a foreign working
directory, including rejection by a mismatched checkout adapter.

These checks establish operator binding, packaging and mathematical consistency.
They provide no new English-source judgments, live model-performance estimate,
publication authority or automatic revision of old experiments. A live pilot
requires a separate frozen protocol, source-qualified cases and first-response
collection. Generated validation evidence stays in ignored local directories.
