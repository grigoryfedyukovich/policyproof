# PolicyProof checkpoint 0.8.0 report

## Delivered

- Added benchmark package schemas for stable source references, immutable splits, provenance, license metadata, and content-addressed file manifests.
- Added two-annotator consensus, unresolved-disagreement handling, and explicit adjudication records.
- Added fixture/human provenance so generated labels cannot support human-adjudication claims.
- Added source-corpus binding, query hashes, deterministic duplicate-group split assignment, and exact/near cross-split leakage diagnostics.
- Added a 1,200-case, 2,400-annotation local governance fixture spanning six policy domains.
- Added repeated three-translator certification with provider metadata, raw output evidence, semantic fingerprints, end-to-end alignment and finding checks, latency/usage aggregation, stability analysis, conservative false-positive accounting, and canonical run hashes.
- Added CLI and API operations for benchmark generation, validation, and certification replay.

## Validation

- 91 automated tests passed.
- Ruff lint and formatting passed.
- mypy passed across 71 source files.
- Python bytecode compilation passed.
- The 6,000-query / 18,000-output source corpus passed complete integrity validation.
- The 1,200-case benchmark package resolved all cases, had zero exact cross-split duplicates, and reported two near-duplicate pairs for review.
- A 120-case test-split certification replay executed 1,080 provider calls over three repetitions and achieved 1.0 parse, semantic, alignment, exact-finding, and stability rates with zero false-positive `VALID` results.

## Limitations

The benchmark annotations are deterministic fixtures copied from synthetic gold labels. The provider run is a local replay, not a live model. No independent human adjudication, real-domain soundness, model accuracy, or external validity claim is made.
