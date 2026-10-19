# Step 3H — Replay-equivalent CAR preprocessing and core-rule identity

## Problem and reproduced cause

Step 3F/3G reconstructed policy rules directly from `formalize_car.json`.
But the live/frozen replay follows `arc_bench.advance_frontier_bundle` and **first**
parses/coerces the atom list, retains omitted quantitative source statements,
and runs `apply_initial_car_safeguards`. Some records are downgraded to
unsupported diagnostics. Because rule IDs are sequential (`r-001`, ...), every
later rule moves when an earlier supported atom is downgraded. A source-verified
candidate rule from the raw JSON is therefore not necessarily the rule in the
solver's proof trace.

The uploaded evidence showed a replay-reported agency-payment rule `r-024`
while raw recomposition assigned it `r-025`. Reproducing the actual preprocessing
makes it `r-024`, without changing its action, source quote, or policy semantics.

## Implemented

- Step 3F witness composition now uses the same parsing/coercion, quantitative
  coverage retention, initial CAR safeguards, and `atom_to_answer_dict` as the
  production frozen workflow. Diagnostic metadata records counts and safeguard
  changes, without changing the original JSON.
- Step 3G additionally compares the **full rendered rule** (ID, name, guard,
  exception lines, assertion) with the replay log's structured rule listing.
  It does not use ordinal ID matches alone. Source span labels can differ when
  recomposing and are excluded from this comparison. Missing, changed, or
  duplicated listings fail closed.
- Step 3H generates separate `analysis/step3h/` parity reports without
  overwriting Step 3F/3G evidence or modifying frozen data.
- New synthetic regressions show rule-ID drift after a descriptive statement
  is downgraded, a correct rule-identity recovery, and failure on tampered
  guards, duplicated listings, missing render signatures, and stale reviews.

## Local validation and frozen replay

From the repository root:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
export EXP="$(pwd)/b0plus-step3d-frozen-replay"
bash scripts/validate_step3h_local.sh --full
bash scripts/run_step3h_frozen_parity.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245
cat "$EXP/analysis/step3h/replay_parity.md"
```

Output: `replay_parity.csv`, `replay_parity.md`, and Step 3G-style
`core_dossiers.json`, `review_assessments.json`, `review_frontier.csv`,
`review_templates/`, and `summary.md`.

Keep all judgments `release_certified=false`. A bound replay rule still does
**not** establish that the policy extraction captured all governing scope,
that the scenario establishes the subject's status (particularly agency-worker
eligibility), or that all unsupported fragments are non-defeating. No answers
are automatically released. Do not re-extract CAR/Phase 2 files or rerun the
full 285-item benchmark at this stage.

After the replay, the next research decision concerns the unrepresented
**applicability of the rule to the scenario's participants**, not ordinal rule
numbering. An independently checked premise and source-grounded actor/status
binding would be required before any release can be considered.
