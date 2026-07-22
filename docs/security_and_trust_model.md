# Security and trust model

## Protected assets

- source policy documents and extracted text;
- policy models, review decisions, and publication status;
- natural-language queries and generated answers;
- benchmark annotations and hidden test labels;
- provider prompts, raw outputs, usage, and model metadata;
- tenant membership, audit events, release keys, and attestations.

## Principal threats

| Threat | Primary controls | Residual obligation |
|---|---|---|
| Prompt injection or invented identifiers | closed schemas, candidate whitelists, typechecking, hash binding | adversarial live-provider testing |
| Incorrect formalization | redundant translation, semantic alignment, human policy review, tests | independent benchmark and SME review |
| Solver/compiler defect | independent evaluator, cvc5 replay, SMT export | broader differential testing and solver upgrades |
| Cross-tenant data access | tenant repository, OIDC membership, RBAC, forced PostgreSQL RLS | live RLS integration and penetration tests |
| Stolen/replayed bearer token | expiry, JTI, persisted revocation, membership check | IdP revocation integration and key rotation |
| Audit tampering | append-only hash chain, tenant binding, signed release artifacts | external immutable log or WORM retention where required |
| Malicious document/OCR payload | size/page limits, confidence gates, process isolation | parser fuzzing, malware scanning, sandboxing |
| Resource exhaustion | AST complexity bounds, solver/provider process limits, timeouts | rate limiting, quotas, load and abuse tests |
| Benchmark leakage | sealed splits, content hashes, duplicate diagnostics, blind annotation | operational access controls and reviewer training |
| Supply-chain compromise | pinned ranges, containers, CI checks | lockfiles, SBOM, signed images, vulnerability response |

## Trust decisions

- Human review is mandatory for policy publication.
- LLMs and OCR systems are probabilistic input adapters, not authorities.
- A solver verdict is insufficient when independently checked evidence disagrees.
- Synthetic fixtures are engineering evidence only.
- Authorization is explicit at every route; middleware authenticates but does not infer permissions from path strings.
- Tenant isolation must be enforced both in application code and PostgreSQL RLS.

## Data handling requirements for production

- classify and minimize submitted documents and conversations;
- configure retention per tenant and support verified deletion;
- encrypt data in transit and at rest;
- keep provider credentials and attestation keys outside the database and repository;
- redact secrets and unnecessary source text from telemetry;
- restrict benchmark labels and raw live-certification outputs;
- define provider data-use and residency contracts before enabling live calls.
