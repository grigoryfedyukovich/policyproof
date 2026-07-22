# PolicyProof checkpoint 0.7 architecture

## Request boundary

```text
HTTP request
  -> observability middleware
       request ID, timing, bounded metrics
  -> authentication middleware
       token signature, JTI revocation, active membership, tenant binding
  -> route-level permission dependency
  -> TenantScopedRepository
  -> policy/verification service
```

Authorization is declared on the route. There is no method/path inference fallback.

## Verification and evaluation reuse

```text
PolicyModule
  -> compile once -> CompiledPolicy(policy semantic hash)
       |- claim verification
       |- redundant-translation alignment
       |- generated policy tests
       `- grouped evaluation cases
```

## Pilot release gate

```text
content-addressed pilot manifest
  -> corpus integrity and source-manifest binding
  -> structured-output intake contract checks
  -> redundant translation alignment checks
  -> exact four-way finding evaluation
  -> Wilson confidence intervals
  -> release decision + replayable report
```

The pilot manifest contains only stable case references and expected semantics. It is derived deterministically from the local corpus and binds to the corpus manifest SHA-256.

## Audit isolation

Audit retrieval now joins `audit_events` to `resource_tenants` using all bound aggregate IDs. This preserves complete history for a tenant without scanning and truncating another tenant's global event stream.
