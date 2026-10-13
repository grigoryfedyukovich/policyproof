# Step 3E — Artifact-bound replay triage, before more PolicyProof development

**Research position.** Step 3D's deterministic fixed-input replay preserved one positive answer, removed the complaint FP, and also withheld the potentially correct complaint TP. This is a gain in conservative safety, not a coverage recovery. On the 14-item development cohort, the observed transition was `2 TP / 1 FP / 11 abstain` to `1 TP / 0 FP / 13 abstain`; the nominal 100% selective accuracy has denominator **one** and must not be represented as a general accuracy estimate.

**Implemented here:** `bench/b0plus_step3e_audit.py`. This is read-only scientific instrumentation; **no solver rule, answer gate, extraction prompt, or corpus item was modified**. It checks every frozen artifact against its recorded SHA-256, refuses incomplete dual-mode runs, optionally verifies equality with the prior frozen experiment, then emits an item-by-mode audit distinguishing the following:

- Matched, committed solver findings (still require independent source-fidelity checks).
- Matched but conclusive-and-abstained findings, including `policy_overlap` versus generic semantic-audit blockers.
- Non-entailment, which cannot be repaired merely by releasing a gate.
- `INVALID` obtained on an unmatched or protocol-false question. **Such a finding is diagnostic and not a justified NO answer.**
- Input questions whose `ambiguities` list contains strings instead of typed objects, even if Step 3D safely normalizes them at runtime.

The script marks source fidelity as `unreviewed` for every item, never as true. A syntactically valid source quote and a SAT proof are insufficient to certify semantic fidelity or the completeness of distant policy restrictions.

## Execute against the completed Step 3D run

From the repository root, using the current environment:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
export COHORT_EXP="$(pwd)/b0plus-step3c-fresh"
export STEP3D_EXP="$(pwd)/b0plus-step3d-frozen-replay"

"$PYTHON" bench/b0plus_step3e_audit.py \
    --root "$STEP3D_EXP" --previous "$COHORT_EXP"
cat "$STEP3D_EXP/analysis/step3e/summary.md"
```

Outputs: `analysis/step3e/{summary.md,summary.json,triage.csv}`. The optional `--previous` comparison checks that the two runs use exactly the same 98 frozen files. No data or score file is changed.

Run the tests:

```bash
bash scripts/validate_step3e_local.sh
```

The local regression script runs Step 3D and Step 3E synthetic tests plus the B0+ metadata/source-fidelity and prompt-contract checks. Use your earlier full Z3-enabled gate for full qualification.

## How to decide subsequent research changes

1. **Retain the complaint abstention** until action-subject applicability and exceptions can be represented and checked. The two complaint cases share a CAR and target; their different source situations are not sufficient to release one safely.
2. **Do not globally disable `question_matched` or `policy_overlap`.** Those gates protect against incorrect commitments but may also suppress correct answers.
3. Inspect conclusive-but-abstained items against original sources. Candidate obligations and prohibitions need explicit demonstration that missing policy fragments cannot affect this exact action and its applicability. Source quote locality alone is not such a demonstration.
4. Diagnose unmatched questions separately. Corrected ambiguity shape need not create an action target; a `false` placeholder can generate a vacuous `INVALID` for solver diagnostics.
5. Defer the full 285-item LLM extraction until source-backed regression fixtures for the *next semantic change* pass. Classical remains primary. A matching normal-case score does not imply identical assumptions.

This mechanism-oriented analysis avoids tuning on benchmark labels. It is a study aid and artifact audit, **not a new solver-verification result**.
