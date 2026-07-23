# Checkpoint 0.11.5 report — Phase-4 evaluation and Skill Verification hardening

## Scope

Checkpoint 0.11.5 implements the fourth unit-test coverage tranche. It focuses on deterministic policy-corpus integrity, benchmark governance, annotation and certification evidence, and the pre-empirical Skill Verification rule and trace kernel.

## Test expansion

The checkpoint adds **220 deterministic tests**:

- 140 Skill Verification semantics, model, translator, and trace-integrity cases;
- 50 policy-corpus, benchmark-governance, leakage, path-sandbox, and cross-record integrity cases;
- 30 annotation, adjudication, live-certification drift, release-attestation, latency, usage, and finding-cardinality cases.

The full repository collection increases from **689 to 909 tests**.

## Skill Verification semantic matrix

Every one of the 20 initial rule kinds has direct tests for:

1. compliant execution;
2. direct violation;
3. missing evidence;
4. ambiguous capture;
5. a rule-specific boundary condition.

Additional tests cover package and trace model invariants, source references, event sequencing, duplicate identifiers, timestamps, canonical payloads, previous-event hashes, event hashes, trace hashes, semantic translation fingerprints, and strict translator bindings.

The tests preserve the conservative distinction between a proven violation and insufficient evidence. They exercise deterministic synthetic traces only and make no empirical claim about real agent behavior.

## Corpus and benchmark hardening

Manifest-backed stores now resolve their configured roots and reject:

- absolute paths declared by manifests;
- `..` traversal outside the root;
- symlink-based escapes outside the root.

Benchmark and Skill Verification integrity checks also compare the number of non-empty JSONL records with each file descriptor's declared `record_count`.

Skill Verification corpus verification now enforces referential integrity across:

- package IDs;
- trace IDs;
- the package bound to each trace;
- translator IDs inside accepted structured output;
- deterministic test package/trace/target-rule bindings;
- target-rule existence in the referenced package.

## Evaluation and release-governance matrices

The new tests cover:

- deterministic corpus generation and manifest verification;
- missing, modified, miscounted, and escaping corpus files;
- exact and near-duplicate leakage diagnostics;
- stable benchmark splits and source-manifest binding;
- annotation consensus, adjudication, blind case views, progress, queues, and export preconditions;
- baseline/candidate certification drift for added, missing, improved, and regressed cases;
- canonical release attestations, required secrets, duplicate claims, signature verification, and tamper detection;
- provider usage aggregation, latency percentiles, attempt ordering, and one-finding-per-claim validation.

## Local validation

In the constrained workspace:

```text
220 new Phase-4 tests passed
909 tests collected
Python bytecode compilation passed
```

A temporary, non-packaged import-only Z3 shim was used because the Python `z3-solver` bindings are unavailable in this workspace. The new Phase-4 tests do not execute native solver semantics. No full solver-backed suite, native cvc5, live PostgreSQL, live LLM, Ruff, or mypy pass claim is made from this local run.

## Evidence boundary

All new corpus, annotation, translator, and execution-trace inputs are deterministic fixtures. They validate software contracts and integrity behavior only. They are not independent human annotations, live-provider measurements, or empirical evidence of policy or skill-verification accuracy.
