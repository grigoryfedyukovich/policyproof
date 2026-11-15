# Identity-only primary-image acquisition

`bench.answer_specific_primary_asset_identity` is an opt-in acquisition profile
for frozen AIC artwork snapshots. It removes an unrelated work-status prerequisite
from acquisition while keeping exact identity checks. The legacy document parser
and `answer_specific_asset_evidence` resolver retain their original contracts.

`observe_work_identity(registration, artwork_raw)` requires:

- a strict positive expected artwork ID and an exact supported HTTPS artwork URL;
- the expected SHA-256 of the literal artwork bytes;
- one JSON data object, a matching typed artwork ID, and a valid primary image UUID.

It preserves missing, null, present and invalid work-status fields independently.
The work's public-domain flag or copyright notice is not required to derive the
primary image URL and is never used as an image-licence substitute. Duplicate JSON
keys, malformed/foreign IDs, unsupported URLs and missing/null primary UUIDs cannot
authorize a GET. There is no free-form alternate image argument.

## Capture and replay

```python
from bench.answer_specific_primary_asset_identity import (
    freeze_primary_asset,
    verify_acquisition,
)

registration = {
    "run_id": "registered-run",
    "object_id": expected_object_id,
    "artwork_source_url": frozen_artwork_url,
    "artwork_snapshot_sha256": frozen_artwork_byte_sha256,
    "maximum_fetches": 1,
}
result = freeze_primary_asset(new_directory, registration, frozen_artwork_bytes)
assert verify_acquisition(new_directory) == result
```

This is an explicitly registered network operation when used with the default
transport. Freeze the run's full call/GET budget, cases and evidence routes first.
The operation reserves a new directory and records registration, artwork bytes,
typed identity and acquisition intent before calling the existing bounded
[HTTP collector](ANSWER_SPECIFIC_AIC_HTTP_CAPTURE_V1.md). The collector reserves its
own intent before the single derived `/api/v1/images/UUID` GET. Redirects, retries,
alternate images and page fetches are disabled. HTTP status, headers, error body,
truncation and missing-body failures remain recorded. `opener` is an injectable
transport for offline tests, with the same receipt contract.

Invalid registration, bounds or oversized/non-byte artwork inputs raise before
writing. A registered snapshot whose identity/hash fails produces a zero-GET
resolution. A transport failure consumes the one registered GET attempt.
Interrupted directories and partial captures remain reserved; rerunning against
the same directory cannot send another request. Missing receipts/resolutions
fail replay and must remain operational failures in the caller's denominator.

`verify_acquisition` is offline. It reconstructs the identity, checks the frozen
capture's exact URL and bounds, verifies raw bytes/receipts, and recomputes the
route. It rejects mutated or resealed route claims, coerced observations, changed
limits, unexpected captures and symlinked source artifacts.

## Typed routes and native intake

| `route.disposition` | Meaning and next operation |
| --- | --- |
| `image_credit_ready` | Exact image ID and reverse artwork association match; a nonempty literal credit string passes the existing image-record parser. Independently assess that statement under the full policy/question. |
| `page_evidence_required` | Identity matches, but credit is missing, null, invalid, empty or whitespace-only. Preserve its actual state. Any page evidence needs a separately registered capture and exact canonical/hero/caption proof. |
| `identity_failure` | The frozen artwork identity or returned image/reverse artwork join is unresolved. Do not supply a substitute image or native designation fact. |
| `transport_failure` | The registered image GET did not complete successfully at the exact URL within its bounds. Retain diagnostics; do not silently fetch another route. |

`route.http_request_count` is a strict integer, zero or one. All routes retain
`publication_authority="none"`, `semantic_truth_verified=false` and
`source_authenticity_verified=false`. A ready credit string such as `Copyrighted`
or `0` is preserved literally; the routing code does not turn it into NO or CC0.
It never computes a fallback website caption from work-level fields.

For `image_credit_ready`, `parsed_image_record` is an unchanged supported
`answer_specific_document_records` image parse. It can be passed to existing
[V2 intake](ANSWER_SPECIFIC_FACT_COMPLETION_V2.md), together with the exact captured
image bytes and quote spans. Review and freeze the original-target correspondence,
snapshot basis and context compatibility first. The selected UUID must match any
image already specified by that target; a new primary UUID cannot silently replace
the user's image. Use the [P0 schema presentation and dispatch preflight](ANSWER_SPECIFIC_EXPERIMENT_IO.md#schema-and-dispatch-preflight)
for future model calls.

The acquisition result is not evidence that every third-party right is cleared.
Keep every original question conjunct and independent uncertainty. A positive
program designation can settle designation while a broader clearance question
remains unknown. Binary release still requires the unchanged independent native
review; no route, parser flag or hash grants publication authority.
