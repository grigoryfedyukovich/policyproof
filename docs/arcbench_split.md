# `bench/arc_bench.py` → `bench/arcbench/` package

`bench/arc_bench.py` was one 19,352-line module (362 functions, 4 classes, ~100 constants, and a
3,205-line `main()`). It is now a thin entry point backed by concern-specific modules, including the completed CLI phases.
The original bodies are checked after reversing explicitly documented mechanical rewrites; see the current [validation report](REFACTOR_VALIDATION.md) for exact scope and fresh evidence.

## Layout

| Group | Modules |
|---|---|
| Foundations | `bootstrap` (paths, `sys.path`, stdio), `state` (mutable run-state), `constants`, `bench_errors`, `console`, `dataset` |
| Leakage guard / LLM I/O | `leakguard`, `llm_config`, `llm_calls`, `workfiles`, `prompts` |
| Phase 1 (formalize) | `formalize`, `formalize_preprocess`, `vocab_ontology` |
| Phase 2 (scenario / question) | `translate`, `phase2_coerce`, `phase2_atoms`, `atom_coercion`, `raw_normalize` |
| Verdict gates | `answer_gates`, `fragmentation`, `deontic_axioms` |
| Refinement | `refine_bundle`, `refine_apply`, `core_check`, `phase_fills`, `action_identity_review`, `trust_reviews`, `frontier_bundle` |
| Diagnostics | `sat_diagnostics`, `frontier_diagnostics`, `action_identity`, `question_match`, `unmatched_question`, `outcomes` |
| Entry points | `cli_args` (`build_parser()`), `cli` (`main()`), `strict`, `scoring`, `deferred` |

The CLI coordinator is now 37 lines; 17 phase functions live in nine focused modules, with a separate explicit run context. See [the phase layout](arcbench_cli_phases.md). The largest new phase module is 477 lines.

## Rules for working in the package

1. **Cross-module references are late-bound module attributes**: `llm_calls._raw_call(...)`, not
   `from .llm_calls import _raw_call`. This is deliberate. It keeps `monkeypatch.setattr` working for callers
   in *other* modules, and it makes import cycles a non-issue.
2. **Mutable run-state lives in `state.py`** and is read/written as `state.X` / `state.X = ...`
   (`_WORK_DIR`, `_LLM_PROVIDER_NAME`, `_VOCAB_CACHE`, `_ACTIVE_REFINEMENT_RUNTIME`, ...). A
   `from .state import X` would capture a stale copy once `main()` reassigns it.
3. Module aliases must not collide with local variable names (`errors`, `term`, `vocab` did; they became
   `bench_errors`, `console`, `vocab_ontology`). `tools/arcbench_split/collisions.py` checks this.
4. Code that locates files relative to the *script* uses `bootstrap._BENCH_DIR` / `bootstrap._REPO_ROOT`,
   never `Path(__file__)`: the package is one directory deeper than the old file.

## Compatibility layer (why `arc_bench.py` is not just `from arcbench.cli import main`)

Callers depend on behaviours of the *old module object* that a plain split silently loses:

* **Per-load isolation.** Tests load `arc_bench.py` with `module_from_spec` + `exec_module` and never register
  it in `sys.modules`; each load had its own globals. `arc_bench.py` therefore creates a private copy of the
  whole package per load (`arcbench/_instance.py`).
* **Attribute reads/writes.** `arc._REPO_ROOT = path` (`paired_decision.py`) and
  `monkeypatch.setattr(ab, "_raw_call", fake)` are forwarded to the module that owns the name. The facade
  also mirrors live values into its own `__dict__`: pytest ≥ 9 snapshots `module.__dict__` before patching and,
  seeing nothing, would `delattr` the real function on undo.
* **The `__main__` guard** (exit 0 for `EmitPending`, exit 2 for config/runtime errors) is kept verbatim in the shim.

Tests that assert on the *text* of the implementation use `tests/_arc_source.py`, which returns the package
source as the old single file read (owner prefixes stripped). Their assertions are unchanged.
The compatibility facade remains part of the supported interface: existing callers can retain their imports and module-level patches.

## Verification and current status

The self-contained verifier checks all 464 moved definition/assignment units against a SHA-256-pinned compressed copy of the exact original source. It also checks bootstrap ordering and side effects, manifest ownership, imports, signatures, duplicates, and the entry guard. Mutation tests exercise those checks on real file copies. The application never executes the compressed validation reference.

```bash
python tools/arcbench_split/verify.py
python -m pytest tests --continue-on-collection-errors --junitxml=current-tests.xml
python tools/arcbench_split/offline_compare.py \
  --original /path/to/original/checkout --refactored . \
  --output offline-comparison.json
```

Read [REFACTOR_VALIDATION.md](REFACTOR_VALIDATION.md) for fresh test counts, the exact inherited failures, module compatibility, scope limits, and replay instructions. The untouched original has 15 failed tests and 11 collection errors because three utilities are absent from every supplied archive. That limitation remains visible. The original `BenchmarkLeakError` catch order is also retained.

## Completed phase and helper extraction

[CLI phase documentation](arcbench_cli_phases.md) describes the 17 phases, 121 cross-phase bindings, preserved unbound-variable behavior, and reversible AST check. Existing source-inspection assertions still inspect current source; the accessor normalizes moved names without changing literal strings or comments.

`bench/_common.py` contains canonical hashing, destination protection, and sealed-record hash validation. Thin wrappers retain the old signatures, imported aliases, and live dependencies in Step 3G/3J. `run` remains the Step 3G workflow owner; `EvidenceError` retains its historical class identity and module.
