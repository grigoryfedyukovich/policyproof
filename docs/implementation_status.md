# Implementation status — checkpoint 0.9.0

## Human evaluation operations

- Tenant-scoped annotation projects persist source and benchmark hash bindings.
- Blind assignments enforce distinct reviewers and balanced coverage.
- Annotation submissions are bound to authenticated identities and open assignments.
- Consensus, disagreement queues, and adjudication are implemented.
- Frozen or sealed projects export content-addressed benchmark packages.
- A dedicated annotation workspace is available at `/annotate`.

## Model release governance

- Certification runs can be compared case by case against a baseline.
- New false-positive `VALID` results are explicit release blockers.
- Operator attestations bind benchmark, certification, provider, model, prompt, and claims.
- Attestation secrets are read from the environment rather than API payloads.

## Quality gates

- 97 tests pass.
- Ruff and formatting pass.
- mypy passes across 72 source files.
- Full corpus integrity passes.
- A 600-case stratified regression passes.

## Explicit limitations

- The repository enables human annotation but ships no independently human-annotated benchmark.
- The included provider evidence remains deterministic replay data.
- Live-model and real-domain claims require external annotators and repeated provider runs on a hidden held-out split.
