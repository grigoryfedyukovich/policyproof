# PolicyProof enterprise boundary and extraction specification 0.10.0

This document extends the 0.9 human-evaluation and release-governance specification. It defines federated identity, PostgreSQL row-level security, hybrid PDF/OCR provenance, and learned-embedding certification requirements.

## 1. Federated identity

PolicyProof MUST support two bearer-token validation modes:

- self-hosted HMAC tokens for controlled deployments;
- asymmetric OIDC JWTs issued by an external identity provider.

OIDC validation MUST check signature, key ID, algorithm allow-list, issuer, audience, expiration, issued-at time, tenant claim, subject claim, and role claim. Symmetric algorithms and `alg=none` MUST be rejected in OIDC mode. JWKS retrieval MUST use HTTPS, bounded timeouts, and a bounded cache. A static JWKS provider MUST exist for tests and air-gapped installations.

Role claims MAY be nested and MAY use a configured prefix. Unknown external roles are ignored; a token with no recognized PolicyProof role is rejected. Token roles remain a subset of the active persisted tenant membership.

## 2. Database tenant context

Each authenticated request MUST establish one transaction-local PostgreSQL tenant context before membership lookup and keep it active for the full request. Direct maintenance operations MAY use an explicit privileged bypass context.

The repository request-scope contract MUST be available on every backend:

```text
request_scope(tenant_id, bypass_rls=False)
```

SQLite continues to enforce tenancy through `TenantScopedRepository`. PostgreSQL additionally enforces defense-in-depth row-level security.

## 3. PostgreSQL row-level security

PostgreSQL migrations MUST:

- define stable current-tenant and bypass helper functions;
- enable and force RLS on tenant-owned tables;
- bind first-class resources through `resource_tenants`;
- bind child records through their owning document, build, policy version, verification, test suite, or annotation project;
- filter audit events by tenant ownership;
- preserve an explicit privileged maintenance path.

RLS is defense in depth and does not replace application authorization or tenant-resource binding.

## 4. Hybrid PDF and OCR ingestion

Text-native PDF extraction MUST retain page ranges and SHOULD retain visual text fragments with page number and bounding box. Empty or unextractable pages MAY be sent to an injected OCR provider.

OCR output MUST contain:

- page number;
- recognized text;
- aggregate confidence;
- provider and model identity;
- optional visual fragments with bounding boxes and fragment confidence.

OCR below the configured confidence threshold MUST remain blocking and MUST NOT enter the normalized document. OCR provider failures and empty pages MUST be explicit extraction gaps. Successful mixed extraction is labeled `PDF_HYBRID`.

The core repository ships only an OCR provider protocol and deterministic fixture provider. A deployment-specific renderer/OCR implementation remains outside the trust kernel.

## 5. Learned embedding provider

A production embedding adapter MUST:

- use HTTPS;
- keep API credentials server-side;
- apply bounded request timeout and batch size;
- validate response count, ordering, dimensions, numeric values, finiteness, and non-zero norm;
- normalize vectors before cosine scoring;
- expose a stable provider/model/dimension identifier.

When no learned provider is configured, PolicyProof uses the deterministic hash embedder and MUST label it as an offline fallback rather than a semantic model.

## 6. Retrieval certification

Embedding changes MUST be evaluated on source-bound retrieval cases. Each case contains a query and one or more relevant symbol IDs. The report MUST include:

- top-1 accuracy;
- recall at configurable `k`;
- mean reciprocal rank;
- provider model and dimensions;
- case-level rankings;
- configured release thresholds;
- a content SHA-256 covering the complete report.

A learned embedding model MUST NOT be enabled as a release dependency without a passing, independently reviewed retrieval report for the target domain.

## 7. Configuration

OIDC mode uses:

```text
POLICYPROOF_AUTH_REQUIRED=true
POLICYPROOF_AUTH_MODE=oidc
POLICYPROOF_OIDC_ISSUER=...
POLICYPROOF_OIDC_AUDIENCE=...
POLICYPROOF_OIDC_JWKS_URL=https://...
POLICYPROOF_OIDC_TENANT_CLAIM=tenant_id
POLICYPROOF_OIDC_ROLES_CLAIM=roles
POLICYPROOF_OIDC_ROLE_PREFIX=
```

Learned embeddings use:

```text
POLICYPROOF_EMBEDDING_ENDPOINT=https://.../embeddings
POLICYPROOF_EMBEDDING_API_KEY=...
POLICYPROOF_EMBEDDING_MODEL=...
POLICYPROOF_EMBEDDING_DIMENSIONS=...
```

Secrets MUST come from the deployment secret manager and MUST NOT be logged, persisted in audit payloads, or returned to the browser.

## 8. Acceptance criteria

Checkpoint 0.10 is complete when:

- an RS256 OIDC token is validated from a JWKS and mapped to a tenant principal;
- invalid audience, insecure JWKS configuration, and symmetric OIDC algorithms are rejected;
- request middleware enters the repository tenant scope before membership checks;
- PostgreSQL migrations force RLS across first-class and child resources;
- a blank PDF page can be recovered through an injected OCR fixture with page and box provenance;
- low-confidence OCR is blocking and excluded from normalized text;
- a learned embedding mock is batched, normalized, and strictly validated;
- retrieval certification is thresholded and content-addressed;
- existing verification, corpus, annotation, and release-governance tests continue to pass.

## 9. Non-claims

The bundled OIDC keys, OCR pages, and learned-embedding responses are test fixtures. No live identity provider, PostgreSQL server, OCR service, or embedding service was called for this checkpoint. The implementation does not establish OCR accuracy, semantic-retrieval quality, or production RLS behavior until those components are integration-tested in the deployment environment.
