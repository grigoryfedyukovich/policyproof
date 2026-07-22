# Roadmap to PolicyProof 1.0

## Checkpoint 0.11 — integration evidence

**Goal:** prove the enterprise adapters work against real services.

- PostgreSQL integration suite using a real server and non-superuser application role.
- RLS cross-tenant matrix for every tenant-owned table and child relationship.
- OIDC integration with a disposable identity provider, JWKS rotation, revoked membership, and clock skew.
- Live embedding and OCR contract tests using representative policy documents.
- Live three-translator certification runner with encrypted raw evidence storage.
- Provider rate-limit, retry, timeout, refusal, malformed output, and cost controls.
- CI service containers and reproducible integration-test profiles.

**Exit gate:** zero isolation failures, all integration contracts pass, and every production adapter has a recorded compatibility report.

## Checkpoint 0.12 — real-domain pilot

**Goal:** replace synthetic confidence with independently reviewed evidence.

- Select one bounded policy domain and publish its support statement.
- Ingest and vet complete real policy documents with domain experts.
- Collect naturally occurring questions and LLM answers rather than mechanical mutations only.
- Double-annotate and adjudicate a hidden benchmark.
- Run repeated live translation certification across model snapshots.
- Measure soundness, recall, abstention, latency, cost, and policy-model defects separately.
- Conduct reviewer usability and accessibility studies.

**Exit gate:** domain-specific release gate passes with no unresolved internal discrepancies and documented human approval.

## Checkpoint 0.13 — production hardening

**Goal:** operate safely under sustained and adverse conditions.

- Connection pooling, queue workers, horizontal scaling, backpressure, and rate limits.
- Load, soak, concurrency, cancellation, and solver-resource tests.
- Backup, point-in-time recovery, migration rollback, and disaster-recovery drills.
- Secret/key rotation, retention/deletion workflows, privacy review, and audit export controls.
- SBOM, dependency scanning, signed images, provenance, vulnerability response, and penetration test.
- SLOs, alerts, dashboards, incident runbooks, and support ownership.

**Exit gate:** operational readiness review and security sign-off.

## Version 1.0 release

Version 1.0 should be a **bounded, evidence-backed domain release**, not a claim of universal natural-language formalization. It should include:

- supported-policy-language statement;
- validated deployment profile;
- sealed hidden benchmark and signed certification report;
- independently vetted policy model;
- security and operations evidence;
- documented abstention and escalation behavior;
- upgrade, rollback, and model-change certification procedures.

## Post-1.0 research tracks

- Temporal and interval semantics.
- Defeasible rules and explicit exception priority.
- Quantifiers and collections with controlled decidability.
- Units, dates, currencies, and typed dimensional analysis.
- Better table and cross-reference formalization.
- Fine-tuned translators and confidence-aware focused vetting.
- Proof-producing or independently checked solver certificates where practical.
