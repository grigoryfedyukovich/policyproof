# Implementation status - checkpoint 0.8.0

## Benchmark governance

- Content-addressed benchmark packages bind source corpus, policy hashes, query hashes, split assignments, and file hashes.
- Distinct-annotator consensus and explicit adjudication resolve labels.
- Fixture annotations are first-class and cannot be confused with human judgments.
- Exact duplicate queries remain within one split; near-duplicate leakage is reported.
- The bundled governance fixture contains 1,200 cases and 2,400 annotations.

## Provider certification

- Three translator calls are run per case and repeated across configurable rounds.
- Provider/model/request metadata, raw outputs, usage, and call latency are retained.
- Intake, semantic matching, alignment, exact findings, false-positive `VALID` decisions, and run stability are measured.
- Certification reports are content-addressed and self-verifying.
- Local corpus replay exercises the complete protocol without network credentials.

## Quality gates

- 91 tests pass.
- Ruff passes.
- mypy passes across 71 source files.
- Full corpus integrity passes.
- Benchmark package integrity and source binding pass.
- The stored 120-case / 1,080-call replay passes all configured gates.

## Explicit limitations

- No included annotation is an independent human judgment.
- No included provider call is a live LLM request.
- PostgreSQL RLS, external OIDC, real embeddings, scanned-document OCR, and a naturally occurring held-out benchmark remain later work.
