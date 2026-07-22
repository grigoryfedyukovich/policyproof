# PolicyProof Skill Verification — Explicit Implementation Plan

**Version:** 0.1.0  
**Scope:** Engineering implementation before empirical studies  
**Target:** A working, reviewable, solver-backed skill-verification subsystem integrated with PolicyProof

## 1. Delivery strategy

Implement through eight checkpoints:

```text
SV-0  contracts and schemas
SV-1  static skill-model kernel
SV-2  execution trace and integrity
SV-3  dynamic verifier
SV-4  autoformalization and review
SV-5  symbolic test generation
SV-6  persistence, API, and UI
SV-7  hardening and pre-empirical release
```

Every checkpoint must:

- install from a clean environment;
- pass deterministic tests;
- pass Ruff and mypy;
- include regression tests;
- produce a checkpoint report and checksum;
- state untested integrations honestly.

## 2. Repository layout

Add:

```text
backend/policyproof/
  skills/
    __init__.py
    models.py
    package.py
    normalization.py
    catalog.py
    typecheck.py
    canonicalize.py
    hashes.py
    renderer.py
    linting.py
    intake.py
    review.py
    publication.py
  traces/
    __init__.py
    models.py
    normalization.py
    recorder.py
    integrity.py
    importers.py
    redaction.py
  skill_verifier/
    __init__.py
    compiler.py
    verification.py
    models.py
    evidence.py
    test_generation.py
    bundles.py
  api/
    skill_routes.py
  storage/
    skill_repository.py
    migrations/
  web/
    skills.html
    trace_review.html

tests/
  test_skill_models.py
  test_skill_package_ingestion.py
  test_skill_typecheck.py
  test_skill_hashes.py
  test_skill_linting.py
  test_trace_models.py
  test_trace_integrity.py
  test_skill_compiler.py
  test_skill_verification.py
  test_skill_test_generation.py
  test_skill_api.py
  test_skill_storage.py
  test_skill_security.py
  fixtures/
    skills/
    traces/
```

Reuse existing PolicyProof infrastructure:

- frozen Pydantic models;
- source spans and provenance;
- semantic hashing;
- review and publication states;
- Z3 and cvc5;
- verification bundles;
- tenant repository;
- audit chain;
- explicit route permissions.

## 3. SV-0 — Contracts and schemas

### Objective

Freeze the minimum wire contracts before implementation.

### Tasks

#### 3.1 Package models

Implement:

```text
SkillPackage
SkillPackageFile
SkillPackageManifest
SkillSourceRef
SkillMetadata
```

Fields:

```text
package_id
name
version
entrypoint
files
declared_tools
declared_capabilities
content_sha256
created_at
```

#### 3.2 Declarations

Implement discriminated unions:

```text
EventTypeDecl
ActionTypeDecl
ToolDecl
ArtifactTypeDecl
ContextFactDecl
StatusDecl
```

#### 3.3 Rule models

Implement a discriminated union for at least 20 rule kinds:

```text
action_requires_prior_event
action_requires_context_fact
action_forbidden
action_requires_tool
tool_forbidden_for_action
event_requires_followup_event
artifact_requires_property
artifact_requires_validation
artifact_requires_handoff
event_must_precede
event_must_follow
confirmation_required
path_must_be_within_scope
secret_must_not_be_persisted
retry_limit
failure_requires_stop
unknown_requires_abstention
result_requires_disclosure
checkpoint_requires_checks
publication_requires_approval
```

#### 3.4 Result models

Implement:

```text
SkillVerificationFinding
RuleViolation
MissingEvidence
SkillVerificationResult
SkillVerificationBundle
```

#### 3.5 JSON Schemas

Export:

```text
schemas/skill_package/1.0.json
schemas/skill_model/1.0.json
schemas/execution_trace/1.0.json
schemas/skill_verification/1.0.json
```

### Tests

- discriminated-union parsing;
- forbidden extra fields;
- invalid identifiers;
- duplicate declarations;
- invalid rule arguments;
- frozen model behavior;
- schema stability.

### Exit criteria

- version 1.0 schemas are stable;
- valid examples parse;
- malformed examples fail deterministically.

## 4. SV-1 — Static skill-model kernel

### Objective

Support hand-authored skill models without LLMs.

### Tasks

#### 4.1 Secure package ingestion

Support:

- directories;
- ZIP archives;
- `SKILL.md`;
- supporting Markdown;
- manifests.

Reject:

- absolute archive paths;
- `..`;
- symlinks;
- package-size violations;
- file-size violations.

Never execute package code blocks.

#### 4.2 Normalization

Reuse PolicyProof document normalization.

Produce stable:

```text
package_id
file_id
source_span_id
content_sha256
```

Segment:

- headings;
- paragraphs;
- bullets;
- numbered steps;
- code blocks;
- warnings;
- examples;
- templates.

#### 4.3 Typechecking

Validate:

- declaration references;
- rule argument types;
- tool and artifact identifiers;
- source ranges;
- exception targets;
- override groups;
- priorities;
- retry and timeout bounds.

Enforce limits:

```text
max rules
max declarations
max source refs
max workflow branches
max condition depth
```

#### 4.4 Canonicalization

Canonicalize:

- declarations;
- unordered identifier lists;
- rule arguments;
- source refs;
- default values.

#### 4.5 Semantic hashing

Hash:

```text
schema version
package hash
canonical declarations
canonical rules
workflow graph
evidence requirements
```

Exclude review comments and timestamps.

#### 4.6 Rendering

Generate:

- structured English;
- compact SkillDSL;
- source-linked review output.

#### 4.7 Linting

Implement:

```text
DUPLICATE_RULE
UNUSED_DECLARATION
UNKNOWN_REFERENCE
MISSING_PROVENANCE
CONTRADICTORY_RULES
UNSATISFIABLE_RULE
TAUTOLOGICAL_RULE
VACUOUS_PRECONDITION
UNREACHABLE_WORKFLOW_BRANCH
CIRCULAR_OBLIGATION
UNBOUNDED_RETRY
CONFLICTING_OVERRIDE
MISSING_EVIDENCE_RULE
UNSUPPORTED_FRAGMENT
```

#### 4.8 Publication

Draft and published states.

Require:

- hard-rule review;
- no blocking lint;
- package hash match;
- finalized semantic hash.

### Tests

- stable IDs and hashes;
- rendering;
- contradiction detection;
- retry-loop detection;
- precedence conflict;
- traversal rejection;
- publication success;
- stale package rejection.

### Exit criteria

A hand-authored model can be ingested, linted, reviewed, and published.

## 5. SV-2 — Execution trace and integrity

### Objective

Capture trustworthy finite traces independently from verification.

### Tasks

#### 5.1 Event models

Implement typed payloads for:

```text
TASK_RECEIVED
SKILL_READ
FILE_READ
FILE_WRITTEN
FILE_DELETED
TOOL_CALL
TOOL_RESULT
PROCESS_STARTED
PROCESS_EXITED
TEST_RUN
LINT_RUN
TYPECHECK_RUN
SOLVER_RUN
ARTIFACT_CREATED
ARTIFACT_VALIDATED
CHECKSUM_CREATED
DOWNLOAD_LINK_PRESENTED
USER_CONFIRMATION_REQUESTED
USER_CONFIRMATION_RECEIVED
NETWORK_REQUEST
GIT_COMMIT
GIT_TAG
GIT_PUSH
ERROR_REPORTED
LIMITATION_DISCLOSED
TASK_COMPLETED
```

#### 5.2 Normalization

Normalize:

- UTC timestamps;
- relative paths;
- status values;
- hashes;
- tool IDs;
- exit codes;
- event order.

#### 5.3 Integrity chain

Every event includes:

```text
previous_event_hash
event_hash
```

Every trace includes:

```text
first_event_hash
last_event_hash
trace_content_sha256
```

Reject:

- duplicate IDs;
- duplicate sequence numbers;
- broken links;
- non-monotonic order;
- mutated payloads.

#### 5.4 Local recorder

Implement:

```python
with TraceRecorder(task_id=..., skill_model_hash=...) as trace:
    trace.record(...)
```

Wrappers:

```text
record_tool_call
record_subprocess
record_file_write
record_artifact
record_test_result
record_git_operation
record_user_confirmation
```

#### 5.5 Importers

Support JSON and JSONL.

All path references must be sandboxed.

#### 5.6 Redaction

Support:

- omitted payloads;
- hash-only payloads;
- key-based redaction;
- environment-variable redaction;
- command-argument redaction.

### Tests

- valid chain;
- broken chain;
- reordered events;
- duplicate IDs;
- path normalization;
- redaction;
- command timeout;
- failed process;
- import limits.

### Exit criteria

A local trace can be recorded, imported, and integrity-verified.

## 6. SV-3 — Dynamic verifier

### Objective

Verify a published skill model against a normalized trace.

### Tasks

#### 6.1 Bounded compiler

Compile events into finite indexed variables:

```text
event_type[i]
status[i]
tool[i]
artifact_type[i]
path_scope[i]
timestamp[i]
```

Compile predicates:

```text
occurred
occurred_before
exists_prior
exists_following
count
last_status
property_exists
```

#### 6.2 Rule compiler

Implement Z3 compilation for all initial rule kinds.

#### 6.3 Applicability

Distinguish:

- not applicable;
- satisfied;
- violated;
- evidence missing.

#### 6.4 Open-world evidence

Represent capture completeness explicitly.

Do not treat absent events as proof that actions did not occur when capture is incomplete.

#### 6.5 Verdict precedence

Implement the specification exactly.

#### 6.6 Independent evaluator

Build a Python evaluator over normalized events.

Validate:

- violation witnesses;
- compliant scenarios;
- missing-evidence explanations.

Mismatch becomes `INTERNAL_VALIDATION_ERROR`.

#### 6.7 cvc5 replay

Export SMT-LIB and optionally recheck compliant findings.

#### 6.8 Evidence extraction

For violations:

```text
minimal rules
minimal events
source refs
explanation
```

For missing evidence:

```text
missing event types
missing artifact properties
missing capture guarantees
completion suggestions
```

### Tests

For every rule kind:

- compliant;
- violation;
- missing evidence;
- impossible context;
- timeout;
- integrity error;
- evaluator mismatch.

### Exit criteria

The verifier distinguishes compliant, non-compliant, and incomplete evidence.

## 7. SV-4 — Autoformalization and review

### Objective

Translate `SKILL.md` into typed draft rules without trusting the model.

### Tasks

#### 7.1 Structured-output envelopes

Implement:

```text
SkillUnitEnvelope
SkillRuleProposal
SkillAmbiguity
UnsupportedSkillFragment
```

#### 7.2 Prompt contract

Require the translator to:

- use only supplied rule kinds;
- use only supplied declaration IDs;
- preserve source ranges;
- distinguish examples from normative rules;
- report ambiguity;
- report unsupported text;
- emit no SMT or prose outside the schema.

#### 7.3 Redundant translation

Use three translators.

Allow:

- different models;
- prompt variants;
- local open-source providers;
- fixtures.

#### 7.4 Semantic agreement

Compare canonical rules.

Use solver-backed equivalence for complex conditions.

Statuses:

```text
AGREED
PARTIAL
AMBIGUOUS
UNKNOWN
```

#### 7.5 Repair loop

One bounded repair attempt for schema or type errors.

Do not auto-repair semantic ambiguity.

#### 7.6 Review UI

Show:

- source;
- proposed rule;
- structured English;
- raw JSON;
- translator agreement;
- approve/reject/edit;
- normative versus illustrative;
- precedence;
- exceptions;
- reviewer rationale.

#### 7.7 Publication integration

No autoformalized hard rule can publish without review.

### Tests

- agreement;
- equivalent reordering;
- disagreement;
- unsupported text;
- stale hash;
- invalid source range;
- prompt injection;
- timeout;
- partial provider failure;
- bounded repair.

### Exit criteria

A real skill package can be translated into a safe review draft.

## 8. SV-5 — Symbolic test generation

### Objective

Generate systematic traces before empirical evaluation.

### Tasks

#### 8.1 Rule-local generation

For every rule:

```text
positive trace
violation trace
missing-evidence trace
boundary trace
```

#### 8.2 Interaction generation

Generate pairwise cases for rules sharing:

- action;
- event;
- tool;
- artifact;
- path;
- override group.

#### 8.3 Workflow generation

Cover:

- every branch;
- every failure transition;
- every retry boundary;
- every publication gate.

#### 8.4 Solver-derived oracle

Expected findings must come from symbolic generation, not an LLM.

#### 8.5 Persistence

Store:

```text
test_id
skill_model_hash
generated_trace
expected_finding
target_rule_ids
generation_query_hash
```

#### 8.6 Regression runner

Run all generated tests whenever the model changes.

### Tests

- deterministic generation;
- oracle correctness;
- valid event sequence;
- interaction coverage;
- boundary coverage;
- hash binding.

### Exit criteria

Every published skill model has an executable generated suite.

## 9. SV-6 — Persistence, API, and UI

### Objective

Deliver the complete user workflow.

### Tasks

#### 9.1 SQLite

Add:

```text
skill_packages
skill_package_files
skill_models
skill_model_versions
skill_rules
skill_reviews
skill_tests
execution_traces
execution_events
skill_verifications
skill_verification_bundles
```

#### 9.2 PostgreSQL

Add:

- equivalent schema;
- tenant IDs;
- indexes;
- RLS;
- concurrency-safe publication;
- append-only trace constraints.

#### 9.3 Tenant binding

Bind every entity to a tenant.

#### 9.4 API

Implement all specification endpoints.

Every route declares an explicit permission.

#### 9.5 UI

Create:

1. skill model review;
2. trace inspection;
3. verification evidence.

#### 9.6 Bundles

Export:

```text
skill package manifest
published model
trace manifest
normalized events
solver query and result
independent validation
violations or missing evidence
hash manifest
```

#### 9.7 CLI

```text
policyproof skill ingest
policyproof skill build
policyproof skill lint
policyproof skill publish
policyproof trace validate
policyproof skill verify
policyproof skill bundle
```

### Tests

- CRUD;
- tenant isolation;
- RLS contracts;
- permissions;
- duplicate publication;
- append-only traces;
- bundle integrity;
- UI smoke.

### Exit criteria

A user can ingest, publish, trace, verify, and export evidence.

## 10. SV-7 — Hardening and pre-empirical release

### Objective

Finish engineering readiness without empirical claims.

### Tasks

#### 10.1 Security tests

Test:

- ZIP slip;
- traversal;
- symlink escape;
- oversized package;
- oversized trace;
- malicious Markdown;
- prompt injection;
- forged event hash;
- cross-tenant access;
- unauthorized bundle access.

#### 10.2 Concurrency tests

Test:

- duplicate publication;
- duplicate trace submission;
- concurrent review;
- concurrent event append;
- stale hash;
- duplicate verification.

#### 10.3 Internal performance tests

Exercise:

- 100-rule skill model;
- 1,000-event trace;
- 10,000 generated tests;
- bundle creation;
- integrity verification.

Use results to set engineering limits, not external claims.

#### 10.4 Failure injection

Inject:

- Z3 timeout;
- cvc5 unavailable;
- provider timeout;
- malformed output;
- database disconnect;
- partial trace;
- corrupt artifact;
- filesystem failure.

#### 10.5 Documentation

Produce:

```text
full internal specification
compact external specification
architecture
threat model
operator guide
trace capture guide
skill authoring guide
verification semantics guide
release checklist
```

#### 10.6 Example skills

Provide:

```text
artifact-generation skill
repository-release skill
PDF-processing skill
email-sending skill
solver-verification skill
```

Each includes compliant and non-compliant traces.

#### 10.7 Release gate

Require:

```text
tests pass
Ruff passes
format check passes
mypy passes
clean archive retest passes
example models publish
generated suites pass
bundles self-verify
no unresolved P0/P1 findings
```

### Exit criteria

Ready to design empirical studies, with no empirical effectiveness claim.

## 11. Dependency order

```text
models
-> schemas
-> package ingestion
-> normalization
-> typechecking
-> canonicalization and hashing
-> renderer
-> linter
-> publication
-> trace models
-> integrity
-> recorder
-> compiler
-> verifier
-> independent evaluator
-> evidence
-> cvc5
-> autoformalization
-> review UI
-> test generation
-> persistence
-> API
-> bundles
-> hardening
```

## 12. Staffing

Recommended:

```text
1 formal methods engineer
1 backend engineer
1 LLM/prompt engineer
1 frontend/product engineer
```

Part-time:

```text
security reviewer
developer tooling engineer
skill authors
```

## 13. Estimated effort

| Checkpoint | Effort |
|---|---:|
| SV-0 | 1 week |
| SV-1 | 2–3 weeks |
| SV-2 | 2 weeks |
| SV-3 | 3 weeks |
| SV-4 | 2–3 weeks |
| SV-5 | 2 weeks |
| SV-6 | 3–4 weeks |
| SV-7 | 2–3 weeks |

Total:

```text
17–21 engineering weeks
```

With four contributors, a pre-empirical release may take roughly 6–10 calendar weeks. These are planning estimates.

## 14. Pre-empirical test target

Target at least:

```text
100 rule-schema tests
100 lint/typecheck tests
200 trace-integrity tests
400 dynamic-verification tests
150 autoformalization tests
150 generated-test tests
150 API/storage/security tests
100 regression tests
```

Total:

```text
1,200+ deterministic tests
```

Generate engineering assets:

```text
50 example skill packages
5,000 synthetic traces
15,000 simulated translator outputs
```

These are regression assets, not empirical evidence.

## 15. Definition of pre-empirical completion

Complete when:

- SkillDSL is versioned;
- at least 20 rule kinds compile;
- packages ingest safely;
- skill models publish through review;
- traces are integrity-protected;
- static and dynamic verification work;
- missing evidence differs from violation;
- Z3 and the evaluator agree;
- cvc5 replay is available;
- symbolic tests are generated;
- APIs and storage are tenant-safe;
- bundles replay;
- examples and regressions pass;
- no critical security or concurrency findings remain;
- no empirical effectiveness claim is made.

The next document should then be an empirical-study protocol.
