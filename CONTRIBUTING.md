# Contributing to PolicyProof

PolicyProof contains a formal verification trust boundary. Changes to the DSL, typechecker, canonicalization, compiler, verifier, semantic hashing, publication gates, tenant isolation, or evidence formats require stronger review than ordinary application changes.

## Development setup

```bash
python -m pip install -e '.[dev,operations,enterprise]'
pytest
ruff check .
ruff format --check .
mypy backend
```

## Change requirements

- Add tests for every changed invariant and failure state.
- Prefer deterministic parameterized or metamorphic tests over large opaque snapshots.
- Do not weaken a conservative error, ambiguity, unknown, or abstention path to improve recall without a specification change.
- Preserve semantic-hash and wire-format compatibility, or document and version the migration.
- Keep fixture, human, and live-provider evidence explicitly separated.
- Add or update requirement traceability and release notes for trust-boundary changes.
- Never put credentials, real benchmark labels, or sensitive source documents in the repository.

## Pull-request evidence

A pull request should state:

1. the invariant or capability changed;
2. the relevant specification or ADR;
3. the new tests and negative cases;
4. compatibility and migration impact;
5. security, tenant-isolation, and empirical-claim impact;
6. commands used to validate the change.

## Review expectations

Changes to formal semantics require two reviewers, including one reviewer familiar with the solver kernel. Changes to authentication, RLS, release attestation, or hidden-benchmark handling require a security or evaluation-governance reviewer.
