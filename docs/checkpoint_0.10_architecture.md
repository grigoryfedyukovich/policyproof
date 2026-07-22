# Checkpoint 0.10 architecture

```text
Bearer token
   |
   +-- self-hosted HMAC verifier
   |
   +-- OIDC verifier -> HTTPS/static JWKS -> issuer/audience/claims
   |
   v
Principal -> transaction-local tenant scope -> active membership/RBAC
   |
   +-- TenantScopedRepository (application boundary)
   |
   +-- PostgreSQL FORCE RLS (database boundary)

PDF bytes
   |
   +-- text extraction + page ranges + visual fragments
   |
   +-- empty page -> injected OCR provider
                       |
                       +-- text + confidence + bounding boxes
   |
   v
Normalized source spans -> existing policy-build/review pipeline

Policy symbols
   |
   +-- deterministic hash fallback (explicit warning)
   |
   +-- learned HTTPS embedding adapter
   |
   v
strict vector validation/normalization -> hybrid retrieval
   |
   v
content-addressed recall@k / MRR certification report
```

## Trust boundaries

- OIDC tokens do not create authorization; persisted tenant membership remains authoritative.
- OIDC accepts only configured asymmetric algorithms and exact issuer/audience bindings.
- PostgreSQL RLS is additive to application-level not-found semantics and route RBAC.
- OCR text is excluded when confidence is below policy.
- OCR and embedding providers are injected adapters; their output is validated before persistence or retrieval.
- The deterministic embedder remains available when network providers are absent and is clearly labeled as a fallback.

## PostgreSQL request model

The current PostgreSQL compatibility adapter owns one connection and serializes a request inside one transaction. It sets:

```text
policyproof.tenant_id = <authenticated tenant>
policyproof.bypass_rls = off
```

Nested repository transactions become savepoints and inherit those settings. Direct maintenance operations retain a privileged session default. A future connection-pool adapter can preserve this request-scope contract while assigning one connection per request.
