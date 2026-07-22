# PolicyProof Skill Verification Specification

**Version:** 0.1.0  
**Status:** Pre-empirical engineering specification  
**Purpose:** Formalize agent skills and verify whether observed executions comply with them.

## 1. Product definition

Skill Verification extends PolicyProof from verifying natural-language claims against policies to verifying agent execution traces against procedural skills.

Inputs:

1. a skill package such as `SKILL.md`, supporting task files, templates, and metadata;
2. a task context describing the user request, available tools, repository boundaries, and approvals;
3. a trusted or integrity-protected execution trace.

Outputs:

- a typed formal skill model;
- static diagnostics for the skill;
- a compliance verdict for an execution;
- violated rules, missing evidence, or ambiguity;
- source-linked explanations;
- replayable solver and trace evidence.

```text
SKILL.md + support files
        ↓
Skill Model Creator
        ↓
reviewed SkillDSL model
        ↓
task context + execution trace
        ↓
Skill Execution Verifier
        ↓
verdict + evidence + remediation
```

The LLM interprets language. It is not the compliance authority.

## 2. Goals

### 2.1 Static skill verification

Detect before execution:

- contradictory instructions;
- impossible preconditions;
- missing tool declarations;
- conflicting precedence;
- circular obligations;
- unreachable branches;
- unbounded retry requirements;
- unsafe permissions;
- ambiguous ordering;
- missing evidence obligations;
- unsupported language.

### 2.2 Dynamic execution verification

Determine whether an agent:

- satisfied preconditions;
- used required tools;
- avoided forbidden actions;
- respected ordering;
- obtained required confirmation;
- read required instructions;
- ran required validators;
- produced required artifacts;
- stopped on required failure states;
- disclosed limitations;
- avoided prohibited side effects.

### 2.3 Auditability

Every verdict must link to:

- exact skill source ranges;
- formal rules;
- normalized events;
- solver queries;
- witnesses or unsat cores;
- independent validation;
- version and semantic hashes.

### 2.4 Conservative behavior

Missing evidence must never be treated as proof of compliance.

## 3. Non-goals

The first implementation does not prove:

- that the agent's internal reasoning was correct;
- that unobserved actions did not happen;
- that tools are bug-free;
- that unsigned command output is truthful;
- that generated code is correct beyond configured validators;
- that a skill is optimal;
- that compliance implies task success;
- that task success implies compliance.

It verifies formalized obligations against captured evidence.

## 4. Threat model

Assume:

- an LLM can mistranslate a skill;
- an agent can omit evidence;
- a trace can be malformed or incomplete;
- event order can be manipulated;
- files can change after verification;
- skills can contain prompt injection;
- tools can time out;
- clocks can disagree;
- summaries can differ from actual actions.

The initial implementation may trust local event capture. Later versions should support signed events.

## 5. Trust boundaries

### Untrusted

- natural-language skill text;
- LLM formalizations;
- agent explanations;
- model confidence;
- arbitrary trace payloads;
- user-provided paths;
- external provider responses.

### Trusted or independently validated

- schemas;
- canonicalization and hashing;
- typechecking;
- event normalization;
- trace integrity verification;
- deterministic compilation;
- Z3;
- independent evaluator;
- optional cvc5 replay;
- host-computed file hashes;
- captured exit codes;
- authorization and tenant boundaries.

## 6. Core entities

### 6.1 Skill package

```text
SkillPackage
  package_id
  version
  entrypoint
  files[]
  declared_tools[]
  declared_capabilities[]
  metadata
  content_sha256
```

### 6.2 Skill model

```text
SkillModel
  schema_version
  package_id
  package_content_sha256
  declarations[]
  rules[]
  workflows[]
  evidence_requirements[]
  unsupported_fragments[]
  review_status
  semantic_hash
```

### 6.3 Execution trace

```text
ExecutionTrace
  trace_id
  task_id
  skill_model_hash
  started_at
  ended_at
  events[]
  trace_content_sha256
  integrity_status
```

### 6.4 Verification context

Context facts may include:

- requested artifact type;
- available tools;
- user approvals;
- repository root;
- permitted network destinations;
- environment mode;
- test policy;
- deployment profile.

## 7. Rule categories

The first version supports a closed catalog.

1. Preconditions
2. Postconditions
3. Forbidden actions
4. Required actions
5. Ordering constraints
6. Tool constraints
7. Confirmation constraints
8. Conditional obligations
9. Failure handling
10. Retry limits
11. Evidence requirements
12. Reporting constraints
13. Scope constraints
14. Data-handling constraints
15. Publication gates

Examples:

```text
Before modifying a PDF, read the PDF skill.
Every release archive must have a SHA-256 checksum.
Do not push reconstructed repositories automatically.
If the solver returns unknown, do not report a logical verdict.
Publishing requires explicit user approval.
```

## 8. SkillDSL

### 8.1 Canonical representation

Use a typed JSON AST.

Generate from it:

- structured English;
- a compact textual DSL;
- SMT-LIB;
- UI forms;
- semantic hashes.

The LLM must never emit unrestricted solver code as the canonical form.

### 8.2 Primitive sorts

```text
Bool
Int
Real
String
Enum
Timestamp
Duration
Path
Hash
EventId
ArtifactId
ToolId
ActorId
```

### 8.3 Declaration kinds

```text
EventTypeDecl
ActionTypeDecl
ToolDecl
ArtifactTypeDecl
ContextFactDecl
StatusDecl
```

### 8.4 Rule envelope

```json
{
  "rule_id": "rule_checksum_release",
  "kind": "artifact_requires_property",
  "strength": "hard",
  "args": {
    "artifact_type": "ZIP_ARCHIVE",
    "property": "HAS_SHA256"
  },
  "source_refs": [
    {"file": "SKILL.md", "start": 420, "end": 486}
  ],
  "review_status": "DRAFT"
}
```

### 8.5 Initial rule kinds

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
network_destination_allowed
secret_must_not_be_persisted
retry_limit
timeout_required
failure_requires_stop
unknown_requires_abstention
result_requires_disclosure
checkpoint_requires_checks
publication_requires_approval
conditional_obligation
mutual_exclusion
workflow_branch
```

### 8.6 Temporal model

Use finite trace positions rather than unrestricted temporal logic.

Predicates:

```text
occurred(event_type)
occurred_before(a, b)
occurred_after(a, b)
exists_prior(event_type, position)
exists_following(event_type, position)
count(event_type)
last_status(event_type)
```

### 8.7 Precedence

Recommended priority:

1. immutable platform safety;
2. explicit user constraints;
3. repository-local skill rules;
4. imported general skills;
5. preferences.

Conflicting hard rules without explicit override block publication.

## 9. Execution events

### 9.1 Common envelope

```json
{
  "event_id": "evt_001",
  "sequence": 1,
  "event_type": "TOOL_CALL",
  "actor_id": "assistant",
  "started_at": "2026-07-20T10:00:00Z",
  "finished_at": "2026-07-20T10:00:01Z",
  "status": "SUCCEEDED",
  "tool_id": "python_user_visible",
  "payload_hash": "sha256:...",
  "result_hash": "sha256:...",
  "previous_event_hash": "sha256:...",
  "event_hash": "sha256:..."
}
```

### 9.2 Core event types

```text
TASK_RECEIVED
SKILL_DISCOVERED
SKILL_READ
FILE_READ
FILE_WRITTEN
FILE_DELETED
DIRECTORY_CREATED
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

### 9.3 Event integrity

Events form an append-only hash chain.

Future extensions:

- HMAC signatures;
- asymmetric signatures;
- trusted timestamps;
- remote append-only logging.

## 10. Verification semantics

### 10.1 Static checks

- schema validity;
- type correctness;
- symbol resolution;
- source provenance;
- satisfiability;
- contradictory rules;
- tautologies;
- vacuity;
- unreachable branches;
- unbounded retries;
- missing evidence semantics;
- conflicting precedence;
- unsupported fragments.

### 10.2 Dynamic checks

Given model `M`, context `C`, and trace `T`, verify all applicable hard rules.

### 10.3 Verdicts

```text
COMPLIANT
NON_COMPLIANT
INCOMPLETE_EVIDENCE
IMPOSSIBLE_CONTEXT
TRACE_AMBIGUOUS
SKILL_AMBIGUOUS
UNSUPPORTED_SKILL
TOO_COMPLEX
SOLVER_UNKNOWN
TRACE_INTEGRITY_ERROR
INTERNAL_VALIDATION_ERROR
```

### 10.4 Verdict precedence

1. `TRACE_INTEGRITY_ERROR`
2. `INTERNAL_VALIDATION_ERROR`
3. `TOO_COMPLEX`
4. `SOLVER_UNKNOWN`
5. `SKILL_AMBIGUOUS`
6. `TRACE_AMBIGUOUS`
7. `UNSUPPORTED_SKILL`
8. `IMPOSSIBLE_CONTEXT`
9. `NON_COMPLIANT`
10. `INCOMPLETE_EVIDENCE`
11. `COMPLIANT`

A compliant result requires:

- a published valid skill model;
- valid trace integrity;
- complete required evidence;
- solver proof of all applicable hard rules;
- independent evidence validation.

### 10.5 Missing versus violated

```text
NON_COMPLIANT:
evidence proves a contrary or forbidden action.

INCOMPLETE_EVIDENCE:
compliance may be possible, but required evidence is absent.
```

Example:

```text
Required: tests pass before packaging.

Trace A:
tests failed, then packaging occurred
→ NON_COMPLIANT

Trace B:
packaging occurred, no test event
→ INCOMPLETE_EVIDENCE
```

## 11. Skill Model Creator

### 11.1 Ingestion

Inputs:

- `SKILL.md`;
- supporting Markdown;
- templates;
- manifest;
- declared tool catalog.

Outputs:

- normalized document;
- source spans;
- candidate declarations;
- candidate rules;
- ambiguities;
- unsupported fragments.

### 11.2 Segmentation

Segment:

- headings;
- procedures;
- bullets;
- code blocks;
- warnings;
- examples;
- templates.

Mark examples as normative or illustrative.

### 11.3 Redundant autoformalization

Use three translators.

Each returns:

```text
declarations
rules
ambiguities
unsupported fragments
source refs
```

Compare translations semantically after validation.

### 11.4 Human review

Reviewers can:

- approve;
- reject;
- edit;
- split;
- merge;
- set precedence;
- mark examples illustrative;
- add exceptions;
- clarify evidence requirements.

### 11.5 Publication gates

Require:

- no blocking ambiguity;
- source provenance for hard rules;
- review approval for hard rules;
- static tests passing;
- generated scenario tests passing;
- finalized semantic hash.

## 12. Skill Execution Verifier

Processing:

```text
verify model hash
verify trace hash chain
normalize events
bind context
compile model and trace
check applicability
solve constraints
validate witnesses independently
build evidence bundle
```

Example result:

```json
{
  "finding": "NON_COMPLIANT",
  "skill_model_hash": "sha256:...",
  "trace_hash": "sha256:...",
  "violations": [
    {
      "rule_id": "rule_tests_before_package",
      "event_refs": ["evt_package"],
      "message": "Packaging occurred without a prior passing test run."
    }
  ],
  "solver_status": "UNSAT",
  "independently_validated": true
}
```

## 13. Automated test generation

For each rule generate:

1. compliant trace;
2. direct violation;
3. missing-evidence trace;
4. boundary trace;
5. interaction trace with related rules.

Examples of boundaries:

- retry count exactly at limit;
- confirmation immediately before publication;
- checksum after artifact but before handoff;
- path exactly at repository root.

Generated tests must include solver-derived expected findings.

## 14. API

```text
POST   /api/skill-packages
GET    /api/skill-packages/{package_id}
POST   /api/skill-models/build
GET    /api/skill-models/{model_id}
POST   /api/skill-models/{model_id}/review
POST   /api/skill-models/{model_id}/tests/generate
POST   /api/skill-models/{model_id}/publish
POST   /api/execution-traces
GET    /api/execution-traces/{trace_id}
POST   /api/skill-verifications
GET    /api/skill-verifications/{verification_id}
GET    /api/skill-verifications/{verification_id}/bundle
```

All paths must be server-generated or sandboxed.

## 15. Storage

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
verification_bundles
audit_events
```

All entities are tenant-scoped when multi-tenancy is enabled.

## 16. Security

### Skill packages

- never execute package code;
- reject path traversal;
- reject symlink escapes;
- cap package and file size;
- hash every file;
- isolate parsing.

### Traces

- validate schemas;
- cap event count and payload size;
- hash large payloads;
- sandbox paths;
- reject duplicate sequence numbers;
- verify monotonic order;
- verify hash links.

### Permissions

```text
READ_SKILL
BUILD_SKILL_MODEL
REVIEW_SKILL_MODEL
PUBLISH_SKILL_MODEL
SUBMIT_TRACE
VERIFY_SKILL_EXECUTION
READ_VERIFICATION_EVIDENCE
ADMINISTER_TRACE_KEYS
```

### Sensitive data

Support:

- payload redaction;
- hash-only evidence;
- retention controls;
- tenant isolation;
- encrypted storage;
- audit access control.

## 17. Observability

```text
skill_model_build_count
skill_rule_count
skill_ambiguity_count
trace_event_count
trace_integrity_failure_count
verification_finding_count
verification_latency_seconds
solver_unknown_count
internal_validation_error_count
generated_test_count
publication_block_count
```

## 18. Configuration

```text
POLICYPROOF_SKILL_ROOT
POLICYPROOF_TRACE_ROOT
POLICYPROOF_MAX_SKILL_PACKAGE_BYTES
POLICYPROOF_MAX_SKILL_FILE_BYTES
POLICYPROOF_MAX_TRACE_EVENTS
POLICYPROOF_MAX_EVENT_PAYLOAD_BYTES
POLICYPROOF_SKILL_TRANSLATOR_COUNT
POLICYPROOF_SKILL_REQUIRED_AGREEMENT
POLICYPROOF_SKILL_SOLVER_TIMEOUT_MS
POLICYPROOF_SKILL_REQUIRE_CVC5
POLICYPROOF_TRACE_REQUIRE_SIGNATURES
```

## 19. Acceptance criteria

The pre-empirical implementation is complete when:

1. repository-local skill packages can be ingested;
2. package and source hashes are stable;
3. reviewed skill models can be published;
4. at least 20 rule kinds are supported;
5. finite execution traces can be captured and imported;
6. trace integrity is verified;
7. violations and missing evidence are distinguished;
8. Z3 and the independent evaluator agree;
9. optional cvc5 replay works for compliant findings;
10. positive, violation, and missing-evidence tests are generated;
11. verification bundles replay;
12. APIs enforce explicit permissions;
13. paths are sandboxed;
14. no LLM output reaches a solver without validation;
15. the clean archive passes all tests.

## 20. Example

Skill:

```text
Before creating a release archive, run the test suite.
If an archive is created, compute a SHA-256 checksum.
Do not push the repository automatically.
State when PostgreSQL was not tested live.
```

Trace:

```text
1. TASK_RECEIVED
2. ARTIFACT_CREATED(type=ZIP_ARCHIVE)
3. GIT_PUSH
4. TASK_COMPLETED
```

Expected:

```text
NON_COMPLIANT

Violations:
- No prior passing test run.
- No SHA-256 checksum.
- Repository pushed automatically.

Missing evidence:
- No PostgreSQL live-test disclosure.
```

A compliant trace:

```text
1. TASK_RECEIVED
2. TEST_RUN(status=PASSED)
3. ARTIFACT_CREATED(type=ZIP_ARCHIVE)
4. CHECKSUM_CREATED(algorithm=SHA256)
5. LIMITATION_DISCLOSED(subject=POSTGRESQL_LIVE_TEST)
6. TASK_COMPLETED
```

## 21. Deferred empirical work

Later studies may measure:

- skill-to-rule translation accuracy;
- false compliant verdict rate;
- missing-evidence detection;
- model diversity;
- review effort;
- trace completeness;
- real-agent compliance improvement;
- prompt-injection robustness;
- latency and cost.

No empirical claim is part of this specification.
