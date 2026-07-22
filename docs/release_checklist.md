# Release checklist

## Source and build

- [ ] Version is identical in `pyproject.toml`, `app.__version__`, health output, changelog, and release tag.
- [ ] Working tree is clean and the release archive is built from the tagged commit.
- [ ] Dependency lock or resolved environment is recorded.
- [ ] SBOM and container provenance are generated.

## Static and automated quality

- [ ] `ruff check .` passes.
- [ ] `ruff format --check .` passes.
- [ ] `mypy backend` passes.
- [ ] All unit, component, API, security, and metamorphic tests pass.
- [ ] Synthetic corpus integrity and regression pass.
- [ ] Documentation-link and endpoint-authorization contract tests pass.

## Policy and verification evidence

- [ ] Published policy version has complete source coverage or approved exceptions.
- [ ] All declarations and rules have accountable review decisions.
- [ ] Mandatory policy tests pass against the exact semantic hash.
- [ ] Verification bundles replay successfully.
- [ ] High-assurance `VALID` samples are confirmed by the secondary solver.

## Empirical certification

- [ ] Benchmark package is sealed, hidden, independently annotated, and adjudicated.
- [ ] Leakage report is reviewed.
- [ ] Live certification was repeated at the required cadence.
- [ ] No new false-positive `VALID` regressions exist.
- [ ] Soundness confidence bound, recall, abstention, latency, and cost gates pass.
- [ ] Certification artifact and release attestation hashes verify.

## Security and tenancy

- [ ] OIDC issuer, audience, algorithms, claim paths, and JWKS rotation are tested.
- [ ] Membership disable and token revocation are tested.
- [ ] PostgreSQL application role has `NOBYPASSRLS` and no owner privileges.
- [ ] Cross-tenant RLS matrix passes for every table.
- [ ] Secrets are external, rotated, and absent from logs/artifacts.
- [ ] Metrics and audit endpoints require the intended permissions.
- [ ] External security review findings are closed or formally accepted.

## Operations

- [ ] Load, soak, cancellation, timeout, and resource-limit tests pass.
- [ ] Backup and restore have been rehearsed.
- [ ] Migration forward and rollback procedures are tested.
- [ ] SLOs, alerts, dashboards, and on-call ownership are active.
- [ ] Incident, data-retention, and deletion runbooks are approved.

## Release decision

- [ ] Product owner approves scope and non-claims.
- [ ] Domain owner approves the policy model and benchmark.
- [ ] Security owner approves deployment.
- [ ] Operations owner approves production readiness.
- [ ] Release manager signs the content-addressed attestation.
