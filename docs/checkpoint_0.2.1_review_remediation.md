# Checkpoint 0.2.1 — checkpoint-1 review remediation

This checkpoint applies the actionable correctness, performance, and trust-boundary findings from the review of the 0.1 kernel to the current 0.2 codebase.

## Correctness fixes

| Review ID | Resolution |
|---|---|
| BUG-01 | Left-nested implications are parenthesised, preserving the exact parse tree. |
| BUG-02 | Module rendering resolves stable symbol IDs to author-facing names. |
| BUG-03 | Integer bounds compile to `IntVal`; Real bounds remain exact rationals. |
| BUG-04 | Multiplication uses a Real identity whenever any operand is Real. |
| BUG-05 | Division always uses exact Real semantics, including Int/Int operands. |
| BUG-06 | Module hashes sort declarations and canonicalised rules before hashing. |
| BUG-07 | Agreement solver `unknown` is surfaced explicitly and never treated as semantic disagreement. |

## Verification hardening

- Failed unsat-core rechecks or witness checks now return `INTERNAL_VALIDATION_ERROR`; they never retain a logical verdict with `independently_validated=false`.
- Witness validation distinguishes deterministic assignment failures, evaluator failures, and unexpected internal exceptions.
- Core shrinking uses a practical secondary timeout budget.
- Enum assignments are checked for membership, and numeric bounds are checked by the independent evaluator.

## Performance fixes

- Policy compilation is reused across pairwise claim comparisons.
- Claims are validated against an existing immutable type environment.
- `verify_claim` validates the module once and passes the environment into compilation.
- Decoding reuses the environment stored on `CompiledPolicy`.

## API and model hardening

- Route handlers have explicit return annotations and core endpoints declare response models.
- A global exception handler logs internal failures and returns a sanitised response.
- `TypeEnvironment` maps are read-only mapping proxies.
- `PolicyModule.build_metadata` is stored as a sorted immutable tuple while retaining an object-shaped JSON wire format.
- AST node count and conservative arithmetic degree are bounded.
- Enum declaration/member usage is included in lint results.
- A permissive k-of-n ensemble with an intake failure reports `PARTIAL` when the remaining quorum is valid, rather than silently forcing ambiguity.
- Ruff and mypy are configured in `pyproject.toml`.

## Validation performed

```text
pytest: 29 passed
Ruff lint: passed
Ruff format check: passed
mypy: passed on 37 source files
compileall: passed
editable package installation: passed
CLI demo: passed
```

The host Python environment has an unrelated Pillow/MoviePy dependency mismatch reported by `pip check`; PolicyProof itself installs and runs successfully.

## Deliberately deferred items

The review also listed larger roadmap features rather than checkpoint defects: a discriminated-union AST migration, cvc5 rechecking, a standalone SMT-LIB compiler, the full lint catalog, answer refinement, benchmark certification, and the remaining product APIs. These remain scheduled work because they change architecture or product scope and are not required to remediate the identified kernel correctness defects.
