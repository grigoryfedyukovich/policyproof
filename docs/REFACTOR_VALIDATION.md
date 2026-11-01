# PolicyProof refactor validation — stage2

Date: 2026-11-01. Authoritative input: `policyproof-main.zip`. Package version remains **0.12.33**.

This complete cumulative snapshot includes the validated package split and compatibility fixes, then decomposes the runner into 17 named phases and extracts three shared benchmark primitives.

## Scope and lineage

The user explicitly designated `policyproof-main.zip` as the target. Its source, README, changelog and project metadata identify it as 0.12.33. The supplied 0.12.34, 0.12.38 and 0.12.39 archives contain 15, 14 and 15 files respectively: they are partial overlays with additional functionality absent from main, not earlier complete checkouts of this exact target. Their exact original bytes remain separate. Integrating their added workflows would change the target's functionality, so they were not merged.

See [input archive hashes](refactor-validation/input-archives.json), [historical comparison](refactor-validation/historical_snapshot_findings.md), and the [per-file comparison](refactor-validation/historical_snapshot_comparison.json). The provided set lacks the 0.12.35–0.12.37 implementations; no complete historical 0.12.39 reconstruction is claimed.

All original backend source and the project version/dependency declarations remain byte-identical. There are no removed or renamed repository paths. Each delivered archive has all repository files, a one-line root `msg.txt`, and this evidence; no earlier archive or overlay must be applied first.

## Completed package split

The original 19,352-line `bench/arc_bench.py` is now a stable CLI/import facade backed by concern-specific modules for configuration, source loading, formalization, translation, solver orchestration, gates, diagnostics, refinement, and reporting. Cross-module references are late bound; the original mutable run state has one owner.

The compatibility layer was repaired and tested for:

- Complete legacy namespace and star imports, including imports before any attribute is read.
- Attribute and dictionary assignment/deletion/restoration, including imported standard-library names.
- Live retained namespace dictionaries and pytest monkeypatch restoration.
- Independent state on separate loads, repeated execution, and absolute loads from separate checkout paths.
- Correct repository/vocabulary lookup paths and `_REPO_ROOT` overrides.
- All 362 original function signatures, module annotations, and type-hint resolution results (the same two baseline unresolved hints remain unresolved).
- Exported function/exception pickle round trips in a fresh Python process.
- Private-module cleanup after unregistered loads, while retained function aliases remain callable.
- The original CLI exception-to-exit-code mapping, including its existing `BenchmarkLeakError` catch order.

The facade remains supported because existing scripts and callers use its module-level interface. Direct package imports are also available. Existing source-inspection assertions were retained; their accessor follows the current implementation instead of inspecting only the short facade. Assertion-AST checks confirm 804 unchanged assertions across the 11 adapted existing test files. Two tests that used inspect.getsource(main) now follow actual phase calls; deliberate live-source mutations still make those original tests fail.

## CLI phases and shared primitives

`bench/arcbench/cli.py` is a 37-line coordinator module. Its `main()` creates one `RunContext` and calls 17 phases in the original order: configuration, item loading, provider setup, source preparation, bundle dispatch, formalization, scenario encoding, question encoding, primary verification, frontier diagnostics, support checking, translation assessment, review loading, answer gates, review reports, refinement emission, and final reporting.

The phase implementations occupy nine focused modules. The explicit context declares 121 bindings that cross phase boundaries; independently reused temporaries stay local. No existing conditional, loop, try block or with block is split across functions. Lazy imports execute at their original phase, and error classes/messages for unbound locals and free variables are preserved. The one `locals()` membership check remains in the same scope as its assignments. An independent bytecode audit checked all 400 original local names across 50 phase/nested code objects and found no accidental global-name fallbacks. A separate [resource-lifetime audit](refactor-validation/stage2-resource-lifetime-audit.md) checked five local provider/cache configurations and confirmed that the raw client, shared dump state and existing context-manager scope survive the phase boundaries.

`bench/_common.py` contains the implementations of `canonical_sha`, `_safe_dest`, and `require_hash`. Original import locations and signatures remain as thin wrappers that pass their live dependencies, preserving existing aliases and monkeypatch behavior. The Step 3G orchestration function `run` and Step 3J's `EvidenceError` remain at their original owners because their existing behavior depends on that ownership.

## Fresh full-suite results

| Tree | Passed | Failed | Collection errors | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Uploaded main, untouched | 2,331 | 15 | 11 | 2 |
| stage2 | 2,416 | 15 | 11 | 2 |

The comparison matched all **2,359 original cases**, with no missing tests, changed outcomes, or changed normalized terminal failure/skip causes. All **85 additional cases passed**.

These are fresh runs in the same environment, using `pytest tests --continue-on-collection-errors --junitxml=...`. The continuation flag makes all collectible tests run despite inherited collection failures; it does not suppress or xfail any failures. JUnit comparison checks every original test identity and outcome, rejects disappeared/duplicated cases, and requires added tests to pass unless an added skip is explicitly allowed. Full logs, XML, the comparison result, and supplemental contract checks are included under `docs/refactor-validation/`. This stage retains its initial full-run evidence: two extra source-inspection failures led to the live-source accessor correction, followed by the final full rerun reported above.

### Inherited failures

The following three files are absent from the uploaded main archive and every supplied historical archive, including the nested evidence archives:

- `bench/summarize_bench_logs.py`
- `bench/make_heldout_split.py`
- `bench/restore_refinement_round.py`

They explain the 15 failed tests and 11 collection errors in the pristine baseline. The exact [baseline nonpass list](refactor-validation/baseline-nonpasses.json) is included. `paired_decision.py` and `run_ordinary_benchmark.py` consequently cannot complete import; their `--help` failures match the baseline. The other tested wrapper help commands (`batch_run.py`, `b0plus_local_eval.py`, `prepare_next_fill_packs.py`) succeed identically.

The missing utilities were not reimplemented from partial test descriptions: that would be new behavior rather than demonstrably identical recovery. Restoring them requires their original source or a separately reviewed implementation. No existing test was skipped, xfailed, deleted or weakened to hide their absence.

## Equivalence checks

### Structural comparison

The verifier compares all **464 original functions, classes and assignment units**, excluding the three explicitly checked path-bootstrap assignments. It reconstructs the original syntax by reversing the documented mechanical module/name/state/parser transformations and the checked phase/context extraction. The original command guard and bootstrap path/stdio/import sequence are checked separately.

Ownership and import checks reject missing/wrong/extra manifest entries, duplicate definitions hidden by an index, deleted or rebound imports, unindexed modules, changed parser signatures, and unexpected import-time statements. Deliberate mutations of actual file copies test these failures. The exact original monolith is included only as a SHA-256-checked gzip validation reference, never as runtime code. The generator reproduces the delivered generated Python files byte for byte in a separate output directory.

### End-to-end offline comparison

**41 paired invocations** compare the original runner and this refactored runner against the same synthetic policy data and filled JSON replies:

- CAR formalization with VALID, INVALID, SATISFIABLE_BUT_NOT_ENTAILED, and IMPOSSIBLE_PREMISES findings.
- Legacy monolithic and preprocess formalization.
- Real staged emit/fill execution, then strict replay with explicit semantic-audit replies.
- Isolated formalize emission, advance, consumption, refinement emission, and empty/no-op refinement application for conclusive and open-world examples.

Each successful end-to-end case must reach Phase 3, have exactly the expected labelled `Finding`, and record the same `finding` and `logical_finding` in its saved experiment JSONL; matching early failures cannot pass. The real parser, prompt generation, file readers, schema validation, translation, gates, and SMT solver execute. Console output and all generated-file hashes are compared, including traces, SMT dumps, saved policy models and experiment JSONL records; ZIP member bytes are compared independently of ZIP entry timestamps. Network calls are blocked. Test clocks and UUIDs are deterministic; the supported `_REPO_ROOT` override isolates experiment persistence beneath the case directory. Only checkout path prefixes are normalized. No broad replacement of numbers, hashes, or solver findings can mask differences. Seven harness controls check that prompt text, the substring VALID in INVALID, missing logs, artifact failures, and conflicting saved findings cannot pass as completed runs.

An additional eight ordinary CLI subprocess cases compare help, argument rejection, leakage refusal and configuration errors. Five wrapper-entry smoke cases also match their baseline outcomes.

### Environment and lint

Validation used CPython 3.12.14, pytest 9.2.0, Pydantic 2.14.1, Z3 4.16.0.0, and cvc5 1.4.2. Exact relevant installed versions are in `runtime.json`. Lint findings inherited from verbatim moved code remain visible; no claim is made that the existing repository is globally lint-clean. Added infrastructure and compatibility tests are checked separately, and the refactored runtime has no undefined-name findings.

## What this establishes

The observed CLI/API behavior, baseline test outcomes, deterministic offline workflows, emitted data, signatures and source-level logic are preserved by the checks above. The backend proof/translation semantics were not edited. No model-quality or benchmark-accuracy improvement is claimed, and no paid/live LLM calls were made.

This is not a universal formal proof over every input, Python implementation or external provider. A refactor necessarily changes source file names, traceback line locations, call-frame structure and function-global dictionary layout; the compatibility facade uses a forwarding module/namespace. The checks ran on Python 3.12.14. The unavailable helper workflows cannot be certified while their source is missing.

## Reproduce

From the extracted repository root, in an environment with the declared development dependencies:

```bash
python -m pip install -e '.[dev,pdf]'
python tools/arcbench_split/verify.py
python -m pytest tests --continue-on-collection-errors --junitxml=current-tests.xml
python tools/arcbench_split/compare_suites.py \
  /path/to/original/checkout/original-tests.xml current-tests.xml \
  --original-root /path/to/original/checkout --new-root "$PWD" \
  --output current-test-comparison.json
ARCBENCH_ORIG_REPO=/path/to/original/checkout ARCBENCH_NEW_REPO="$PWD" \
  python tools/arcbench_split/cli_compare.py
python tools/arcbench_split/offline_compare.py \
  --original /path/to/original/checkout --refactored "$PWD" \
  --output offline-comparison.json
```

Use the separately retained uploaded main ZIP for `/path/to/original/checkout`. Run the same pytest command there with `--junitxml=original-tests.xml`, using the same Python environment, before comparing new local runs. The bundled XML records the fresh validation performed for this delivery. The self-contained structural verifier needs no external source path. Read the tooling README before regeneration: the migration generator intentionally replaces its target package and should be pointed at a fresh output directory when checking reproducibility.
