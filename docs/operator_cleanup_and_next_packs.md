# Step 24 operator cleanup and next-fill packs

Step 24 retires action-identity as an active refinement phase and treats candidate-set drift in policy-materiality reviews as normal lifecycle churn. A stale top-level `refine_action_identity` review is archived and ignored; a stale `refine_policy_materiality` review is archived and a fresh current pack is emitted instead of aborting the benchmark item.

Two operator scripts keep repeated offline runs reproducible.

## 1. Sanitize live refinement state

```bash
python bench/sanitize_refinement_state.py --work-dir work-gpt8
```

This archives all top-level refinement JSON/prompt/preview/zip artifacts under each bundle's `refinement_history/operator-sanitize-.../` bucket. It preserves:

- `formalize_car.json`
- `scenario.json`
- `question.json`

Do **not** normally pass `--reset-phase2`. The next script refreshes the scenario/question prompts and resets only the fills whose semantic input actually changed.

For a deliberately destructive cleanup, `--delete` permanently removes the live refinement artifacts instead of archiving them.

## 2. Produce only the next packs that need filling

```bash
python bench/prepare_next_fill_packs.py \
  --base ../ConditionalQA/v1_0 \
  --work-dir work-gpt8 \
  --out-dir next-fill-packs
```

For every `dev-N` bundle the script:

1. runs `--advance-bundle` against the current CAR;
2. preserves current `scenario.json` / `question.json` fills when their semantic prompt is unchanged;
3. resets and collects only stale scenario/question phases;
4. when Phase 2 is already current, runs `--refine-bundle`;
5. copies only current `awaiting_fill` isolated packs to `next-fill-packs/packs/`.

The output contains:

```text
next-fill-packs/
  packs/                    # individual isolated zips
  logs/                     # advance/refine logs per item
  next_fill_manifest.csv    # phase + destination JSON for each pack
  next_fill_manifest.json
  failures.json
  README.txt
  next_fill_packs_bundle.zip  # transport only; do not upload as one model pack
```

Each zip under `packs/` must still be filled in an isolated model session. After copying each completed JSON to the `destination_json` listed in the manifest, rerun `prepare_next_fill_packs.py`. It will move the corpus to the next currently valid frontier.

This workflow intentionally avoids `ls work-gpt8/*_core_check.zip` or other cumulative directory listings as a workload signal: old isolated zips can remain from previous generations, while the manifest and current JSON placeholder state define what is actually pending.
