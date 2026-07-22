# PolicyProof compact external specification

**Version:** 0.10.2  
**Status:** high-level external contract  
**Audience:** integrators, reviewers, security teams, domain experts, and storage operators

## 1. Product definition

PolicyProof is a neurosymbolic platform for converting natural-language policies and claims into a reviewable typed representation and verifying them with symbolic solvers.

The product separates two activities:

1. **Policy construction:** turn source documents into a versioned, reviewed policy model.
2. **Claim verification:** translate a natural-language statement into formal claims and determine whether those claims follow from a published policy model.

The LLM is a language interface. It is never the authority for logical validity.

## 2. Primary goals

PolicyProof must provide:

- conservative logical verification;
- source-linked and reviewable formalizations;
- explicit ambiguity and abstention;
- independently checkable solver evidence;
- immutable policy versions and verification bundles;
- tenant isolation and accountable audit records;
- reproducible evaluation and release certification;
- bounded integration with local or hosted LLMs.

## 3. Non-goals

PolicyProof does not guarantee that:

- an unreviewed policy model accurately represents the source document;
- vague concepts such as “reasonable” or “material” have one formal meaning;
- missing external facts can be inferred safely;
- synthetic benchmarks establish real-domain soundness;
- a solver verdict is useful when the translated premises or conclusions are wrong.

The correct outcome may be ambiguity, unsupported content, missing facts, solver unknown, or human escalation.

## 4. Trust boundary

```text
source document
  -> deterministic normalization and source spans
  -> LLM policy-unit proposals
  -> schema, provenance, type, and complexity validation
  -> composition, linting, tests, and human review
  -> immutable published policy model

question and answer
  -> independent LLM claim translations
  -> schema and policy-hash binding
  -> semantic alignment
  -> Z3 verification
  -> optional cvc5 replay
  -> independently validated witnesses and evidence bundle
```

No raw LLM output may reach a solver or persistent policy version without deterministic validation.

## 5. Core components

### 5.1 Document service

The document service accepts text, Markdown, and text-native or OCR-assisted PDF input.

It produces:

- normalized text;
- stable source spans;
- sections, tables, references, and extraction gaps;
- page ranges and optional visual bounding boxes;
- source and normalized content hashes.

All formal rules must retain exact provenance into normalized source text.

### 5.2 Policy Model Creator

The Policy Model Creator:

1. divides a document into formalization units;
2. requests typed LLM proposals;
3. diagnoses malformed or unsupported proposals;
4. retrieves possible existing symbols;
5. composes units into a single model;
6. reports symbol and rule conflicts;
7. runs linting and policy tests;
8. records reviewer decisions;
9. publishes an immutable version only after configured gates pass.

### 5.3 Answer Verifier

The Answer Verifier:

1. decomposes natural-language content into premise-conclusion claims;
2. obtains redundant translations from independent translators;
3. compares translations semantically using the policy model;
4. verifies accepted groups with Z3;
5. optionally replays accepted validity claims with cvc5;
6. validates returned models using an independent evaluator;
7. emits structured evidence and corrective feedback.

### 5.4 Refinement service

For non-valid results, a bounded refinement loop may ask an answer model to revise the answer.

Every revision must:

- use solver-grounded feedback;
- avoid adding unsupported facts;
- be translated again by the full translator ensemble;
- be verified from scratch;
- stop on validity, repetition, ambiguity, error, or iteration limit.

### 5.5 Evaluation and governance

The evaluation subsystem supports:

- synthetic regression corpora;
- governed development, validation, and hidden test splits;
- independent annotations and adjudication;
- repeated provider certification;
- exact finding metrics and confusion matrices;
- false-positive `VALID` gates;
- drift reports and signed release attestations.

Synthetic and fixture evidence must remain clearly separated from human and live-provider evidence.

## 6. PolicyDSL

The canonical representation is a typed JSON AST. Human-readable DSL and structured English are deterministic projections of that AST.

Supported core sorts:

- Boolean;
- integer;
- real with exact rational constants;
- finite enumerations.

Supported expression families include:

- references and constants;
- Boolean connectives;
- implication;
- equality and ordered comparison;
- addition, subtraction, multiplication, and exact real division.

The production fragment is quantifier-free. Complexity limits apply to depth, node count, and arithmetic degree.

A policy module contains:

```text
module identity and metadata
declarations
  - symbols
  - enumerations
  - aliases
rules
  - stable rule ID
  - expression
  - source references
  - author and review state
```

A claim contains:

```text
claim ID
premise expression
conclusion expression
source text or source span references
```

## 7. Verification findings

Findings follow conservative precedence.

### `TOO_COMPLEX`

The policy or claim exceeds configured complexity limits.

### `TRANSLATION_AMBIGUOUS`

The required translator agreement is not established.

### `NO_TRANSLATION`

No supported formal claim could be produced.

### `IMPOSSIBLE_PREMISES`

The policy entails that the premises cannot hold.

### `INVALID`

The policy and premises entail the negation of the conclusion.

### `VALID`

The premises are possible and the policy plus premises entail the conclusion.

### `SATISFIABLE_BUT_NOT_ENTAILED`

The conclusion can be true or false under different models satisfying the policy and premises.

### `SOLVER_UNKNOWN`

A required solver query timed out or returned unknown.

### `INTERNAL_VALIDATION_ERROR`

The solver result, decoded evidence, independent evaluator, or secondary solver disagreed.

`VALID` must never be produced through vacuous entailment from contradictory premises.

## 8. Evidence contract

A verification result may include:

- canonical claim translation;
- translation support and missing translators;
- exact policy semantic hash;
- relevant rules or unsat-core identifiers;
- satisfying or counterexample assignments;
- independent witness-validation status;
- SMT-LIB query text;
- primary and secondary solver outcomes;
- timing and complexity metadata.

Persisted verification bundles are immutable and content-addressed.

## 9. Policy publication

A policy version is publishable only when configured requirements pass.

Typical gates include:

- schema and type validity;
- no blocking lint findings;
- sufficient source coverage;
- reviewer approval for every required target;
- reviewer identity and rationale;
- passing mandatory policy tests;
- no unresolved composition conflicts;
- stable semantic hash.

Publishing archives the previously published version without modifying it.

## 10. LLM provider contract

A structured-output provider receives:

- compact rule or claim instructions;
- the exact policy semantic hash;
- permitted symbol and enumeration vocabulary;
- relevant source spans;
- a closed JSON Schema.

The provider must return only the requested structured object.

Runtime controls include:

- bounded input and output size;
- timeouts and limited retries;
- process isolation where configured;
- model, prompt, schema, and provider version recording;
- raw-output hashing and optional encrypted evidence retention;
- no automatic activation of proposed rules.

Local providers may use Ollama, llama.cpp, vLLM, or Transformers-backed adapters. Hosted providers implement the same structured-output interface.

## 11. Persistence

### 11.1 Transactional metadata

PostgreSQL is the production metadata store. SQLite is supported for local development and deterministic tests.

Transactional records include:

- tenants, users, memberships, and token revocations;
- documents and source spans;
- policy builds, jobs, models, and versions;
- review decisions and policy tests;
- verification and refinement records;
- annotation projects, assignments, labels, and adjudications;
- artifact references and audit events.

### 11.2 External artifact storage

Large or immutable artifacts should not be stored as ordinary Git blobs or large database rows.

Examples:

- corpus JSONL shards;
- benchmark packages;
- raw provider outputs;
- certification reports;
- OCR page images;
- verification bundles and bulk SMT evidence;
- exported annotation packages.

Production deployments should use an S3-compatible or equivalent object store. Local development may use a filesystem adapter.

Every external artifact is represented by an immutable reference:

```json
{
  "artifact_id": "artifact_...",
  "tenant_id": "tenant_...",
  "kind": "CERTIFICATION_RUN",
  "uri": "s3://bucket/key",
  "sha256": "64 lowercase hexadecimal characters",
  "byte_count": 12345,
  "media_type": "application/json",
  "created_at": "RFC3339 timestamp",
  "encryption": "provider-managed or customer-managed key identifier",
  "retention_class": "TEMPORARY | EVIDENCE | REGULATED",
  "source_binding": "optional manifest or policy hash"
}
```

Required artifact-store behavior:

- write to a temporary key;
- compute and verify SHA-256 while streaming;
- finalize with create-only or versioned semantics;
- never overwrite an immutable evidence object;
- verify hash and size on read;
- enforce tenant-scoped prefixes and authorization;
- support retention, legal hold, and deletion policy;
- log every create, read, export, and delete operation;
- avoid exposing storage credentials or unrestricted server paths to clients.

API callers submit logical artifact IDs or sandboxed paths, never arbitrary host filesystem paths.

The evaluation filesystem adapter restricts all input and output paths to `POLICYPROOF_EVAL_ROOT`, resolves symlinks, rejects traversal, and prevents deleting the root itself.

### 11.3 Git storage policy

Git should contain:

- source code;
- migrations;
- schemas;
- manifests;
- generators;
- small representative fixtures;
- documentation and tests.

Large generated corpora and release artifacts should use external object storage, release assets, or Git LFS. Their hashes and regeneration instructions remain in Git.

## 12. Security

### 12.1 Identity

Supported authentication modes:

- HMAC-signed local bearer tokens;
- asymmetric OIDC JWTs using an HTTPS or injected JWKS provider.

OIDC validation requires:

- an explicit signature-algorithm allowlist;
- issuer and audience checks;
- signature verification;
- deterministic timestamp checks when a trusted clock is supplied;
- key caching tied to JWKS content;
- tenant, subject, and role claim validation.

Persisted membership is authoritative even when a token contains broader roles.

### 12.2 Authorization and isolation

Every API route declares an explicit permission.

Production PostgreSQL uses transaction-local tenant context and forced row-level security. Cross-tenant resource access returns not-found semantics where appropriate.

Process isolation may enforce wall-clock, CPU, and memory limits around solver and provider calls.

### 12.3 Path and provider safety

- evaluation paths are sandboxed below a configured root;
- OCR and embedding providers are injected through typed interfaces;
- low-confidence OCR creates blocking extraction gaps;
- provider errors are sanitized at API boundaries;
- secrets are loaded from environment or a secret manager;
- no default production secret is permitted.

## 13. Auditability

Audit events form an append-only SHA-256 chain.

Normal verification checks continue from a cached verified watermark. A full genesis-to-head verification is available as an explicit operational job.

Audit records include:

- actor;
- tenant-bound aggregate;
- event type;
- timestamp;
- canonical payload;
- previous hash and event hash.

Release attestations bind a benchmark package, certification run, provider/model configuration, operator, and declared release claims.

## 14. API groups

The external API is organized into:

- health and session;
- documents and structured ingestion;
- policy models, versions, linting, rendering, and publication;
- build jobs and policy-unit proposals;
- review decisions and policy tests;
- translations, alignment, and verification;
- refinement and evidence bundles;
- symbol retrieval and merge previews;
- evaluation, benchmark, and certification operations;
- annotation and adjudication workflows;
- tenants, users, memberships, and token revocation;
- audit and metrics.

The API does not accept executable Python, SMT, or unrestricted filesystem paths from LLMs or ordinary users.

## 15. Testing strategy

Required automated layers:

1. DSL construction, type, canonicalization, and hash tests.
2. Z3 and independent-evaluator agreement tests.
3. cvc5 replay tests for high-assurance validity.
4. verdict-precedence and evidence-validation tests.
5. malformed and adversarial structured-output tests.
6. document, OCR, provenance, and page-range tests.
7. persistence, concurrency, migration, and audit tests.
8. RBAC, OIDC, token, tenant, and RLS tests.
9. artifact integrity and path-sandbox tests.
10. corpus, benchmark, annotation, certification, and drift tests.
11. live-provider and real-database integration tests before production.

## 16. Release metrics

The primary safety metric is the rate of false-positive `VALID` decisions across all requests.

Reports also include:

- precision and recall for `VALID`;
- exact per-finding accuracy;
- confusion matrix;
- translation parse and semantic-agreement rates;
- solver unknown and internal-error rates;
- latency and provider usage;
- confidence intervals;
- revision success and iteration counts.

A release must not pass when it introduces a new false-positive `VALID` result on the protected benchmark.

## 17. Deployment profiles

### Local research

- SQLite;
- local filesystem artifact store;
- deterministic or local open-weight models;
- Z3 with optional local cvc5;
- authentication optional.

### Controlled pilot

- PostgreSQL;
- required authentication and tenant isolation;
- object storage for evidence and corpora;
- process-isolated solver/provider execution;
- human-reviewed policy versions;
- repeated live-provider certification.

### Regulated production

- externally managed OIDC;
- forced PostgreSQL RLS and connection pooling;
- encrypted, versioned object storage;
- retention, deletion, backup, and legal-hold controls;
- independent human benchmark and domain review;
- load, soak, failover, and disaster-recovery evidence;
- penetration testing and external security review;
- documented SLOs and incident response.

## 18. Completion criteria for 1.0

Version 1.0 requires more than feature completeness.

Required evidence includes:

- live PostgreSQL and RLS isolation tests;
- live OIDC key rotation and claim tests;
- live LLM structured-output certification;
- target-domain OCR and retrieval evaluation;
- independently annotated hidden benchmark results;
- real policy-model review by subject-matter experts;
- operational load, backup, restore, and failure drills;
- external security assessment;
- a signed release attestation tied to immutable artifacts.

Until those conditions are met, PolicyProof should be described as a research or controlled-pilot platform rather than a proven regulated-industry guardrail.
