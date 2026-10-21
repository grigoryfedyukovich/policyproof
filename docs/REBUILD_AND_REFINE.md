# Rebuild, freeze, evaluate, then refine

This runbook now includes the bounded controller described in
[CONTROLLER.md](refinement_controller/CONTROLLER.md). Older Step reports are experiment
records, not a global development plan. A corpus directory and independent
model fills are external inputs. This checkout does not contain a fresh complete
285-item extraction or model credentials.

## Validate

From the repository root:

```bash
python -m pip install -e '.[dev]'
bash scripts/validate_generality_cleanup.sh
```

The command runs full tests, scoped lint, compilation, generic fixtures, and
bundled historical replays. Optional tests report skip reasons. No LLM calls.

## Rebuild all three phases

Set the first path to your actual ConditionalQA `v1_0` directory. Choose a new
experiment directory; `init` refuses to overwrite one.

```bash
export PP_BASE=/absolute/path/to/ConditionalQA/v1_0
export PP_RUN="$(pwd)/runs/generality-baseline-01"
python bench/b0plus_local_eval.py init --base "$PP_BASE" --split dev --root "$PP_RUN"
python bench/b0plus_local_eval.py emit --root "$PP_RUN"
```

Fill each `packs/<item>/formalize_car.json` from its `formalize_car.prompt.txt`.
The sibling `<item>_formalize_car.zip` is the isolated pack; the prompt embeds
the exact live schema. Use separate model sessions for independent tasks. A
combined transport archive is not a combined model prompt. Do not reuse old
repaired CARs for a fresh baseline.

```bash
python bench/b0plus_local_eval.py advance --root "$PP_RUN"
```

Fill `scenario.json` and `question.json` independently from their own packs.
Scenario translation sees scenario plus policy vocabulary; question translation
sees question plus source-backed outcomes. Neither sees the other phase or gold.
Preserve qualifiers, conjunctions, explicit negatives, and unsupported content;
do not force a match. `advance` rechecks CAR dependencies even when Phase-2
prompts already exist, preserving reusable fills or resetting stale ones through
the runner's existing compatibility checks.

## Freeze and measure

```bash
python bench/b0plus_local_eval.py freeze --root "$PP_RUN"
python bench/b0plus_local_eval.py replay --root "$PP_RUN" --mode both
python bench/b0plus_local_eval.py report --root "$PP_RUN"
```

Read `analysis/report.md`, `analysis/transitions.csv`, `analysis/metrics.json`,
and the per-mode `summary.csv`. Historical B0 comparison applies to the original
dev corpus; it is not a general report command for arbitrary datasets.
Per-mode summaries work independently.

Freeze copies only declared CAR/Phase-2 responses, prompts, manifest, and known
optional secondary audit/repair responses. Core reviews, refinement fills and
release previews are excluded. New runs bind the full implementation file set,
dependency specifications, policy vocabulary, historical comparator table and
runtime versions. Source additions/deletions/modifications invalidate the run.
Legacy metadata remains readable but retains its old partial assurance.

Classical is primary. `normal-case` assumes unmentioned exceptions absent and
is a separate diagnostic. Offline replay explicitly skips missing secondary
semantic audits; supplied audit responses, including negative ones, are retained.
Three-file offline replay and live audited inference are different protocols.
Byte freezing proves reproducibility, not source faithfulness or freshness of a
secondary response already stale before freezing.

For unfinished replay, add `--resume` under identical settings. A source change
requires a new run. An explicit fixed-input code ablation can use
`scripts/prepare_step3d_replay.py`; it records old/new source and runtime lineage,
and does not become held-out evidence.

## Measure current mutable bundles without refining

```bash
python bench/run_ordinary_benchmark.py \
  --base "$PP_BASE" --work /absolute/path/to/current-bundles \
  --output "$(pwd)/runs/current-ordinary-01"
```

The runner discovers items from the split, preflights and copies the cohort,
records process exits and writes `summary.csv`, `summary.json`, `completion.json`.
Read expected/completed counts together: failed processes are not abstentions
or true negatives. Existing output is never deleted. No apply/refine flag is used.

## Refine a copy after preserving the baseline

Use [the algorithm reference](VERIFIER_FIRST_REFINEMENT.md) for routing and
termination. Work on a separate copy of the completed bundles. For one selected
bundle, substitute its actual item ID and path:

```bash
python bench/arc_bench.py --base "$PP_BASE" --item ITEM_ID \
  --formalize-mode car_monolithic --refine-bundle /absolute/path/to/copied-bundle
```

Fill only the current manifest-defined pack. CAR changes use
`--apply-refine-car`, fresh `refine_scenario` and `refine_question` fills, then
`--apply-refine-all`. Phase-2-only changes use `--apply-refine-all` directly.
Grounding uses `--apply-scenario-grounding` after a refreshed current dry-run.
These commands take the same base/item/formalize-mode arguments as the example.
Materiality/trust previews do not have a release command.

`apply-refine-all` immediately plans a new round; new top-level packs do not
establish that another repair is justified. Stop on no-op, repeated defect,
missing information, or unsupported semantics. The controller records immutable request budgets (six total and two per owner
by default) and stops no-ops/cycles. See the controller runbook for overrides and
fresh-session/recovery behavior. The bulk pack-preparation helper
can apply filled reviews, so it must not be used as a read-only listing.
See [refinement formats](refine_mode.md) for exact files.

After justified changes, measure the copied work using the ordinary runner and
compare item transitions to baseline: correct new answers, lost correct answers,
new FP/FN, abstention reasons, attempts and cost.

## Recovery and independent evaluation

For mutable work only:

```bash
python bench/restore_refinement_round.py --bundle /absolute/path/to/copied-bundle
# Inspect the plan; repeat with --apply to restore it.
```

Recovery checks ownership/freshness, backs up live files and sibling ZIPs, restores
the selected complete generation, and preserves the archived round. An interrupted
filesystem write can require recovery from the retained backup.

Previously inspected ConditionalQA items are development data. Partitioning them
now does not undo exposure. Prefer another corpus or untouched official split.
`bench/make_heldout_split.py` provides immutable label-independent partitions
for preregistered work; exclude all previously inspected IDs. A new salt is not
fresh evaluation evidence.
