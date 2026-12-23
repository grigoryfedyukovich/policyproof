# Selectable historical source profiles

See [Historical workflows](../docs/HISTORICAL_PROFILES.md) for the profile catalog,
parameters, reproduction commands and validation boundaries.

`base-stage2-manifest.json` binds the complete earlier refactor. Each versioned
overlay has a separate manifest and byte-exact source payload. The registry
selects an ordered composition; the dispatcher verifies these inputs before
building or running an isolated source directory.

The live backend and original command entry points are preserved. Nothing in
this directory changes a frozen experiment's saved source hash, first replies
or evaluator labels. The 0.12.38/0.12.39 compositions do not claim recovery of
the missing intervening release sources.

Prior delivery messages are retained under `base-stage2/` and `history/`.
They describe their original deliveries, not current operator instructions.

Retired diagnostics and superseded documentation bytes are preserved in
[`base-stage2/retired-artifacts.zip`](base-stage2/README.md). The dispatcher checks
them against the original base inventory; historical runtime identities remain
unchanged while live documentation can describe the current state.

`base-stage2/retired-release-sources.zip` supplies the exact original bytes of
the diagnostic, canonicalization, tests, and metadata edited for the current
release. It is allowlisted by source path and checked against the original
inventory hashes. The loader uses those bytes for historical composition even
when a newer live module supplies the current verifier behavior.

Run `python -m scripts.research_release profiles` from the checkout root to
validate both registries and verify all v2 profiles in fresh runtimes.
