# arcbench_split tooling

Reproduces and checks the split of `bench/arc_bench.py` into `bench/arcbench/`.
The default baseline is the exact compressed source recorded in
[ORIGINAL_SOURCE.md](ORIGINAL_SOURCE.md). Its SHA-256 is checked before parsing.
Paths default relative to these tools, so validation works from another current
working directory. The application does not load or execute the reference.

| Script | Purpose | Optional environment |
|---|---|---|
| `generate.py` | Regenerate the entry point and package from the recorded monolith | `ARCBENCH_ORIGINAL`, `ARCBENCH_BENCH_DIR` |
| `verify.py` | Compare moved definitions after reversing documented rewrites; require the structural contracts below | same |
| `verify_contract.py` | Static ownership, import, signature, bootstrap and entry-guard checks used by the verifier | called by `verify.py` |
| `cli_compare.py` | Compare original/refactored subprocess exit codes, stdout and stderr | `ARCBENCH_ORIG_REPO`, `ARCBENCH_NEW_REPO` |
| `collisions.py` | Check for module aliases colliding with local bindings | same as generate |
| `plan.py` | The module plan: source line ranges and pinned names | none |

Run `python tools/arcbench_split/verify.py` from the repository, or invoke that
script by absolute path from any directory. Run
`python -m pytest tests/test_arcbench_verifier_contract.py` to exercise the
negative controls. Each mutation test copies actual package files, checks that
the intended edit changed the file, and requires verification to fail.

`ARCBENCH_ORIGINAL` explicitly selects another uncompressed source file, for
example one extracted from a separately retained original ZIP. This override
bypasses the default reference digest by design. The supplied module plan is
specific to the recorded original; a different source needs its own review.
`ARCBENCH_BENCH_DIR` selects another `bench/` output or comparison directory.
The generator replaces that directory's `arcbench/` package and entry point.

## Structural checks

The verifier rejects duplicate or missing definitions, duplicate manifest keys,
missing/extra/wrong owners, missing/extra/duplicate module-order entries, changed
import bindings, missing runtime globals, changed callable signatures or class
bases, unaccounted top-level effects, altered bootstrap paths/line buffering/
application-import order, and changed entry-guard aliases. It reads manifest
literals instead of executing them. Bootstrap is compared against the original
sequence with the explicit one-directory relocation of `__file__` paths.
Standard-library import ordering is not pinned.

The compatibility facade has dedicated behavioral tests. Static body identity
and structural checks are evidence for the documented transformation, not a
formal proof of every Python execution or external provider response. Keep the
runtime differential checks and unchanged project regression suite alongside
this verifier.

## CLI phase extraction

`split_cli.py` mechanically extracts 17 sequential phase helpers and an explicit 121-field
`RunContext`. The 18-statement orchestrator keeps the original ordering and control
flow. `verify.py` validates the entire phase/context scaffolding and reverses it
before comparing the original `main()` AST. See `docs/arcbench_cli_phases.md`.

## Differential integration and test evidence

`offline_compare.py --original ORIGINAL_CHECKOUT --refactored NEW_CHECKOUT --output results.json` runs 41 paired invocations across six synthetic cases. It exercises real staged/replay readers, all three formalizers, solver findings, isolated bundles and refinement; compares output and all artifact hashes; blocks network use; fixes clocks/UUIDs; and isolates experiment persistence through the supported `_REPO_ROOT` override. Completed cases must have the exact expected primary Finding field and matching saved JSONL finding, rather than just a matching word in prompt text. `--case NAME` limits development runs to a selected case.

`compare_suites.py BASELINE.xml CURRENT.xml --original-root ORIGINAL_CHECKOUT --new-root NEW_CHECKOUT --output comparison.json` compares every original JUnit case identity, status and normalized failure/skip cause. New passing cases are allowed. Missing/duplicated tests, changed failures, or new failed/error cases fail the comparison. Additional skipped cases need explicit `--allow-new-skips`.

The bundled logs and XML retain their original paths inside `profiles/base-stage2/retired-artifacts.zip` (see `docs/refactor-validation/README.md`); the current stage and limitations are documented in `docs/REFACTOR_VALIDATION.md`. For reruns elsewhere, produce both XML files in the same Python environment and supply their checkout roots.
