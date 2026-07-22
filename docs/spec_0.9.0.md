# PolicyProof human evaluation and release-governance specification 0.9.0

This document extends the 0.8 benchmark-governance specification. It defines the operational controls required to turn a sealed benchmark package into a blind, independently annotated evaluation and to compare and attest model-certification runs.

## 1. Annotation projects

An annotation project MUST bind immutably to:

- one benchmark manifest SHA-256;
- one source-corpus manifest SHA-256;
- the imported benchmark case records;
- a required number of distinct annotators per case;
- the tenant and operator that created the project.

Project lifecycle states are `DRAFT`, `ACTIVE`, `FROZEN`, and `SEALED`.

- Only `ACTIVE` projects accept assignments and annotations.
- `FROZEN` projects accept adjudication but no new ordinary annotations.
- A project MUST NOT become `SEALED` while any case is unresolved.
- A sealed project is immutable.

## 2. Blind assignment

Assignment selection MUST:

- never assign the same case twice to one annotator;
- cap open and completed assignments at the project annotation requirement;
- distribute first-pass work across under-annotated cases before assigning second reviews;
- return an existing open assignment before allocating additional work;
- support split-restricted assignment without revealing test labels.

The annotator case view MUST contain the query, policy model, source metadata, and case tags. It MUST NOT contain fixture labels, prior annotations, adjudication outcomes, expected findings, or expected alignment status.

## 3. Annotation intake

Every submitted annotation MUST be bound to an open assignment and the authenticated annotator. The server rejects:

- mismatched annotator IDs;
- mismatched case IDs;
- repeated submissions;
- fixture annotations submitted through the human workflow;
- annotations against inactive projects.

Accepted labels use the existing `CaseAnnotation` contract. Non-accepted dispositions cannot carry logical findings.

## 4. Consensus and adjudication

A case reaches consensus only when the configured number of distinct annotators agree on disposition and, for accepted cases, on alignment and solver findings.

Disagreement enters an adjudication queue. An adjudication MUST:

- be made by a separate accountable adjudicator;
- reference at least two known annotation IDs;
- reference only annotations from the same project and case;
- record a rationale and final disposition.

## 5. Exported benchmark package

A frozen or sealed project can be exported as a content-addressed benchmark package containing:

- immutable case references;
- all project annotations;
- all adjudications;
- record counts, byte counts, and SHA-256 values;
- source-corpus binding;
- resolution and fixture provenance.

`independently_human_adjudicated` is true only when every case resolves, at least one annotation exists, and no included annotation is marked as a fixture.

## 6. Certification drift

A candidate certification run MUST be compared against a named baseline by case ID. The drift report records:

- aggregate parse, semantic, alignment, finding, and stability deltas;
- cases missing from or added to the candidate;
- case-level regressions;
- new false-positive `VALID` results;
- candidate gate status.

The default drift gate fails if the candidate omits a baseline case, introduces a false-positive `VALID`, regresses any comparable case, or fails its own certification thresholds.

## 7. Release attestation

A release attestation binds:

- annotation project ID;
- exported benchmark content SHA-256;
- certification run ID and content SHA-256;
- provider, requested model, and prompt version;
- operator identity and explicit claims.

Self-hosted checkpoint deployments sign the canonical payload with HMAC-SHA256 using `POLICYPROOF_ATTESTATION_SECRET`. The secret MUST contain at least 32 bytes and MUST NOT be sent in an API request. Production deployments SHOULD replace the HMAC adapter with a managed asymmetric signing service.

## 8. Tenant and audit requirements

Annotation projects and assignments are tenant resources. Creation, assignment, submission, adjudication, state transitions, and export-related decisions MUST remain attributable through the existing append-only audit chain.

Route authorization is:

- project administration: `MANAGE_TENANT`;
- annotation: `REVIEW_POLICY`;
- adjudication and export: `PUBLISH_POLICY`;
- certification comparison and signature verification: `VERIFY`;
- release attestation issuance: `PUBLISH_POLICY`.

## 9. User interfaces

`/annotate` provides a blind annotation workspace. It MAY display project-level completion counts, but it MUST NOT expose label distributions or prior case labels to ordinary annotators.

CLI operations support project creation, lifecycle transitions, export, certification comparison, and attestation signing and verification.

## 10. Acceptance criteria

Checkpoint 0.9 is complete when:

- two distinct annotators can independently label one case without seeing each other's output;
- agreement resolves automatically;
- disagreement enters adjudication and can be resolved;
- unresolved projects cannot be sealed;
- exported packages pass integrity validation;
- candidate certification regressions and new false positives are detected;
- release attestations fail verification after any bound field is changed;
- SQLite and PostgreSQL schemas include annotation workflow tables;
- API, UI, CLI, tests, lint, formatting, and static typing pass.

## 11. Non-claims

The included repository still contains fixture benchmark labels and replay-provider responses. The annotation tooling enables real human work but does not itself constitute independent human annotation. No checkpoint artifact establishes live-model accuracy, real-domain soundness, or external validity.
