# PolicyProof system reference

## Purpose

PolicyProof converts natural-language policies and claims into a constrained typed representation, reviews and publishes immutable policy models, and verifies claims using symbolic reasoning. Language models propose formalizations; deterministic code and solvers decide whether those proposals are acceptable and what follows logically.

## Trust boundary

```text
source bytes
  -> deterministic normalization and source spans
  -> structured-output policy proposals
  -> schema, provenance, type, complexity, and composition checks
  -> human review and policy tests
  -> immutable published policy version

natural-language claim
  -> independent typed translations
  -> hash binding and deterministic validation
  -> semantic alignment
  -> Z3 verification
  -> independent evaluator and optional cvc5 replay
  -> conservative verdict and replayable evidence bundle
```

The following are never trusted as authority: model prose, model confidence, raw OCR text below confidence thresholds, unreviewed rules, stale policy hashes, unvalidated identifiers, and solver results that fail independent evidence checks.

## Main subsystems

| Subsystem | Responsibility | Principal modules |
|---|---|---|
| DSL | Closed AST, sorts, declarations, rules, claims, hashes, rendering | `app.dsl.*` |
| Compiler | Z3 terms, SMT-LIB export, exact model decoding | `app.compiler.*` |
| Verification | Verdict precedence, evidence, alignment, ensembles, refinement | `app.verifier.*` |
| Documents | Normalization, spans, sections, tables, references, PDF/OCR provenance | `app.documents.*` |
| Policy builder | Unit intake, builds, composition, review, lint, tests, publication | `app.policy_builder.*` |
| Providers | Structured-output and embedding adapters | `app.llm.*`, `embedding_provider.py` |
| Evaluation | Corpus, benchmarks, certification, annotation, drift, attestations | `app.evaluation.*` |
| Storage | SQLite/PostgreSQL repositories, tenant facade, migrations, audit chain | `app.storage.*` |
| Security | HMAC/OIDC verification, membership, RBAC, revocation, middleware | `app.security.*` |
| Operations | Process isolation, telemetry, health, containers, CLI | `app.runtime.*`, `app.observability.*` |

## Verdict semantics

Verdicts are evaluated in a strict order:

1. `TOO_COMPLEX` or `POLICY_MODEL_INVALID` when deterministic validation cannot safely proceed.
2. `IMPOSSIBLE_PREMISES` when the premises contradict the policy.
3. `INVALID` when the premises are possible but the conclusion contradicts the policy.
4. `VALID` when the conclusion is entailed and independent checks succeed.
5. `SATISFIABLE_BUT_NOT_ENTAILED` when both the conclusion and its negation are possible.
6. `SOLVER_UNKNOWN` when a required solver query or high-assurance replay cannot decide.
7. `INTERNAL_VALIDATION_ERROR` when independent evidence disagrees with the primary reasoning path.

Translation-level outcomes such as ambiguity, unsupported text, and missing translations are handled before logical verdicts are approved.

## Policy lifecycle

```text
INGESTED DOCUMENT
  -> DRAFT BUILD
  -> span formalization jobs
  -> symbol composition and conflict resolution
  -> DRAFT POLICY VERSION
  -> rule/declaration review
  -> mandatory tests and source-coverage checks
  -> PUBLISHED immutable version
  -> ARCHIVED when superseded
```

A published version cannot be edited in place. Changes create a child version and a semantic diff.

## Evidence model

Evidence may contain:

- sufficient policy rule IDs and unsat cores;
- satisfying and refuting assignments;
- independent AST-evaluator status;
- primary and secondary solver statuses;
- exact SMT-LIB queries;
- policy semantic hash, claim IDs, source references, and provider metadata;
- immutable bundle and audit-chain hashes.

## Deployment modes

- **Local research:** SQLite, disabled authentication, deterministic fixtures.
- **Controlled pilot:** PostgreSQL, required authentication, real providers, strict review/test publication gates.
- **Enterprise:** OIDC, forced RLS, isolated workers, managed secrets, signed releases, monitoring and recovery controls.

Local mode is intentionally convenient but is not evidence of production isolation or model accuracy.
