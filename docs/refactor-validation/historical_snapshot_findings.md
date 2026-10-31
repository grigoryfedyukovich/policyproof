# Supplied snapshot comparison

The authoritative refactor baseline is `policyproof-main.zip`, as specified by the user. Its `pyproject.toml`, `backend/app/__init__.py`, README and changelog declare version **0.12.33**. Names in the historical inputs are numerically later; the user's designation of main as the target takes precedence over the version labels.

## Supplied historical artifacts are overlays

The 0.12.34, 0.12.38 and 0.12.39 ZIPs contain 15, 14 and 15 files respectively. They are incomplete overlays, not complete repository snapshots. Version 0.12.34's changelog explicitly describes a scoped overlay for 0.12.33. None of the three includes the intervening 0.12.35–0.12.37 implementations. Keep the exact uploaded artifacts; do not characterize them as independently runnable full repositories or as a complete reconstruction of 0.12.39.

| Overlay | Implementation paths absent from main |
| --- | --- |
| 0.12.34 | `backend/app/translation/formula_models.py`, `backend/app/translation/proof_refinement.py`, `bench/proof_refinement_measurement.py`, `bench/solver_first_progress.py` |
| 0.12.38 | `backend/app/translation/shared_program.py`, `bench/shared_program_measurement.py`, `bench/shared_program_score.py` |
| 0.12.39 | `backend/app/translation/question_binding.py`, `bench/question_binding_measurement.py`, `bench/question_binding_score.py`, `bench/recorded_pack.py` |

Each overlay also introduces its own tests and documentation. Main has earlier `source_program_compiler.py` / `source_program_models.py` / `source_program_service.py` functionality, but this is a different protocol, not the same files as the 0.12.38 shared formula construction and 0.12.39 signed binding APIs. The 0.12.34 `solver_first_measurement.py` diff factors its three formula reply classes into `formula_models.py`; main retains those classes inline.

Merging these overlays into this refactor would introduce workflows and APIs beyond the designated main baseline. It should be a separate integration task, not silently included in a behavior-preserving refactor.

## Missing original utilities

All supplied top-level ZIP member lists and all three evidence ZIPs nested in main were searched. None contains:

- `bench/summarize_bench_logs.py`
- `bench/make_heldout_split.py`
- `bench/restore_refinement_round.py`

The nested evidence ZIPs contain no Python source at all. Main documentation reports that these utilities were restored in an earlier cleanup, but their bytes are absent from this snapshot. Documentation and tests describe partial contracts; they do not recover the original implementation or establish identical behavior for a reimplementation.

| Missing utility | Present consumers and tests | Observable contract indicated by source |
| --- | --- | --- |
| `summarize_bench_logs.py` | `bench/paired_decision.py`, `bench/run_ordinary_benchmark.py`, `bench/b0plus_local_eval.py`, `tests/test_summarize_frontier_diagnostics.py`, `tests/test_generality_cleanup.py`, `tests/test_frontend_pilot.py` | `parse_log`, `summarize`, `VERDICT`; ordinary commitments separate from previews/failed processes; detailed diagnostic fields and target status |
| `make_heldout_split.py` | `tests/test_heldout_split.py`, `tests/test_generality_cleanup.py`, multiple runbooks | `_bucket`, `build_manifest`, CLI; deterministic salted label-independent partitions; exclusion membership; immutable output |
| `restore_refinement_round.py` | `tests/test_restore_refinement_round.py`, `tests/test_generality_cleanup.py`, `bench/arc_bench.py` archive comments, multiple runbooks | `build_restore_plan`, `apply_restore`, CLI; preview, stale-plan detection, backups, archive preservation, retired refinements and sibling ZIPs |

Main's `docs/GENERALITY_ARCHITECTURE_AUDIT.md` section G04 states that these paths had once been repaired; that is historical documentation, not evidence the supplied main archive includes them. Their absence must remain a clearly reported inherited limitation for an exact-baseline refactor. A later recovery should use original file bytes from the user's repository/history, or explicitly be treated as new implementation with its own behavioral review.

## Machine-readable evidence

`historical_snapshot_comparison.json` records SHA-256 values for the baseline archive, each historical archive and every overlay file, plus present/missing/different comparisons against main. This investigation did not change any baseline or historical source file.
