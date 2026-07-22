# Changelog

## 0.2.1

- Fixed all seven correctness bugs identified in the checkpoint-1 review.
- Made module semantic hashes stable under declaration and rule reordering.
- Corrected Int/Int division, integer bounds, and mixed Real multiplication in Z3.
- Preserved implication associativity and rendered author-facing symbol names.
- Surfaced agreement solver timeouts as `SOLVER_UNKNOWN` instead of ambiguity.
- Compiled policies once per agreement run and reused validated type environments.
- Emitted `INTERNAL_VALIDATION_ERROR` when independent evidence checks fail.
- Added deep immutability, AST node-count and arithmetic-degree limits, enum usage linting, typed route responses, and a sanitised global exception handler.
- Added Ruff and mypy configuration plus regression tests for review findings.

## 0.2.0

- Added deterministic source-document normalization and stable source spans.
- Added source-bound policy-unit structured-output intake and repair diagnostics.
- Added multi-claim semantic alignment across redundant translators.
- Added SQLite document, policy-version, translation-run, and audit persistence.
- Added publication gates and one-active-published-version lifecycle.
- Added provider-neutral structured-output adapters and bounded translation services.
- Added the `/review` source-to-rule inspection workspace.
- Expanded the API, examples, CLI, and automated test suite.

## 0.1.0

- Initial typed PolicyDSL and solver-backed verification kernel.
