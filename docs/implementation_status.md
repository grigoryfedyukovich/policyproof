# Implementation status — seed 0.1.0

## Complete in this checkpoint

- PolicyDSL AST for Bool, Int, Real, Enum, rules, exceptions, and claims.
- Exact rational normalization.
- Typechecker and closed-operation validation.
- Deterministic structured-English renderer.
- Canonicalization and semantic hashes.
- Z3 compilation, activation literals, bounds, enum domains, and model decoding.
- Independent AST evaluator for witness checking.
- Mandatory verdict precedence and four executable verdict classes.
- Unsat-core extraction with bounded deletion shrinking.
- Dual witnesses for underdetermined claims.
- Basic policy linter.
- Strict semantic claim clustering.
- Raw JSON LLM-output intake bound to a policy semantic hash.
- Conservative k-output ensemble gate; disagreement becomes `TRANSLATION_AMBIGUOUS`.
- FastAPI endpoints, CLI demo, examples, and tests.

## Next implementation checkpoint

1. Source-document normalization and stable span storage.
2. Policy-unit proposal intake and deterministic repair diagnostics.
3. Multi-claim alignment across three translator outputs.
4. Persistent model/version/audit records.
5. Provider adapter using structured outputs; no direct solver syntax.
6. Review UI for source-to-rule inspection and publication.
