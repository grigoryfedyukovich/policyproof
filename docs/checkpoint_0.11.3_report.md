# Checkpoint 0.11.3 report — Phase-2 storage hardening

## Scope

Checkpoint 0.11.3 implements the second unit-test coverage tranche: SQLite storage matrices, tenant isolation and annotation lifecycle tests, PostgreSQL adapter hardening, and guarded live PostgreSQL integration tests.

## Test expansion

The checkpoint adds **142 collected tests**:

- 34 document, version, review, test-suite, and audit tests;
- 35 build-job, verification, evidence-bundle, refinement, translation-run, embedding, and audit-head tests;
- 41 tenant, membership, ownership, scoped-resource, and annotation tests;
- 28 deterministic PostgreSQL adapter and migration tests;
- 4 guarded live PostgreSQL integration tests.

The full repository collection increases from **385 to 527 tests**.

## Storage invariants strengthened

SQLite and tenant-scoped storage now explicitly validate:

- pagination bounds;
- nonblank membership roles;
- persisted verification identities and semantic hashes;
- verification-bundle identity and immutability;
- refinement model/question/answer bindings;
- terminal parent-build failure after an expired job exhausts its attempts;
- tenant-level audit visibility without cross-tenant leakage.

## PostgreSQL hardening

The PostgreSQL adapter now:

- splits migrations without breaking strings, comments, dollar-quoted functions, or procedural blocks;
- translates qmark parameters without modifying quoted or commented question marks;
- commits the session-level maintenance setting during initialization;
- restores nested request-scope tenant state;
- pre-binds generated resources to the active tenant before forced-RLS protected inserts;
- retains `FOR UPDATE SKIP LOCKED` leasing.

The RLS migration now targets the actual `benchmark_case_annotations` and `benchmark_case_adjudications` tables.

## Live PostgreSQL CI

A dedicated GitHub Actions job starts PostgreSQL 16 and executes four integration tests covering:

1. migration completeness and idempotence;
2. generated-resource pre-binding and forced-RLS cross-tenant isolation;
3. transaction rollback after a partial document write;
4. unique concurrent build-job leasing.

The tests require an explicitly disposable database:

```text
POLICYPROOF_TEST_POSTGRES_DSN
POLICYPROOF_ALLOW_POSTGRES_TEST_RESET=1
```

They also refuse to reset a database whose name does not contain `test`.

## Local validation

In the constrained workspace:

```text
527 tests collected
138 new deterministic Phase-2 tests passed
4 live PostgreSQL tests skipped by guard
Python bytecode compilation passed
```

The live PostgreSQL job, complete Z3-backed suite, Ruff, and mypy were not executable because PostgreSQL/psycopg, `z3-solver`, Ruff, and mypy are unavailable in this workspace. No live-integration pass claim is made from the local run.
