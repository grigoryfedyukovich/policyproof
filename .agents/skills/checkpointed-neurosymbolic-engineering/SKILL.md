---
name: checkpointed-neurosymbolic-engineering
description: Plan, implement, review, validate, package, document, and reconstruct the history of a large solver-backed or LLM-assisted software project through evidence-bearing checkpoints. Use for long-running engineering efforts where LLM outputs are constrained by typed schemas, deterministic validators, symbolic solvers, human review, and reproducible release artifacts.
---

# Checkpointed Neurosymbolic Engineering Skill

This skill captures a reliable workflow for evolving a large LLM-assisted, solver-backed system from an initial specification into a reviewable and reproducible engineering history.

It is designed for projects with one or more of these characteristics:

- natural-language input is translated into a typed DSL;
- an LLM proposes structure but is not the final authority;
- symbolic solvers, validators, or proof systems determine correctness;
- safety depends on conservative verdicts and auditable evidence;
- development spans many checkpoints and external code reviews;
- large synthetic corpora, mocks, and benchmark artifacts are generated;
- each release must be packaged, tested, documented, and reproducible.

The core pattern is:

```text
source material
  -> explicit specification
  -> small executable checkpoint
  -> tests and evidence
  -> external review
  -> targeted remediation
  -> next checkpoint
  -> consolidated documentation
  -> reproducible repository history
```

## Non-negotiable trust boundary

Treat the LLM as a language interface, proposal generator, or repair assistant.

Do not treat it as the final authority for:

- logical validity;
- policy compliance;
- solver satisfiability;
- publication readiness;
- authorization;
- benchmark truth;
- release approval.

Preferred boundary:

```text
human text
  -> LLM typed proposal
  -> schema validation
  -> semantic validation
  -> optional human confirmation
  -> deterministic compiler
  -> solver or independent validator
  -> evidence-bearing result
```

A failed or unavailable LLM call must not corrupt stored policy state or bypass deterministic checks.

---

## Core operating loop

Use this loop for every checkpoint.

### 1. Establish the authoritative inputs

Identify:

- the primary paper, requirements document, or specification;
- secondary documents whose mechanisms may be reused;
- prior checkpoint archive;
- current code review;
- explicit user priorities;
- known deferred gaps.

Do not mix requirements from unrelated documents without stating the adaptation.

Create a compact scope statement:

```text
Checkpoint:
Primary objective:
Included:
Explicitly excluded:
Compatibility constraints:
Release evidence:
```

### 2. Inspect the actual project state

Before changing code:

- extract the current checkpoint into a clean directory;
- inventory source, tests, migrations, documentation, and generated data;
- run the existing tests;
- run lint, formatting, and type checks;
- record any environmental limitations;
- identify which results are fixture-based, synthetic, or live.

Never claim that a database, provider, OCR system, model, or external solver was tested live when only mocks were used.

### 3. Implement a coherent vertical slice

Prefer one end-to-end capability over many disconnected stubs.

A vertical slice should include:

- domain model or schema;
- validation;
- deterministic execution;
- error handling;
- persistence when required;
- API or CLI surface;
- tests;
- documentation;
- operational evidence.

For LLM-backed flows, implement the deterministic intake boundary before adding a live provider.

### 4. Add tests with the implementation

Use several layers:

```text
unit tests
contract tests
negative tests
integration tests
artifact integrity tests
clean-archive tests
regression corpus tests
```

For trust-boundary code, test:

- malformed structures;
- stale hashes;
- unknown identifiers;
- arithmetic edge cases;
- solver unknown and timeout;
- duplicate submissions;
- concurrency conflicts;
- path traversal;
- authorization denial;
- tampered artifacts;
- version drift.

### 5. Validate the checkpoint

At minimum:

```bash
pytest
ruff check .
ruff format --check .
mypy <source roots>
python -m compileall <source roots>
```

Also run applicable domain checks:

- CLI smoke tests;
- API smoke tests;
- clean ZIP extraction and retest;
- JavaScript syntax validation;
- database migration checks;
- corpus manifest verification;
- deterministic regeneration;
- secondary solver replay;
- benchmark release gates.

Record exact results. Do not round or embellish them.

### 6. Package evidence

A checkpoint package should normally contain:

```text
source archive
README
extended specification
checkpoint report
architecture note
implementation status
review remediation matrix, when applicable
benchmark or certification reports
SHA-256 checksum file
```

The final response should distinguish:

- what was implemented;
- what was validated;
- what was not validated;
- what remains deferred.

### 7. Continue only after a checkpoint boundary

Do not silently blend multiple milestones together.

Use a progression such as:

```text
kernel
-> document binding
-> build orchestration
-> independent assurance
-> authoring workflow
-> multi-tenant operations
-> benchmark governance
-> human evaluation
-> enterprise controls
-> documentation hardening
```

---

## Specification workflow

### Start with architecture, not endpoints

Define:

1. product purpose;
2. trust boundary;
3. offline and runtime pipelines;
4. canonical data model;
5. DSL or typed schema;
6. verdict taxonomy;
7. solver semantics;
8. human-review points;
9. evidence model;
10. release metrics.

Only then define APIs, storage, and UI.

### Prefer a canonical typed AST

Use a typed JSON AST as the canonical representation.

Generate from it:

- human-readable structured English;
- textual DSL;
- SMT-LIB or solver expressions;
- UI forms;
- hashes;
- semantic diffs.

Do not let an LLM emit unrestricted solver code into the trust boundary.

### Bind all generated artifacts

Bind LLM outputs and evidence to:

- schema version;
- prompt version;
- model or snapshot;
- policy semantic hash;
- source document hash;
- entity-catalog fingerprint;
- application version.

Reject stale artifacts instead of attempting implicit migration.

### Use conservative findings

A useful taxonomy is:

```text
VALID
INVALID
SATISFIABLE_BUT_NOT_ENTAILED
IMPOSSIBLE_PREMISES
TRANSLATION_AMBIGUOUS
NO_TRANSLATION
TOO_COMPLEX
SOLVER_UNKNOWN
INTERNAL_VALIDATION_ERROR
```

The exact names may vary, but ambiguous, unsupported, unknown, and internal-error states must not collapse into a valid verdict.

---

## Review-remediation workflow

Read the complete review before editing.

Build a table:

| ID | Priority | Area | Root cause | Fix | Regression test | Status |
|---|---|---|---|---|---|---|

### Fix order

1. P0 security or soundness defects.
2. P1 correctness and concurrency defects.
3. P1 performance defects affecting normal operation.
4. P2 correctness and maintainability.
5. Smells that directly affect the trust boundary.
6. Roadmap gaps, separately documented.

### Rules

- Add a regression test for every concrete bug.
- Preserve the review as a visible engineering event.
- Do not rewrite the earlier checkpoint to appear flawless.
- Separate fixed defects from deferred capabilities.
- Verify previously fixed findings did not regress.
- State environmental limits honestly.

### Common bug classes from successful iterations

Repeated high-value review areas include:

- integer versus real arithmetic mismatches;
- order-sensitive semantic hashes;
- solver `unknown` treated as disagreement;
- unsafe filesystem paths;
- mutable fields inside frozen models;
- missing independent-validation error paths;
- uncaught uniqueness violations;
- unchecked update row counts;
- time-of-check/time-of-use races;
- N+1 database queries;
- repeated solver compilation;
- path-string authorization routing;
- unprotected metrics;
- leaked subprocess resources;
- pre-normalization source offsets;
- unbounded in-memory export construction;
- stale version constants;
- necessity asserted as if it were sufficiency (or vice versa) when translating a natural-language connective to an implication;
- a composed rule silently dropped because a compound tree node type fell through a dispatch that only handled two of many possible node types;
- a group/attribute-shaped label referenced as if it were an independently declared identifier, in a different namespace;
- a discourse role or node type produced by a preprocessing stage but never documented or dispatched on in the consuming stage;
- a self-contained relation clause nested one level under a wrapper node, invisible to a dispatch loop that only inspects top-level nodes;
- symbol/label deduplication keyed on a field a newer declaration kind does not have, so it silently falls through to a per-object fallback key that never matches across occurrences.

---

## Corpus and mock workflow

Use generated corpora to exercise language variation and failure modes before live certification.

### Store locally

A useful corpus contains:

```text
user query
candidate entities
policy hash
expected normalized semantics
allowed alternatives
expected intake outcome
translator outputs
expected verdict
scenario category
seed and generator version
```

Include:

- clean single claims;
- multi-claim requests;
- equivalent AST reorderings;
- negation;
- disagreement;
- ambiguity;
- unsupported text;
- stale hashes;
- unknown symbols;
- malformed JSON;
- extra fields;
- duplicate IDs;
- prompt-injection attempts;
- partial provider failures.

### Reproducibility requirements

Every corpus release should include:

- deterministic generator;
- fixed seed;
- JSON Schemas;
- shard manifests;
- per-file SHA-256;
- top-level content hash;
- integrity verifier;
- replay provider;
- stratified regression runner.

### Evidence language

Always label results accurately:

```text
synthetic regression evidence
fixture replay evidence
live-provider evidence
human-adjudicated evidence
real-domain pilot evidence
```

Synthetic success is not a claim of live model accuracy.

### Large-file policy

Commit normally:

```text
generators
schemas
manifests
small fixtures
README and version files
```

Store large shards through:

- Git LFS;
- release assets;
- immutable object storage;
- a separate data repository.

Keep enough metadata in Git to regenerate and verify external data.

---

## Independent assurance workflow

For accepted high-assurance verdicts:

```text
PolicyDSL
  -> primary solver
  -> SMT-LIB export
  -> independent solver replay
  -> independent model or witness evaluator
```

Handle explicitly:

- primary solver timeout;
- secondary solver unavailable;
- solver disagreement;
- malformed replay;
- witness validation failure.

Any discrepancy must become an internal error or unknown result, never a logical approval.

---

## Answer-refinement workflow

A safe revision loop is:

1. verify the answer;
2. produce structured solver-grounded feedback;
3. ask the model to revise only unsupported claims;
4. translate again through the full ensemble;
5. reverify;
6. stop on valid, repeated answer, repeated logic, unsupported addition, or iteration limit.

Track both:

- answer-text hash;
- normalized translation fingerprint.

Do not accept a revision that introduces unsupported factual claims merely to satisfy the solver.

---

## Human-review and publication workflow

A policy model should progress through:

```text
document ingestion
-> span formalization
-> symbol composition
-> conflict resolution
-> rule review
-> policy tests
-> publication readiness
-> immutable publication
```

Publication gates should require configurable combinations of:

- all mandatory rules reviewed;
- reviewer attribution present;
- blocking lint findings resolved;
- provenance coverage threshold met;
- mandatory tests passing;
- no extraction gaps;
- no unresolved symbol merge;
- semantic hash finalized.

Record reviewer identity, decision, rationale, timestamp, and policy version.

---

## Operational-hardening workflow

Add operational features only after the kernel is stable.

Recommended order:

1. SQLite reference repository.
2. PostgreSQL adapter.
3. migrations.
4. worker leasing and retries.
5. authentication.
6. RBAC.
7. tenant scoping.
8. PostgreSQL row-level security.
9. process isolation.
10. request IDs and telemetry.
11. deployment configuration.
12. backup, restore, and migration drills.

### Local live-provider configuration

- When a repository ships a checked-in `.env.example`, keep the real `.env` local and untracked.
- Prefer startup code that loads the local `.env` before app state is constructed, while still letting explicit shell exports override file values.
- If one OpenAI-compatible gateway rejects a structured-output parameter set with a `gateway_request`-style failure, compare the exact request shape before changing credentials or model names.
- Preserve JSON validation and deterministic intake even when the provider falls back to a less opinionated chat-completions path.

Security-sensitive endpoints must declare permissions explicitly at the route level. Avoid path-string permission inference.

For server-side file operations, use a configured sandbox root and reject:

- absolute user paths;
- `..` traversal;
- symlink escapes;
- deletion of the root itself;
- output paths outside the root.

---

## Benchmark-governance workflow

Move through four evidence levels:

### Level 1: synthetic corpus

Tests implementation and boundary behavior.

### Level 2: governed fixture benchmark

Adds stable splits, content hashes, and leakage detection.

### Level 3: human annotation

Adds independent assignments, consensus, disagreement, and adjudication.

### Level 4: live certification

Adds repeated provider calls, per-call evidence, semantic stability, drift comparison, and signed release attestations.

Use held-out test data for release decisions.

Report:

- false-positive `VALID` count;
- soundness and confidence interval;
- exact finding accuracy;
- per-finding confusion matrix;
- translation parse rate;
- semantic agreement;
- stability across repeated runs;
- latency and usage;
- internal discrepancy count.

---

## Translation-pipeline audit workflow

For systems where an LLM emits short natural-language labels or fragments
that deterministic code then compiles into typed rules (Condition/Action/
Relation extraction, symbol canonicalization, discourse-to-connective
mapping), apply this workflow whenever a translation or composition
component changes.

### Trace claimed improvements to their exact mechanism

Never accept "the benchmark result got better" at face value. Diff the
changed files, find the single rule or step that is decisive for the
flipped item, and reproduce it with a minimal, hand-built example before
endorsing the change. A result that only improves through one of these is
not a translation-quality win:

- an item-specific keyword → symbol table checked into code and presented
  as general infrastructure (the giveaway: the table's keys are literally
  substrings of the one benchmark item under discussion);
- a prompt worked-example whose text is the target item's exact vocabulary,
  biasing the model toward reproducing it;
- a composed rule that is logically stronger than the source text supports
  (see necessity vs. sufficiency below) — the item passes via a tautology
  of the rules alone, independent of any scenario fact.

Confirm by re-running the previous, unmodified translation path (a legacy
compatibility bridge, or the prior prompt) side by side — if it still
produces the honest, more conservative verdict on unchanged input, the
newer path's stronger verdict is coming from the new logic, not from
better language understanding.

### Necessity vs. sufficiency in connective translation

When mapping a natural-language connective to a logical implication,
classify which single direction the text actually licenses — do not
default to asserting both directions (a biconditional) without a specific
justification for that connective:

```text
"X needed before Y" / "Y only if X"        -> X necessary for Y only:  ¬X -> ¬Y
"Y provided that X" / "Y as long as X"     -> X sufficient for Y only:  X -> Y
"if X then Y" / "Y because X"              -> X sufficient for Y only:  X -> Y
"Y unless X"                               -> ¬X -> Y
```

Asserting the unsupported direction is the single most likely way a
translation pipeline silently produces an unsound `VALID`/accept verdict
that a downstream solver will happily "prove" — the unsoundness is baked
into the rule, not the scenario. When several natural-language connectives
get routed through one shared code path, verify each one's direction
independently; do not assume a bucket that is correct for one connective is
correct for a sibling connective just because they feel similar.

### Stress-test generality with deliberately unrelated input

After fixing a translation gap discovered via one failing example, before
declaring the fix complete, re-run the same code path on a hand-built
example from a **different domain with unrelated vocabulary** (different
nouns, different relationships, same underlying grammatical pattern). This
is the single highest-yield way to catch:

- an undocumented or unhandled discourse role / node type that the first
  example never happened to exercise;
- a fix that only works when a sibling code path (a quantifier wrapper, a
  nested self-contained clause, an alternate phrasing of the same relation)
  is absent;
- prompt guidance that silently assumed the first example's shape.

Prefer this over expanding the original failing example further — new
vocabulary is what actually distinguishes "fixed the general case" from
"fixed this one input."

### Prefer the test suite as a design-intent oracle

When unsure whether an approach is architecturally correct — whether a
construct is legal in a given position, whether a boundary is deliberate —
search the existing test suite for a canonical example before inferring an
answer from validators, docstrings, or code shape alone. A test that
explicitly exercises "the correct pattern" (and a paired test that asserts
the wrong pattern is rejected) settles the question authoritatively and
usually documents the *reason* for the boundary, which a validator alone
will not.

### Record/replay for LLM-in-the-loop pipelines

Give every pipeline that calls an LLM a replay mode that:

- reads prerecorded responses keyed by a stable per-call label, not by
  call-order index, so a partial or reordered replay set still resolves
  correctly;
- accepts, with zero conversion, the exact format the pipeline already
  writes when tracing a live run — recording and replaying should be
  symmetric, not two different formats;
- also accepts a bare, hand-authored file containing just the response
  body, so a person (or another model) can manually author a hypothetical
  answer to test a prompt or composition change without any live model;
- hard-fails with a list of what labels *are* available when a needed one
  is missing — never silently falls back to a live call, which would mix
  recorded and live answers in one run without any visible signal.

This turns "does the composition/validation/solver code behave correctly
given a good translation" into a question answerable with zero LLM cost and
zero flakiness, fully separate from "does the model produce a good
translation."

### Use your own capability as a translation-quality ceiling probe

When a benchmark item stays at a conservative verdict (abstain) and it is
unclear whether that reflects a genuine limit of the evidence or a weak
model's translation quality, manually translate the same input yourself —
full effort, no shortcuts — through the identical real code path (not a
simulation of it) that a live model would go through. If your own best
translation still lands on the same conservative verdict, that is strong
evidence the ceiling is the evidence itself (or the task), not the
translator, and no amount of prompt tuning for that item should be expected
to change the outcome without inventing a fact the source text doesn't
state.

### Ontology growth over hardcoded vocabulary

For any component that maps free-text labels to stable identifiers, prefer:

```text
external, versioned lexicon file
  starts empty (no seeded domain knowledge)
  -> deterministic content-based fallback (slug/hash, no domain table)
  -> in-run clustering across labels seen in the same task only
  -> optional embedding link to *existing* entries only, never inventing new ones
  -> explicit, opt-in "learn" step that appends from a trusted run
```

over a hardcoded keyword → identifier table checked into "general" code.
The hardcoded version is nearly always item-specific leakage in disguise —
it demos well on the item that motivated it and silently miscategorizes
unrelated input that happens to share a keyword.

---

## Documentation workflow

Maintain two specifications.

### Internal specification

Detailed engineering source of truth:

- implementation details;
- schemas;
- migrations;
- API contracts;
- threat model;
- test traceability;
- operations.

### External compact specification

Keep below the requested line budget.

Include:

- purpose;
- scope;
- trust boundary;
- main workflows;
- DSL overview;
- verdict semantics;
- security model;
- external storage contract;
- deployment profiles;
- limitations;
- release evidence.

Exclude deep implementation listings that belong in internal docs.

Also maintain:

```text
documentation index
architecture decisions
security model
traceability matrix
test strategy
release checklist
completion assessment
roadmap
```

---

## Repository-history reconstruction

When checkpoints exist only as archives, reconstruct a concise history with one commit per checkpoint.

### Preferred history

```text
v0.1.0  kernel
v0.2.0  documents and persistence
v0.2.1  review remediation
v0.3.0  builds and evidence
...
```

For each checkpoint:

1. verify archive SHA-256;
2. extract into a temporary directory;
3. synchronize exact files into the repository;
4. exclude only transient caches;
5. stage additions, modifications, and deletions;
6. commit with checkpoint metadata;
7. create an annotated tag;
8. run garbage collection after reconstruction;
9. do not push automatically.

Generate:

- exact file-change CSV;
- full source manifest with SHA-256;
- reconstruction shell script;
- human-readable commit plan.

Do not fabricate historical timestamps. State that the history is reconstructed.

---

## Artifact handoff checklist

Before sending files:

- confirm each path exists;
- verify archive integrity;
- compute checksum;
- test clean extraction;
- ensure README instructions match the archive;
- remove caches and temporary files;
- distinguish working-tree size from `.git` size;
- explain whether anything is pushed automatically;
- provide direct artifact links.

For repository-size questions, separate:

```text
working tree
Git object database
external LFS/object-store data
checkpoint ZIP archives
```

---

## Failure modes to avoid

Do not:

- claim implementation without producing the artifact;
- claim tests passed without running them;
- imply synthetic results are live results;
- let LLM confidence replace semantic agreement;
- hide solver unknown as ambiguity;
- swallow evaluator discrepancies;
- package secrets or live customer data;
- accept raw server paths from API callers;
- publish mutable policy versions;
- reconstruct history with caches and build products;
- automatically push reconstructed repositories;
- produce a giant feature-split commit plan when checkpoint commits are sufficient;
- accept a claimed benchmark or metric improvement without tracing it to the exact decisive mechanism;
- check in item-specific keyword-to-identifier tables inside code presented as general-purpose infrastructure.

---

## Definition of done for a checkpoint

A checkpoint is complete when:

- scoped behavior is implemented end to end;
- trust-boundary tests pass;
- regression tests cover review findings;
- lint, formatting, and type checks pass;
- artifacts are reproducible;
- documentation describes actual behavior;
- limitations are explicit;
- archive checksum is supplied;
- clean extraction passes;
- the next checkpoint is clearly defined.

---

## Task index

- `tasks/checkpoint-delivery.md` - execute one complete checkpoint
- `tasks/review-remediation.md` - convert a code review into fixes and evidence
- `tasks/history-reconstruction.md` - reconstruct a tagged repository from archives
- `tasks/translation-pipeline-audit.md` - audit a claimed translation/benchmark improvement before endorsing it

## Templates

- `templates/checkpoint-report.md`
- `templates/review-remediation-matrix.md`
- `templates/release-checklist.md`
- `templates/translation-audit-report.md`
