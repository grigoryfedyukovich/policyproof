# PolicyProof checkpoint 0.6 operations

## Local development

Authentication is disabled unless `POLICYPROOF_AUTH_REQUIRED=true`. Disabled mode creates a `default` tenant and a development admin principal automatically.

```bash
python -m pip install -e '.[dev,operations]'
uvicorn app.main:app --app-dir backend --reload
```

## PostgreSQL

```bash
export POLICYPROOF_DATABASE_URL='postgresql://policyproof:password@localhost/policyproof'
policyproof init-db "$POLICYPROOF_DATABASE_URL"
```

The packaged migration is idempotent. Build-job leasing uses PostgreSQL row locks with `SKIP LOCKED`.

## Bootstrap authentication

```bash
policyproof bootstrap-tenant "$POLICYPROOF_DATABASE_URL" \
  --tenant-id acme \
  --tenant-name 'Acme Compliance' \
  --user-id admin@acme.example \
  --email admin@acme.example \
  --roles ADMIN

policyproof issue-token "$POLICYPROOF_DATABASE_URL" \
  --tenant-id acme \
  --user-id admin@acme.example \
  --secret "$POLICYPROOF_AUTH_SECRET"
```

Use the returned token as `Authorization: Bearer <token>`. Rotate the HMAC secret through the deployment secret manager. For larger deployments, terminate OIDC at a trusted gateway and mint claims with the same `sub`, `tenant_id`, `roles`, `iat`, `exp`, and issuer contract.

## Containers

```bash
cp deploy/.env.example deploy/.env
# edit both secrets
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build
```

The application container runs as a non-root user, drops Linux capabilities, enables `no-new-privileges`, and uses a read-only root filesystem.

## Metrics

`GET /metrics` exposes Prometheus text. Recommended alerts:

- isolated task timeout or crash rate above zero;
- HTTP 5xx rate;
- build dead-letter count;
- provider error rate;
- p95 verification and translation latency;
- audit-chain verification failure.

## Operational limitations

- Tenant enforcement is implemented in the application repository boundary. Database administrators can access all tenant rows; database-level PostgreSQL RLS is not yet enabled.
- The built-in HMAC service is intended for self-hosted deployments and controlled environments. External identity lifecycle, MFA, and revocation should be supplied by an OIDC provider or gateway.
- The deterministic hash embedder is a reliable offline fallback, not a claim of state-of-the-art semantic retrieval quality.
