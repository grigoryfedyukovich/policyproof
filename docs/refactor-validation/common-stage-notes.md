# Shared benchmark primitives: staged refactor

Files ready to integrate from `common_stage/`:

- `bench/_common.py` (new)
- `bench/b0plus_step3g_core_review.py` (legacy wrappers)
- `bench/b0plus_step3j_scope_obligations.py` (legacy wrapper)
- `tests/test_bench_common_compat.py` (13 compatibility cases)

`canonical_sha`, `_safe_dest` and the `require_hash` implementation are factored into a small standard-library-only module. Existing Step 3G/3J functions retain their signatures, module ownership and downstream imported aliases. The hash wrapper passes its current `json` and `hashlib` module bindings; the requirement wrapper passes its current `canonical_sha` and `EvidenceError` bindings. Existing consumers are unchanged. New utilities can reuse the independent implementation without importing the numbered experiment chain or CAR/SMT runner.

The two-line `EvidenceError` class remains in Step 3J, preserving exception identity, pickle ownership and per-module-load class construction. `run` remains in Step 3G because it orchestrates Step 3G dossiers and reports using that module's mutable function bindings; it is not a general shared helper.

## Fresh validation

Using Python 3.12.14 and pytest 9.2.0 from the root agent's `.venv`:

- New compatibility cases plus existing Step 3G–3Q tests: **125 passed, 1 skipped**, 2.46 seconds.
- Ruff on the two new files: **all checks passed**.
- AST check of modified legacy modules: definition names identical. Only `canonical_sha`, `_safe_dest` and `require_hash` change. Every other original function and the `EvidenceError` class remain AST-identical, including `run` and both `main` functions.
- Pickle identity, imported aliases, replacement of legacy dependency bindings, canonical digest vectors from the original source, destination protection and dependency-free import are exercised.

Machine evidence: `common-stage-tests.xml`, `common-stage-ast.json`. No version, baseline, history or primary work tree file was changed by this stage. No user-facing removals or renames occur.
