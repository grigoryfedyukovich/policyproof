# Restored benchmark utilities

Stage 4 supplies three benchmark utilities referenced by the existing source,
tests and runbooks but absent from every provided repository archive. These are
new compatible implementations from those surviving contracts. They are not
represented as recovered historical source bytes.

| Utility | Restored behavior | Reproduction limit |
| --- | --- | --- |
| `bench/summarize_bench_logs.py` | Ordinary verdict parsing; CSV/JSON/table summaries; SAT, grounding, action identity, materiality and trust diagnostics; process-outcome checks | Old logs without subprocess receipts retain an unknown exit status. Logs alone do not establish missing cohort members or actual refinement calls. |
| `bench/make_heldout_split.py` | Deterministic, label-independent salted ID partition; exclusions; stable membership under row order; exclusive manifest creation | The unavailable old hash mapping cannot be inferred. Preserve historical manifests; do not regenerate them as though they used this new algorithm. |
| `bench/restore_refinement_round.py` | Read-only preview; archive/live-state validation; stale-plan refusal; current-state backup; restoration and retirement of obsolete refinement artifacts | Apply requires the explicit native `--apply` option. Multi-file recovery is not a filesystem transaction; interrupted work retains its backup and reports its location. |

The ordinary log summary never treats a preview verdict or an unsuccessful
process as a committed prediction. The held-out manifest records its algorithm,
salt hash and ID-cohort hash. Recovery preserves the selected source round and
controller budgets/history, and rejects cross-bundle rounds and symlink paths.

## Selecting the tools without changing historical profiles

The five stage-3 profiles retain their exact definitions, base/overlay manifests
and runtime identities. Five additional profiles add only these three utility
files:

| Historical profile | Additional tools profile |
| --- | --- |
| `legacy-arc-033` | `legacy-arc-033-with-tools` |
| `solver-first-033` | `solver-first-033-with-tools` |
| `grounded-034` | `grounded-034-with-tools` |
| `shared-program-composite-038` | `shared-program-composite-038-with-tools` |
| `signed-target-composite-039` | `signed-target-composite-039-with-tools` |

Each new profile retains the historical default command and adds `summarize`,
`heldout-split`, `restore-round`, `ordinary` and `paired` entry points. The latter
two existing runners can now import the restored summarizer. New utilities do
not change backend semantics or the native solver-first/grounded fingerprints.
Their source bytes are separately registered by the
`restored-bench-tools-v1` additive inventory.

```bash
python bench/policyproof_profiles.py materialize grounded-034-with-tools \
  --runtime /absolute/new/runtime
python bench/policyproof_profiles.py run grounded-034-with-tools \
  --runtime /absolute/new/runtime --command summarize -- \
  /absolute/logs --format json
```

The top-level checkout also contains these utilities for direct execution.
The previous registry and commit message are retained under `profiles/history/`.
No previous repository path or feature is removed.

## Fresh grounded experiments

`bench/fresh_grounded_campaign.py` is an offline coordinator outside the pinned
historical runtime. It uses the original native prompts and controllers in
separate verified subprocesses. A new campaign can choose `pool=all` or
`pool=latest` and the native refinement budget of 2 through 5. Every attempt,
first response and closed stage is retained in either mode.

The default fresh sequence contains a real initial generation, one calibration,
and two grounded refinements. Its completed initial and calibration freezes
serve as actual native history. This avoids describing an empty pre-generation
snapshot as a historical first check. The coordinator invokes no model or
evaluator; an external responder fills each exact native request once.

Independent solver-first and grounded reexecution tools check closed runs before
evaluation. The paired replay utility compares the original and refactored
implementations using exactly the same requests and first replies. These new
experiments can test the restored method. Exact replay of an older result still
requires that older run's original responses and saved pools.
