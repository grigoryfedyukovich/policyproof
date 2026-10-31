# Refactor verifier hardening

## Delivered changes

Overlay `verifier_stage/` onto the repository. It contains the source loader, generator integration, hardened stage-1 verifier, independent `verify_contract.py`, documentation, a compressed exact original and 20 compatibility/mutation cases. No production definitions are changed by these tools. The one approved production correction restores the original `RefinementRuntime`-then-`RefinementStopped` bootstrap import order, together with its generator template.

The new structural checker closes these concrete blind spots:

- Missing and extra owners, wrong owner locations and duplicate manifest keys now fail verification.
- Identical duplicate definitions can no longer disappear in a dictionary index. Per-module definition order is also checked.
- Missing/extra/duplicate module-order entries and unindexed package modules fail.
- Bootstrap paths, line buffering and application import sequence are checked against the original source with the explicit one-directory relocation. Standard-library header order may vary.
- External import bindings are compared with original imports; CPython `symtable` detects missing runtime global/import bindings.
- Original callable signatures and class bases are checked after the documented owner qualification reversal; parser extraction has its own exact signature contract.
- Unaccounted import-time statements and altered entry-point alias targets fail.
- The manifest is parsed as literal data without executing it, including rejection of invalid future-import headers.

The default original source is `tools/arcbench_split/original_arc_bench.py.gz`: exact original input bytes, SHA-256 checked before parsing. `ORIGINAL_SOURCE.md` records both the original source and input archive digests. The application never imports or executes this reference. An explicit `ARCBENCH_ORIGINAL` override remains available. Default paths are relative to the tool location rather than the working directory.

## Fresh validation

- Hardened structural checker plus all 464 moved-definition comparisons: pass on the staged repository.
- Generator: all 44 generated Python files byte-identical to the validated stage-1 package and shim.
- New test file: **20 unique cases exercised successfully**, comprising two positive controls and 18 real-file mutation rejections. Initial 18 cases passed together in 81.57 seconds; the subsequent invalid-manifest-future control passed separately; the new standard-library reorder positive control and all three affected bootstrap negatives passed together. This is 23 successful executions with three deliberate retests, not 23 unique tests.
- Ruff on the independent checker and mutation test file: all checks passed.

Evidence: `verifier-contract-tests.xml`, `verifier-manifest-future-test.xml`, `verifier-bootstrap-tests.xml`, and `verifier-stage-files.json`.

## Stage-2 integration

The CLI extraction agent received the API and loader changes. `check_contract(tree, units, owner, package, extra_modules=...)` permits only explicitly named new phase/context modules whose complete ASTs are pinned independently by `split_cli.inline_verified_main`. They add no legacy facade exports. Preserve `read_manifest` and structural-check integration when adding the main reconstruction pass.

## Scope

These checks support the specific documented transformation. They do not establish full observational equivalence for every possible Python execution, provider response, or introspection operation. The compatibility facade remains subject to its dedicated behavioral tests; runtime differential checks and the project regression suite remain necessary evidence.
