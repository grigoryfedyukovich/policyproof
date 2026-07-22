# Checkpoint 0.10.1 report — documentation and test hardening

## Purpose

This checkpoint does not broaden the product’s claims. It consolidates the accumulated architecture into a navigable documentation set, makes the remaining path to 1.0 explicit, and expands boundary and metamorphic testing before live-service integration work begins.

## Documentation added

- documentation index and system reference;
- completion assessment with separate feature and evidence maturity;
- roadmap to a bounded, evidence-backed 1.0 release;
- security and trust model;
- test strategy and release checklist;
- requirement traceability matrix;
- generated API inventory with declared permissions;
- five architecture decision records;
- contributor and CI guidance.

## Test expansion

The automated suite increased from 107 to 180 tests. New coverage includes:

- version and documentation consistency;
- broken internal-link detection;
- explicit authorization on every API route;
- sensitive-route permission contracts;
- OIDC claim, key, role, time, and configuration boundaries;
- HMAC secret, TTL, canonical encoding, tampering, and role behavior;
- embedding endpoint configuration and malformed response matrices;
- OCR/PDF confidence, provider, page, size, and provenance boundaries;
- source payload validation;
- semantic-hash invariants;
- commutative and directional canonicalization;
- exact integer division agreement between Z3 and the independent evaluator;
- conservative verdict precedence and compiled-policy hash guards.

## Validation

- 180 tests pass.
- Ruff lint passes.
- Ruff formatting passes.
- mypy passes across 75 source files.
- The existing 6,000-query / 18,000-output corpus remains unchanged and content-addressed.

## Completion conclusion

PolicyProof is near feature-complete for a controlled internal pilot. The critical path is now integration and empirical evidence: real PostgreSQL/OIDC/provider testing, independent human policy and benchmark work, operational hardening, and external security assurance.

## Regression evidence

- Full corpus integrity: 6,000 queries and 18,000 outputs validated.
- Stratified regression: 600 cases, 1,800 outputs, and 300 gold claims passed.
- The corpus remains synthetic engineering evidence and does not change the empirical non-claims in the completion assessment.
