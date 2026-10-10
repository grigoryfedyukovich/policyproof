# B0+ Step 3D — source-scope, question shape, actor binding, rule-local audit

## Status

Cumulative source tree on top of `policyproof-b0plus-step3c-tests-fixed.zip`. This patch contains **no benchmark-gold-conditioned rule**, no new LLM phase, and no modification to the original frozen Step 3C experiment. Source-level changes alter semantic matching; a different policy hash or runner identity is therefore expected on an isolated replay.

## Changes

**P0 — malformed Phase-2 question ambiguity:** A bare `ambiguities` string is preserved as `{text,reason,blocking:true}`, the match is forcibly invalidated, and the conclusion is replaced with the protocol-only Boolean-false placeholder. The input response file itself is *not* overwritten. This eliminates the dependency on a missing offline `question_repair` call for this specific known shape. Other malformed data still fails schema validation. The result remains **ABSTAIN**, not a newly proven no. The translation prompt now requires typed ambiguity objects.

**P1 — complaint-specific exclusions:** A generic permission to complain no longer passes the deterministic release audit when the policy contains an explicit unlinked complaint-subject prohibition. This checks both compiled rules and verbatim unsupported policy fragments: in the Step 3C frozen extraction, qualified wording in a shared source quote causes separately extracted unconditional prohibitions to fail the conservative modal guard and remain unsupported. In that circumstance the permission proof is blocked, not reinterpreted as a negative answer. No time point is transferred between events; no hard-coded result for a particular item is introduced. The mechanism deliberately abstains in cases where the complaint subject has not been resolved.

**P2 — rule-local overlap evidence, conservative:** A new `_rule_local_overlap_audit` reports candidate rule IDs, whether verbatim rule quotes appear in the original source, and unresolved overlapping fragments. The default `policy_overlap` veto is **not** relaxed. A source-quote outside a local window does not prove an exception irrelevant; this audit is diagnostic and not a source-fidelity certificate. Fully automatic, justified releases of `dev-107` or `dev-136` remain open research/engineering work; false certainty is worse than those abstentions.

**P3 — generic agency actor subsumption:** A question whose actual grammatical subject is the generic `the agency` can match a `recruitment agency` or `employment agency` action *only if that exact action family* has a source-backed rule quotation with the generic phrase `your/the/an agency`. This also recognizes modal sibling symbols (`may` query of a `must_not` source action), which is important for permission questions about prohibitions. It does **not** treat modelling/entertainment agencies as synonyms of recruitment agencies, and a role reference only in the question's object or condition does not count.

## Expected behavior on the fixed Step 3C inputs

| Case | Deterministic Step 3D expectation | Explanation |
|---|---|---|
| `dev-281` | `ABSTAIN`, if replay reaches the updated deterministic audit | Source complaint exclusions were left unsupported by the composer; generic grant cannot bypass them |
| `dev-231` | `ABSTAIN` | Same CAR and question; the complaint ground/exclusion remains unresolved; don't force a TP |
| `dev-71` | No new deterministic mismatch | Source-backed compensation eligibility is unaffected |
| `dev-245` | Generic-agency mismatch resolved | Exact source quote says `Your agency`; all other gates still apply, so commitment not promised |
| `dev-136`, `dev-107` | `policy_overlap` remains enabled | Rule-local evidence will be logged but does not certify that the missing source is harmless |
| Four malformed question ambiguity responses | Schema normalization, **unmatched** | No invented question target; no additional LLM fill required for deterministic replay |

A full Z3-backed result needs the local environment with `z3-solver`. The focused synthetic tests in this environment are solver independent; they do not establish an end-to-end score.

## Exact local commands

From the checked-out *Step 3D* repository root, with the validated virtual environment:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3d_local.sh
bash scripts/validate_step3d_local.sh --full
```

Replaying identical **frozen** Step 3C JSON is the next experiment, not another extraction. Use the existing fully initialized `COHORT_EXP` from Step 3C, **not** the results ZIP on its own (the latter lacks `run.json` and local corpus base):

```bash
export COHORT_EXP="$(pwd)/b0plus-step3c-fresh"
export STEP3D_EXP="$(pwd)/b0plus-step3d-frozen-replay"

"$PYTHON" scripts/prepare_step3d_replay.py \
    --old-root "$COHORT_EXP" \
    --new-root "$STEP3D_EXP"

"$PYTHON" bench/b0plus_local_eval.py replay \
    --root "$STEP3D_EXP" --mode both

"$PYTHON" bench/b0plus_local_eval.py report \
    --root "$STEP3D_EXP"

"$PYTHON" bench/compare_b0plus_step3d.py \
    --old "$COHORT_EXP" --new "$STEP3D_EXP"
```

Do not rerun `setup` or `freeze`. The preparation script verifies the old manifest, copies only frozen files into a **new** directory, records original and new runner source hashes in `step3d_lineage.json`, and refuses to overwrite existing destinations. It intentionally rebinds only the runner source hashes in the new run metadata to permit code-version ablation; all frozen file hashes stay identical. The comparison script checks that invariant before emitting `analysis/step3d_paired_transitions.csv`, `analysis/step3d_paired_metrics.json`, and `analysis/step3d_paired_comparison.md`.

**Safety of interpretation:** `classical` is the primary configuration; `normal-case` is a tagged assumptions experiment. A benchmark TP is not necessarily a source-faithful proof. Do not relax the remaining overlap gate or begin the full 285-case extraction until the 14-case replay is independently reviewed for rule/role/exception fidelity.

## Known limitations / follow-up after replay

- Rule-local source **provenance** is not semantic proof that a remote clause is irrelevant; model-independent automatic release certificates still need a checked applicability proof or explicit trusted human review.
- Complaint-scope blocking is conservative: a clearly unrelated complaint subject may still cause abstention. Build source-backed exception applicability before improving coverage.
- Question string normalization preserves diagnostics but cannot recover a correct target. Later refills should emit the documented object schema natively.
- Actor typing still lacks a full nominal subtype lattice. Only the source-local generic agency case is admitted.
- Any extraction-prompt change warrants a separately frozen, fresh CAR/scenario/question cohort; **do not mix** such results with this deterministic fixed-input replay.
