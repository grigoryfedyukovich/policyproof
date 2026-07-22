# PolicyProof 0.5.0 - Structured Policy Authoring and Publication Specification

## 1. Objective

Checkpoint 0.5 turns the verification kernel into a source-to-publication workflow. It must preserve the existing trust boundary while allowing a reviewer to ingest a real policy document, inspect extracted structure, formalize spans through resumable workers, record accountable decisions, run persisted tests, and publish only when configured gates pass.

The LLM remains a proposal mechanism. Document structure, source offsets, schema validation, type safety, semantic comparison, test execution, publication decisions, and solver verdicts are deterministic system responsibilities.

## 2. End-to-end lifecycle

```text
source payload
  -> bounded extraction
  -> normalized document and stable spans
  -> section/table/reference structure
  -> explicit extraction gaps
  -> persisted span jobs
  -> leased provider-driven formalization
  -> deterministic intake and repair diagnostics
  -> composition and merge review
  -> draft policy version
  -> target-level human decisions
  -> persisted mandatory tests
  -> publication-readiness assessment
  -> immutable published policy version
```

## 3. Supported source formats

### 3.1 Plain text

Plain text is normalized using Unicode NFKC, canonical newlines, trailing-space removal, and deterministic blank-block normalization. It produces heading, paragraph, list, table-row, and code-block source spans.

### 3.2 Markdown

Markdown is processed without executing embedded content. The structural parser extracts:

- heading hierarchy and numbered sections;
- Markdown pipe tables and cell-relative ranges;
- section references such as `Section 2.1`;
- local anchor references such as `[fees](#fees)`;
- footnote-reference markers;
- unresolved-reference and malformed-table gaps.

### 3.3 Text-native PDF

PDF ingestion accepts a base64-encoded byte payload and uses `pypdf` text extraction. It is bounded by byte and page limits. The result records:

- extracted page text;
- page-to-normalized-offset ranges;
- pages that produced no extractable text;
- extraction exceptions as explicit non-silent gaps;
- source-byte and page-count metadata.

Scanned PDFs are not silently treated as complete. A page without extractable text becomes `EMPTY_PDF_PAGE`; OCR is deferred to a later checkpoint.

## 4. Structured document contract

`StructuredDocument` contains:

```text
document: NormalizedDocument
parser: PLAIN_TEXT | MARKDOWN | PDF_TEXT
parser_version
sections[]
tables[]
cross_references[]
gaps[]
page_ranges[]
```

### 4.1 Sections

Each `SectionNode` has a stable ID derived from document ID, heading span, title, and level. It records title, level, number, parent, heading span, contained span IDs, and a deterministic anchor.

### 4.2 Tables

Each `TableBlock` records source row spans, column count, headers, rows, and individual `TableCell` source ranges. Inconsistent row widths set `malformed=true` and create a `MALFORMED_TABLE` gap.

### 4.3 Cross-references

Cross-references are source-bound. Each reference records its exact source range, kind, label, target, and optional resolved section ID. Unresolved section and anchor references create `UNRESOLVED_REFERENCE` gaps.

### 4.4 Extraction gaps

Gaps are first-class evidence, not log-only warnings:

```text
EMPTY_PDF_PAGE
PDF_EXTRACTION_WARNING
UNRESOLVED_REFERENCE
MALFORMED_TABLE
```

Each gap has a stable ID, message, blocking flag, and optional page or span binding.

## 5. Build worker semantics

### 5.1 Job states

```text
PENDING
LEASED
RETRY_PENDING
ACCEPTED
REPAIR_REQUIRED
DEAD_LETTER
FAILED
```

### 5.2 Atomic leasing

A worker requests the next eligible job with a worker ID and bounded lease duration. The repository atomically changes the job to `LEASED`, increments `attempts`, records owner and expiration, and appends an audit event.

Only one worker can obtain a particular lease. Expired leases are returned to `RETRY_PENDING` when attempts remain, or moved to `DEAD_LETTER` after the maximum attempt count.

### 5.3 Heartbeats

A heartbeat succeeds only when:

- the job is still `LEASED`;
- the caller owns the lease;
- the existing lease has not expired.

A successful heartbeat extends the expiration. Ownership conflicts are explicit and never overwrite another worker.

### 5.4 Failure policy

Provider or worker failures preserve a bounded error message. Jobs move to `RETRY_PENDING` until the maximum attempt count, then to `DEAD_LETTER`. A dead-letter job marks its build `FAILED` and requires human intervention.

### 5.5 Provider-driven coordinator

`PolicyBuildWorker` performs one bounded iteration:

1. lease a source span;
2. load its document and optional base version;
3. invoke `PolicyUnitFormalizationService`;
4. submit the structured output through the same deterministic intake boundary used by the API;
5. accept, request repair, retry, or dead-letter the job.

The worker does not bypass source binding, Pydantic validation, typechecking, or semantic duplicate checks.

## 6. Review decisions

### 6.1 Targets

Persisted decisions apply to:

```text
RULE
SYMBOL
ENUM
ALIAS
POLICY_VERSION
```

### 6.2 Decisions

```text
APPROVE
REQUEST_CHANGES
REJECT
```

Every decision requires an identified reviewer and non-empty rationale. `UNKNOWN` and `SYSTEM` are not accepted as reviewer identities for this record.

### 6.3 Latest-decision semantics

Multiple decisions are append-only. Publication uses the latest decision per target, ordered by timestamp and stable decision ID. A later request for changes supersedes an earlier approval without rewriting history.

### 6.4 Review summary

A summary reports every declaration and rule as approved, pending, rejected, or changes requested. It is publishable only when all targets have latest `APPROVE` decisions.

Embedded `review_status` and rule author fields remain part of the DSL. Persisted decisions are a stronger optional publication gate and provide audit evidence separate from model content.

## 7. Persisted policy test suites

### 7.1 Suite model

A test suite belongs to one policy version and contains immutable typed `PolicyTestCase` records. It records name, creator, mandatory flag, and status:

```text
DRAFT
ACTIVE
ARCHIVED
```

### 7.2 Test runs

A run verifies every test against the exact policy version and stores the complete `PolicyTestResult` list, runner identity, timestamp, and aggregate pass status.

### 7.3 Mandatory suite gate

When strict test gating is enabled:

- at least one active mandatory suite must exist;
- every active mandatory suite must have a latest run;
- every latest mandatory run must pass.

A stale passing run for an older suite version is not substituted for the latest run.

## 8. Publication readiness

`PublicationReadiness` combines five independent evidence classes:

1. DSL typechecking and publishability checks;
2. blocking and non-blocking linter findings;
3. persisted review status;
4. source-coverage reports for every bound document;
5. mandatory test-suite status.

It returns:

```text
publishable
blocking_reasons[]
warnings[]
lint_findings[]
review_summary
source_coverage[]
mandatory_suite_count
passing_mandatory_suite_count
```

The readiness endpoint is diagnostic and side-effect free. Publication rechecks its configured gates transactionally; a previously displayed readiness result is not treated as authority.

## 9. Publication operation

The publication API accepts independent gate switches:

```json
{
  "actor": "publisher@example.com",
  "require_review_decisions": true,
  "require_tests": true
}
```

The operation still requires all embedded DSL publication rules and no blocking lint errors. It then applies persisted review and test gates as requested, uses an optimistic status check, archives the previous published version, publishes the draft, and appends gate evidence to the audit chain.

## 10. Translation certification

### 10.1 Purpose

The local 6,000-query and 18,000-output corpus remains the broad regression fixture. Checkpoint 0.5 adds repeated-run certification for provider rehearsal and recorded live outputs.

### 10.2 Semantic grading

Certification never compares raw JSON strings. A claim fingerprint is derived from canonical premise and conclusion expressions. A claim-set fingerprint sorts individual fingerprints so claim ordering and claim IDs do not affect grading.

### 10.3 Metrics

For each case and across the report:

- structured-output parse success rate;
- expected semantic-match rate;
- repeated-run stability;
- dominant semantic fingerprint;
- pass/fail against configurable thresholds.

A stable but consistently wrong translation does not pass semantic matching. A semantically correct but nondeterministic set of outputs can fail the stability gate.

### 10.4 Replay boundary

The checkpoint endpoint accepts recorded raw outputs. Production adapters can collect live outputs using the existing provider protocol and then submit the same records for deterministic certification.

## 11. API additions

```text
POST /api/documents/structured
GET  /api/documents
GET  /api/documents/{document_id}/structure

POST /api/build-jobs/lease
POST /api/build-jobs/{job_id}/heartbeat
POST /api/build-jobs/{job_id}/fail

POST /api/policy-models/versions/{version_id}/reviews
GET  /api/policy-models/versions/{version_id}/reviews
GET  /api/policy-models/versions/{version_id}/readiness

POST /api/policy-models/versions/{version_id}/test-suites
GET  /api/policy-models/versions/{version_id}/test-suites
POST /api/policy-models/test-suites/{suite_id}/status
POST /api/policy-models/test-suites/{suite_id}/runs

POST /api/evaluations/translation-certification-replay
```

## 12. Persistence additions

SQLite checkpoint tables:

```text
document_structures
policy_review_decisions
policy_test_suites
policy_test_suite_runs
```

Build span jobs gain:

```text
attempts
max_attempts
lease_owner
lease_expires_at
last_error
```

The schema initializer includes additive migration checks for these job columns so an existing checkpoint database can be opened without dropping data.

## 13. Browser workflow

The reviewer surface now supports:

1. structured source ingestion;
2. visible section/table/gap counts;
3. policy-unit diagnostics;
4. resumable build and composition;
5. draft version creation;
6. target-level approve/request-changes/reject actions;
7. strict readiness evaluation;
8. gated publication.

The browser remains a reviewer workspace rather than a chatbot-first interface.

## 14. Security and limits

- PDF bytes and page counts are bounded.
- Password-protected PDFs are rejected.
- Binary ingestion currently accepts PDF only.
- No PDF scripts, attachments, forms, or external links are executed.
- Worker lease duration is bounded to 5-3,600 seconds.
- Provider errors are truncated before persistence.
- Review decisions are append-only and audit chained.
- Test runs are bound to a specific policy version.
- Publication rechecks current database state under a transaction.

## 15. Acceptance criteria

Checkpoint 0.5 is complete when:

- Markdown structure extraction is deterministic;
- text-native PDF gaps are explicit;
- structured documents round-trip through storage;
- lease ownership and retry/dead-letter semantics are tested;
- a provider-driven worker uses deterministic policy-unit intake;
- persisted latest review decisions are enforced when requested;
- mandatory suites block publication until their latest runs pass;
- readiness combines source, review, lint, and test evidence;
- repeated-run certification grades normalized semantics;
- the browser exposes the new workflow;
- all prior tests remain green;
- Ruff, mypy, bytecode compilation, CLI demos, and corpus integrity pass.

## 16. Deferred scope

The following remain outside checkpoint 0.5:

- OCR for scanned PDFs;
- layout-coordinate preservation and visual PDF review overlays;
- embedding-backed symbol retrieval;
- PostgreSQL and distributed queue implementation;
- authentication, tenant isolation, and role-based authorization;
- process-isolated solver workers;
- human-authored multi-domain benchmark certification;
- production live-provider scheduling and cost governance.
