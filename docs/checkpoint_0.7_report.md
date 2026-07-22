# PolicyProof checkpoint 0.7.0 report

## Delivered

- Completed the 0.6 review remediation across tenant audit isolation, process cleanup, PostgreSQL write atomicity, RBAC, worker failure handling, build composition, version reporting, and metrics access.
- Added persistent token revocation and canonical bearer-token validation.
- Split operational concerns into authentication and observability middleware while keeping permissions route-local.
- Reused compiled policies across alignment, tests, corpus replay, and evaluation.
- Added exact finding metrics and confusion reporting.
- Added a content-addressed 600-case PolicyLogicBench pilot manifest, API/CLI runner, replayable report, and conservative release gate.

## Validation

- 87 automated tests.
- Ruff lint and formatting.
- mypy over 69 source files.
- Python bytecode compilation.
- Full corpus integrity: 6,000 queries and 18,000 outputs.
- Stratified regression: 600 cases and 1,800 outputs.
- Pilot release run: 600 cases, 720 gold claims, and 1,800 outputs; all intake, alignment, and exact-finding checks passed.

## Remaining limitations

- The pilot is synthetic and reuses the locally generated corpus. It does not establish external validity.
- No live PostgreSQL service, live embedding provider, external OIDC provider, or live LLM credentials were available for this build environment.
- PostgreSQL row-level security, external token introspection, scanned-document OCR, and an independently adjudicated real-domain benchmark remain later work.
