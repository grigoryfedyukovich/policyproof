# Test strategy

## Objectives

The test program protects four distinct properties:

1. **Kernel correctness:** the AST, type system, canonicalization, solver compilation, verdict order, and evidence checks agree.
2. **Boundary safety:** malformed, stale, ambiguous, unsupported, or adversarial provider outputs cannot become active logic.
3. **System integrity:** persistence, tenant isolation, audit chains, publication, annotation, and release artifacts preserve invariants.
4. **Empirical reliability:** live translators and real policies meet measured soundness and stability gates.

Synthetic regression success is not interchangeable with empirical reliability.

## Test layers

| Layer | Scope | Current mechanism | 1.0 expectation |
|---|---|---|---|
| Unit | AST, validators, renderers, compilers, metrics | Pytest matrices | Required on every commit |
| Metamorphic | Reordering, normalization, equivalent formulas, hash stability | Deterministic parameterized tests | Required on every commit |
| Component | intake, alignment, storage, policy builds, review, bundles | SQLite and fixture providers | Required on every commit |
| Contract | OIDC, OCR, embedding, PostgreSQL SQL/RLS, provider schemas | Local fake transports and migration checks | Required on every commit |
| Integration | Real PostgreSQL, cvc5, OIDC/JWKS, provider sandboxes | Partially available | Required before release candidate |
| End-to-end | browser/API policy authoring through verification and export | TestClient plus fixture workflows | Required before release candidate |
| Regression corpus | 6,000 queries and 18,000 translator outputs | Content-addressed local corpus | Full run nightly; stratified run on commit |
| Skill regression corpus | 50 packages, 5,000 traces, 15,000 translator outputs, 1,200 vectors | Hash-chained synthetic corpus | Full deterministic run on commit |
| Human benchmark | independently annotated hidden policy cases | Workflow implemented; evidence absent | Required for domain release |
| Live certification | repeated multi-translator runs | Protocol implemented; fixture replay only | Required for every model/prompt/schema change |
| Operational | load, concurrency, chaos, backup/restore, migration rollback | Not complete | Required for production launch |
| Security | route authorization, token/RLS isolation, fuzzing, penetration test | Strong unit contracts; external test absent | Required for production launch |

## Required invariants

- Module semantic hashes are insensitive to presentation and tuple ordering.
- Every accepted translation is bound to the exact policy semantic hash.
- No LLM or OCR output reaches a solver without schema and semantic validation.
- A `VALID` verdict cannot be returned from contradictory premises.
- Witness assignments must satisfy the policy under the independent evaluator.
- Solver uncertainty never becomes disagreement or validity silently.
- Published policy versions are immutable and source-linked.
- Cross-tenant resources are indistinguishable from missing resources.
- Evaluation API paths cannot escape the configured storage root through traversal or symlinks.
- Fixture labels cannot satisfy independent-human-adjudication gates.
- Release artifacts detect tampering and bind all relevant versions.
- Skill traces distinguish explicit violations from incomplete evidence and detect hash-chain tampering.

## Test data policy

Test data is separated into:

- small hand-authored unit fixtures;
- generated adversarial and metamorphic fixtures;
- deterministic synthetic corpus;
- governance fixtures explicitly marked `fixture_annotation=true`;
- independently annotated hidden benchmark data;
- live-provider run evidence.

Only the final two categories may support external accuracy or soundness claims.

## Release gates

A release candidate must pass:

```text
pytest
ruff check .
ruff format --check .
mypy backend
policyproof verify-corpus evals/corpus/v0.1
policyproof run-corpus-regression evals/corpus/v0.1 --limit 600
policyproof verify-skill-corpus evals/skill_corpus
policyproof run-skill-corpus-regression evals/skill_corpus
policyproof verify-benchmark-package <sealed-package>
policyproof verify-release-attestation <attestation>
```

Production release additionally requires live PostgreSQL/OIDC/provider integration, hidden benchmark certification, backup/restore rehearsal, and security sign-off.

## Checkpoint 0.11.2 Phase-1 coverage expansion

The first coverage-expansion tranche establishes executable-surface contracts before deeper
storage and solver matrices:

- every one of the 29 CLI commands is parser- and dispatch-tested;
- every protected API operation is called without credentials and must fail at the
  authentication boundary before body or resource processing;
- the Markdown API inventory must exactly match the 81 registered operations;
- OpenAPI must declare bearer security for every non-health API operation;
- request IDs, permission dependencies, repository selection, membership enforcement,
  revocation, telemetry, and internal-error sanitization have focused tests;
- CI runs branch coverage and publishes `coverage.xml` as an artifact.

No global `fail_under` threshold is set until the complete solver-enabled baseline is measured.
New changes should preserve or increase total coverage, and trust-boundary changes should target
at least 90% changed-line coverage.


## Checkpoint 0.11.3 Phase-2 storage expansion

The second coverage tranche deepens storage, tenancy, and PostgreSQL behavior:

- SQLite tests cover transaction rollback, immutable IDs, lifecycle transitions, pagination, malformed persisted payloads, build leasing, evidence binding, and audit-chain behavior;
- tenant tests cover ownership immutability, cross-tenant not-found semantics, role normalization, scoped model/build access, tenant audit visibility, and annotation assignment invariants;
- PostgreSQL adapter tests cover safe qmark translation, migration statement splitting, nested transaction contexts, request-scope restoration, and RLS resource pre-binding;
- a dedicated PostgreSQL 16 CI job resets an explicitly disposable test database and verifies migration idempotence, forced-RLS isolation, transaction rollback, and unique concurrent leasing;
- destructive live database tests require both `POLICYPROOF_TEST_POSTGRES_DSN` and `POLICYPROOF_ALLOW_POSTGRES_TEST_RESET=1`, and refuse to reset a database whose name does not contain `test`.

The repository now collects 527 tests. Four PostgreSQL tests are intentionally skipped outside the guarded live-integration environment.

## Checkpoint 0.11.4 Phase-3 formal-kernel expansion

The third coverage tranche isolates the deterministic formal core and solver-evidence control flow:

- the typechecker has a complete operator/sort matrix plus declaration, alias, bounds, complexity, rule, claim, and publishability failures;
- the independent evaluator has operation, exact-rational, division, rule-truth-table, assignment-type, enum, bounds, and rule-failure matrices;
- SMT-LIB export is tested for stable constraint layering, all query kinds, precompiled-policy reuse, and unsupported-kind rejection;
- primary verification orchestration is tested for every solver-status stage, verdict path, independent unsat recheck, missing model, witness failure, and internal-error boundary;
- the cvc5 adapter is tested with deterministic parser/command doubles for confirmed unsat, disagreement, unknown, unavailable, missing result, and native-boundary errors;
- native Z3 and cvc5 integration remain separate integration evidence and are not replaced by control-flow doubles.

The repository now collects 689 tests. The 162 new tests are deterministic and secret-free.

## Checkpoint 0.11.5 Phase-4 evaluation and Skill Verification expansion

The fourth coverage tranche targets generated evidence, human-evaluation governance, release certification, and the pre-empirical Skill Verification kernel:

- all 20 initial Skill Verification rule kinds have compliant, direct-violation, missing-evidence, ambiguous-capture, and boundary tests;
- trace and translation integrity tests cover canonical hashes, sequence and identity invariants, tampering, semantic fingerprints, and strict binding to package, trace, translator, and target rule;
- policy corpus tests cover generation, shard integrity, path sandboxing, record relationships, leakage diagnostics, and malformed manifests;
- benchmark package tests cover source binding, stable splits, consensus/adjudication structures, self-hashes, path containment, descriptor counts, and tampering;
- annotation and certification tests cover source changes, blind views, progress, unresolved exports, drift regressions, signed release attestations, provider accounting, latency percentiles, and finding cardinality;
- manifest-backed stores reject absolute, traversal, and symlink-escape paths before opening files.

The repository now collects 909 tests. The 220 new tests are deterministic, secret-free, and make no human-annotation or live-model quality claim. They do not replace native solver, live PostgreSQL, or live provider integration evidence.
