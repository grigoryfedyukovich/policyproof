# Checkpoint 0.11.2 report — Phase-1 test hardening

## Scope

This checkpoint implements the first tranche of the unit-test coverage plan:

- CLI parser and dispatch coverage;
- API authentication-boundary and inventory contracts;
- focused middleware, permission-dependency, repository-factory, telemetry, and error-response tests;
- initial line/branch coverage configuration in CI.

It does not yet implement the Phase-2 storage matrix, live PostgreSQL CI, formal-core matrices,
or browser automation.

## Implementation

### Testable CLI architecture

`app.cli` now exposes:

```text
build_parser()
dispatch_cli(args)
main(argv=None)
```

This preserves command behavior while allowing deterministic parser and dispatch tests without
spawning subprocesses.

### CLI coverage

The new CLI suite covers:

- all 29 registered commands;
- default and explicit arguments;
- enum and role conversion;
- invalid commands and invalid choices;
- repository closure on errors;
- non-zero release-gate exits;
- server-side attestation-secret requirements.

### API contracts

The new API suite verifies:

- exactly 81 registered API operations;
- exact equality between the application route set and `docs/api_inventory.md`;
- missing-authentication rejection for every protected operation;
- stable authentication error bodies, bearer challenges, and request IDs;
- OpenAPI bearer security on every non-health operation;
- representative successful local-mode read, render, coverage, and schema operations;
- strict rejection of unknown request fields.

The inventory was corrected from 77 to 81 operations by adding the four `v0.11.1` live-LLM
routes.

### Middleware and factory coverage

Focused tests now cover:

- bounded printable-ASCII request IDs;
- replacement of missing, oversized, control-character, and non-ASCII IDs;
- stable rejection responses;
- missing and insufficient permission contexts;
- explicit/environment/default repository selection;
- SQLite URL normalization and PostgreSQL scheme selection;
- active, disabled, mismatched-role, and revoked-token membership cases;
- request-context reset and HTTP metrics;
- sanitized internal-error responses.

Two implementation defects were corrected:

1. non-ASCII request IDs could be accepted after ASGI header decoding and become mojibake;
2. sanitized internal-error responses did not preserve the request ID header.

### Coverage automation

`pyproject.toml` now enables branch coverage for `app`, and CI runs:

```bash
pytest --cov=app --cov-branch --cov-report=term-missing --cov-report=xml:coverage.xml
```

CI uploads `coverage.xml`. No global `fail_under` threshold is set until the complete
solver-enabled baseline is recorded.

## Test inventory

- Existing collected cases before this checkpoint: 221
- New Phase-1 cases: 164
- Total collected cases: 385

New files:

```text
tests/test_phase1_cli.py                       45 cases
tests/test_phase1_api_contracts.py             94 cases
tests/test_phase1_middleware_factory.py        25 cases
```

## Validation performed in this workspace

The configured package index did not provide `z3-solver`, Ruff, or mypy. Therefore, the complete
solver-backed suite and normal static-tool gate could not be rerun here.

A temporary, non-packaged Z3 import shim was used only to load modules for tests that do not
execute solver semantics.

Validated results:

- all 164 new Phase-1 tests passed;
- 51 affected existing documentation, security, provider, skill-layout, and skill-corpus tests
  passed;
- Python bytecode compilation passed for `backend` and `tests`;
- repository test collection completed with 385 cases;
- targeted branch coverage was recorded for the new test tranche.

Selected targeted coverage from the Phase-1-only run:

| Module | Line/branch coverage from targeted run |
|---|---:|
| `app.security.dependencies` | 100.0% |
| `app.storage.factory` | 100.0% |
| `app.security.middleware` | 97.9% |
| `app.main` | 92.6% |
| `app.domain.api_models` | 100.0% import/schema execution |
| `app.cli` | 64.8% |
| `app.api.routes` | 31.0% |

These percentages are not a full-suite baseline and must not be interpreted as repository-wide
coverage claims.

## Remaining Phase-1 gaps

- Success, validation, permission, conflict, and not-found cases are not yet present for every API
  operation; this checkpoint establishes authentication reachability for the entire route set.
- Several CLI helper bodies remain uncovered because their underlying corpus, solver, and
  certification operations belong to later focused matrices.
- A full normal-environment coverage report is still required before introducing coverage
  thresholds.

## Next checkpoint

Proceed with Phase 2:

1. split SQLite tests by domain;
2. cover state transitions, conflicts, rollback, and concurrency;
3. add a live PostgreSQL migration/RLS integration job;
4. begin success and domain-error matrices for the currently authentication-only API routes.
