# PolicyProof checkpoint 0.10 operations

## Installation

```bash
python -m pip install -e '.[dev,enterprise]'
```

The `enterprise` extra installs PostgreSQL, cvc5, PyJWT, and asymmetric cryptography support.

## OIDC mode

```bash
export POLICYPROOF_AUTH_REQUIRED=true
export POLICYPROOF_AUTH_MODE=oidc
export POLICYPROOF_OIDC_ISSUER='https://identity.example.com/'
export POLICYPROOF_OIDC_AUDIENCE='policyproof-api'
export POLICYPROOF_OIDC_JWKS_URL='https://identity.example.com/.well-known/jwks.json'
export POLICYPROOF_OIDC_TENANT_CLAIM='tenant_id'
export POLICYPROOF_OIDC_ROLES_CLAIM='realm_access.roles'
export POLICYPROOF_OIDC_ROLE_PREFIX='policyproof-'
```

Provision the external subject as a PolicyProof user and tenant member before accepting traffic. Token roles cannot exceed the persisted membership roles.

JWKS endpoints must use HTTPS. Configure egress allow-lists so the application can contact only the expected identity endpoint. Rotate identity keys through the provider; the bounded JWKS cache refreshes after expiry.

## PostgreSQL RLS

`policyproof init-db` applies migrations in order, including `0003_tenant_rls.sql`. Validate RLS with two real database roles and two tenants before production rollout. The application role should not have `BYPASSRLS` or superuser privileges.

Maintenance scripts that use the raw repository run with the explicit repository bypass context. HTTP requests always set a transaction-local tenant and disable bypass.

## Learned embeddings

```bash
export POLICYPROOF_EMBEDDING_ENDPOINT='https://embedding.example.com/v1/embeddings'
export POLICYPROOF_EMBEDDING_API_KEY='secret-manager-reference'
export POLICYPROOF_EMBEDDING_MODEL='domain-embedding-v1'
export POLICYPROOF_EMBEDDING_DIMENSIONS='1024'
```

The endpoint must implement an OpenAI-compatible `data[].index` and `data[].embedding` response. Run domain retrieval certification before enabling the model in a release. Without these variables, the application uses deterministic hash embeddings and returns an explicit warning header.

## OCR integration

Supply an `OCRProvider` to `create_app(ocr_provider=...)`. The provider receives immutable PDF bytes plus a one-based page number and returns typed text, confidence, provider/model identity, and optional visual fragments.

The application does not rasterize PDFs. The adapter is responsible for rendering and OCR in an isolated worker or external service. Low-confidence output is never imported.

## Evaluation storage sandbox

```bash
export POLICYPROOF_EVAL_ROOT='/var/lib/policyproof/evals'
```

All filesystem-backed evaluation API paths are resolved below this root. Absolute paths are accepted only when they resolve inside the root. Traversal, symlink escape, and using the root itself as an overwrite target are rejected. Production deployments should mount this directory as a dedicated volume or replace the filesystem adapter with content-addressed object storage.

## Required integration tests

Before a production release:

1. verify issuer and audience rejection against the real identity provider;
2. rotate a JWKS key and confirm cache refresh;
3. execute cross-tenant read/write attempts against live PostgreSQL RLS;
4. run OCR accuracy and extraction-gap checks on representative scanned policies;
5. certify the learned embedding model on an independently reviewed domain set;
6. rerun the hidden logical-certification split and release-attestation workflow.

## Container database roles

The Compose deployment creates separate roles:

- `policyproof_admin`: initialization-only superuser owned by the PostgreSQL container;
- `policyproof_app`: non-superuser application role with `NOBYPASSRLS`.

Use different random passwords. Do not point the API at the admin role, because PostgreSQL superusers bypass row-level security.
