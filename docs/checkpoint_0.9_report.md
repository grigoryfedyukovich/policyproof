# PolicyProof checkpoint 0.9.0 report

## Delivered

- Persisted tenant-scoped annotation projects with `DRAFT`, `ACTIVE`, `FROZEN`, and `SEALED` lifecycle states.
- Balanced blind assignment with independent-annotator enforcement, open-assignment reuse, release handling, and split filtering.
- Blind case views containing source query and policy context without expected labels or prior reviewer output.
- Server-bound annotation intake, consensus progress, disagreement queues, and accountable adjudication.
- Content-addressed project export with fixture provenance and independent-human-adjudication status.
- Baseline-versus-candidate certification drift reports with case-level regression reasons and false-positive `VALID` detection.
- HMAC-SHA256 release attestations bound to benchmark and certification hashes, with environment-only signing secrets.
- `/annotate` browser workflow and new API and CLI operations.
- PostgreSQL migration 0002 and ordered migration loading.
- Faster single-case corpus access that no longer loads all 18,000 translator outputs.

## Validation

- 97 automated tests passed.
- Ruff lint and formatting passed.
- mypy passed across 72 source files.
- Python bytecode compilation passed.
- Annotation-workspace JavaScript syntax validation passed.
- The full 6,000-query / 18,000-output corpus passed integrity validation.
- A 600-case / 1,800-output stratified regression passed.

## Limitations

- No included project contains genuine independent human judgments.
- No live provider was called in this environment.
- Release signing uses a self-hosted symmetric HMAC adapter; managed asymmetric signing remains the production target.
- PostgreSQL schema parity is implemented and statically exercised, but no live PostgreSQL server was available for this checkpoint.
- Real-domain recruitment, annotator training, inter-annotator agreement analysis, and hidden-test operations remain external operational work.
