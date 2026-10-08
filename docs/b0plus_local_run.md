# B0+ frozen local evaluation protocol (2026-10-07)

This is the **operator runbook** for the B0+ fixes layered on `main`. The historical `20bc2b52...` B0 revision is a *candidate comparator*, not a verified Git identity for the Sep-16 archived execution. Do not checkout B0 to run B0+. The historical B0 item outcomes and proof-driver classes are recovered from [`b0plus_sep15_decision_drivers.md`](b0plus_sep15_decision_drivers.md); they represent a different, previously executed extraction and a benchmark repeatedly seen in development. They are **not** an independent holdout.

## Prerequisites and verification

Run in a clean local checkout of this delivered tree, using your normal Python environment with Z3 installed. Z3 is required even for pytest collection of some verifier tests. Install the project dependencies using its existing Python setup (for example `python3 -m pip install -r requirements.txt` and `python3 -m pip install -e .`), and verify:

```bash
python3 -c 'import z3, pydantic; print("z3", z3.get_version_string())'
python3 -m compileall -q backend bench
PYTHONPATH=backend python3 -m pytest -q \
  tests/test_b0plus.py tests/test_b0plus_metadata.py \
  tests/test_b0plus_local_eval.py tests/test_restore_refinement_round.py \
  tests/test_car_prompt_schema_contract.py tests/test_relation_encoding_shapes.py \
  tests/test_deontic_encoding.py tests/test_permission_encoding.py \
  tests/test_refusal_polarity.py tests/test_sep30_batch_regressions.py
PYTHONPATH=backend python3 -m pytest -q
python3 bench/b0plus_fixtures.py
```

Run `bash scripts/validate_b0plus_local.sh` for the same full preflight with output captured to `b0plus-local-validation/`; the script stops if any test fails. **Do not start a corpus run with a red suite.** Known previous failures: three assertions in deontic/question-prompt tests (addressed here), missing restoration script (restored), and production docstring with dev IDs (removed). There may be separate unrelated failures in your local environment; record them instead of silently skipping.

## End-to-end operator workflow (one extraction, two replay modes)

Do not use an old `work-gpt8`, old refinement packs, or an old Phase-2 cache: actor/exception semantics and `policy_semantic_hash` can change. Use a **new** experiment root and the **same** fixed full-source corpus for all phases. The utility runs the repo's existing offline isolated-pack pipeline; it never calls an LLM or passes gold answers to translators. The operator fills each requested JSON with an external model. Run all commands from repo root:

```bash
export BASE="../ConditionalQA/v1_0"
export EXP="$(pwd)/b0plus-frozen-20261007"  # choose a NEW nonexisting path
export PYTHONPATH=backend

# 0. Prepare immutable corpus/source fingerprints and a new run directory.
python3 bench/b0plus_local_eval.py init --base "$BASE" --root "$EXP" --split dev

# 1. Generate Phase-1 CAR prompts and placeholders; NO LLM is called.
python3 bench/b0plus_local_eval.py emit --root "$EXP"

# 2. FILL $EXP/packs/<item-id>/formalize_car.json from that item's
#    formalize_car.prompt.txt (one independent extraction per policy/item).
#    Do not submit gold labels, previous B0 results, or scenario/question.

# 3. After CAR fills are present, emit two isolated Phase-2 prompts per item.
python3 bench/b0plus_local_eval.py advance --root "$EXP"

# 4. FILL scenario.json and question.json separately, in independent model
#    sessions using their respective isolated prompts and exact hash metadata.
#    Scenario never sees question; question never sees scenario.

# 5. Verify all 285 completed packs, freeze, copy and SHA-256 hash them.
python3 bench/b0plus_local_eval.py freeze --root "$EXP"

# 6. Replay EXACT frozen fills with identical default 'main' gate settings.
python3 bench/b0plus_local_eval.py replay --root "$EXP" --mode both

# 7. Build all 143 binary B0 -> B0+ transitions and driver-specific tables.
python3 bench/b0plus_local_eval.py report --root "$EXP"
```

The `init` action binds corpus hashes, prompt/schema/composer hash, runner hash, B0+ actor parser hash and policy-semantic hashing code. The `freeze` action requires valid, non-placeholder JSON in **all** 285 bundles (the full 285 is deliberately processed; scores are reported only over the historical **143 binary** subset), hashes the base fills and prompts, and copies them to `frozen/` unchanged. Replay rejects any modified frozen file or modified bound source/corpus file. Replays operate on separate **copies**, because `--consume-bundle` can update manifests/other runtime artifacts. They do not reuse refinement generations and perform no refinement application.

If replay stops on an item due to an environment or missing-dependency problem, resolve it **without changing bound source or frozen inputs**, then run:

```bash
python3 bench/b0plus_local_eval.py replay --root "$EXP" --mode both --resume
python3 bench/b0plus_local_eval.py report --root "$EXP"
```

The runner marks an item successful only after an actual `PASS`, `FAIL` or `DEFERRED` verdict line is present; a process exit code of 0 alone is insufficient. `report` will refuse incomplete/missing binary score rows, unknown labels or gold mismatches. The user-facing logs are under `runs/{classical,normal-case}/logs/` with mode-specific copies of packs and full diagnostic traces under each mode. `runs/<mode>/summary.csv`/`summary.txt` are generated by the existing summarizer. Don't aggregate partial runs.

### Optional alternate gate-policy experiment

The default replay leaves `--fragmentation-gate abstain` and all other ordinary `main` gates in place. P2 is intended to prevent conjunction fragmentation at **extraction**, but old `main` still has a separate structural fragmentation gate. If the primary run reveals its effects, start a **separate new experiment root** using the same frozen files only after a preregistered ablation; the runner accepts `--fragmentation-gate warn|off` but will not mix flags under an existing mode name. The historical B0 gate configuration may be different and cannot be assumed identical merely because the CAR artifacts are reused in a new run.

### Output files and what they prove

| Path | Meaning |
|---|---|
| `run.json` | Dataset, binary-item IDs, hashes for input corpus and relevant code. |
| `freeze_manifest.json` | Exact SHA-256 for every frozen base artifact and prompt. |
| `runs/classical/{logs,summary.csv,summary.txt}` | Classical assumption-free exception semantics (unmentioned triggers free). |
| `runs/normal-case/{logs,summary.csv,summary.txt}` | Diagnostic open-world override: unmentioned exception expressions assumed inactive. Committed answers are tagged with their actual assumptions. |
| `runs/<mode>/settings.json` | Fixed flags and source/corpus hashes; no silent settings drift. |
| `analysis/transitions.csv` | All binary IDs with B0, classical and normal-case scores, findings, historical proof driver, assumption tags, and transition labels. |
| `analysis/metrics.json` | TP/TN/FP/FN/abstain, coverage, selective accuracy, strict accuracy, proof-finding distributions, paired transitions, assumption-tag counts and historical-driver retention. |
| `analysis/report.md` | Human-readable primary metrics, four historical FP transitions, 21 policy-only vs 9 scenario-dependent historical TP strata. |

`report` reconstructs **B0's 37 commitments** (TP=30, TN=3, FP=4, FN=0) from the appendix, and treats the other **106/143** binary cases as B0 abstentions. If the appendix ever disagrees with archived B0 logs, resolve that before making a public claim. The four historical B0 FPs were `dev-65`, `dev-125`, `dev-167`, `dev-281`; check each before looking at aggregate coverage. The 21 policy-only historical TPs and 9 scenario-dependent historical TPs must be analyzed separately, including any change from committed to abstention or vice versa.

### Evaluation questions and expectations

1. **Safety, not raw TP recovery:** Which historical FPs cease to be committed? Does a new FP or FN appear? A fall in TP can be an expected effect of enforcing conjunctive eligibility and correct exceptions. Aim for no fresh counterexamples to source semantics, but make **no promise of zero FP**.
2. **Source-faithful proof driver:** Retained policy-only approvals may still be unsupported by the actual scenario, even if correct against gold. Don't count solver validity as natural-language faithfulness. For the 9 scenario-dependent historical TP items, compare source clauses, scenario premises, rule antecedents, proof cores and `source_quote` offsets.
3. **Classical first:** Treat `classical` as the reference relative to its formalized policy/assumptions. `normal-case` assumptions are **not** a sound default under incomplete natural-language scenarios. Record precision and coverage separately; audit all normal-case-only commitments, not just apparent improvements.
4. **Translation quality:** Record Phase-1 schema failures, unsupported policy clauses, unmatched question rates, actor mismatch rates and actor-label quality, provenance unresolved diagnostics, exception attachment, conditional eligibility representation, and Phase-2 hash problems. These are explanatory metrics, not added release gates.
5. **Consistency with B0:** B0 and B0+ use **different extractions**, so B0-to-B0+ transitions cannot individually isolate one code fix. The two B0+ modes are a controlled assumption-default comparison **because they replay byte-identical frozen inputs**. The Sep-16 B0 archive lacks an exact Git SHA; refer to it as the archived Sep-16 execution state.
6. **A held-out check later:** Only after preserving and reporting these dev results, freeze any mechanism-based adjustments in a new commit. Use the deterministic `bench/make_heldout_split.py` procedure (with a chosen salt and pre-registered exclusions) *before* reading held-out outcomes. Because the 285 dev items have already influenced design, a genuinely independent held-out population is preferable. Never claim confidence/precision improvements from the repeated dev evaluation alone.

### Expected counts versus unknown numbers

Known baseline: 285 total items, 143 binary (98 yes/45 no), 37 historical B0 commitments, 106 B0 binary abstentions, with 30 TP/3 TN/4 FP/0 FN. B0 committed accuracy was 33/37 = 89.2%, coverage 37/143 = 25.9%, strict accuracy 33/143 = 23.1%. Its 30 TPs split into 21 policy-only / 9 scenario-dependent. **No B0+ corpus-level TP/TN/FP/FN or expected coverage is yet verified** after this patch; the experiment will establish these. Do not set “recover all 30 TP” as the acceptance criterion. Simple successful completion is 285 valid frozen packs, 285 completed logs per mode, 143 binary scored rows per mode, and a 143-row transition file.

### Fix-specific checks

- Distinct exception clauses remain separate disjunctive triggers, but multiple `conditions` **within one separate exception clause** must be combined according to `condition_logic=all|any` before attachment. Confirm in `tests/test_b0plus.py` and metadata-only tests.
- A named exception for `appeal` must not silently defeat the sole `claim` rule. An unattached exception creates a query-local taint, not a spurious alternative grant.
- `what/when/where/why/how/who` + auxiliary question subjects must be parsed with the full whitespace boundary; role matching is not lexical detection over the entire question.
- An applicant action whose label starts `court ...` must be explicitly tagged applicant, even though its legacy action ID resembles the actor-prefixed encoding; such an override must affect freshness hashes.
- `source_quote` spans use offsets into the **original** source (not a whitespace-normalized copy). Exact quote collisions/duplicate clauses should be reviewed as a provenance limitation; no unsupported claim of unique clause identity is made.
- Never introduce another corpus-trained lexical abstention gate before the frozen transition analysis.

## Restoring an accidentally committed historical refinement

The restored `bench/restore_refinement_round.py` is unrelated to the B0+ evaluation itself. It previews by default, checks that a `round-NNNN` and its originals belong to the selected bundle, backs up overwritten live data, retires stale top-level refinements/previews/isolated ZIPs, and preserves the archived round. Use only on an **older mutable work directory**, not the fresh frozen benchmark:

```bash
python3 bench/restore_refinement_round.py --bundle work-old/<item-id>
python3 bench/restore_refinement_round.py --bundle work-old/<item-id> --apply
```

The rollback utility backs up the current state under `refinement_history/recovery-backups/<timestamp>-<id>/`. Review its preview and keep those backups. It is not a substitute for git or a database transaction if interrupted mid-copy; use the backups to recover manually if that rare event occurs.
