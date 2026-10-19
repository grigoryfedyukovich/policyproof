# Step 3I — Boolean premise sufficiency for replay-bound core conditions

## Purpose

Step 3H established stable rule identities and complete rendered-rule parity for
six trace records (three items, two exception modes), but did not show that the
*scenario* suffices to enable those rules. Step 3I performs exactly that
limited check, with a bounded, solver-independent propositional evaluator.

Inputs are **frozen** `scenario.json` files and Step 3G/H-style dossiers
reconstructed from the same frozen files and replay logs. Every output is
content-bound to the older dossier digest and frozen scenario hash. The SHA-256
snapshot verifier is run before analysis.

For each replay rule with assertion antecedent `A`, guard `G` and exceptions
`E_i`, Step 3I checks whether the independently translated scenario premise
`S` entails `A ∧ G ∧ ¬(∨ E_i)`, without treating an unmentioned atom as false.
This is a **propositional sufficiency check**, not source interpretation.

An actual assignment satisfying `S` and falsifying the rule condition is
returned as a countermodel. Inconsistent scenarios, malformed expressions,
non-Boolean operators, and a vocabulary of more than 14 variables do **not**
produce successful entailment. No LLM, Z3 installation, or new JSON fills are
required to run the audit.

## Scope and safeguards

- Re-run effective-CAR preprocessing and rule/listing matching through Step 3G.
- Never trust a stale Step 3H JSON, missing rule, or unknown proof-rule ID.
- Report `scenario_supports_recorded_core` only for trace-consistent dossiers
  where all recorded core-rule enabling conditions are entailed.
- Independently record `scenario_independent_rule` when the enabling condition
  contains no scenario-relevant symbol. **Unconditional enabling does not prove
  correct actor, subject, eligibility, or document-section scope.**
- Exceptions are checked as *absent* only when the premise entails their
  absence; the audit does **not** silently import `normal-case` assumptions.
- Every output has `source_applicability_certified=false` and
  `release_certified=false`. Do not turn status names into answer gates.
- No code uses benchmark gold labels or item-specific release logic.

## Local usage

```bash
export PYTHON="$(pwd)/.venv/bin/python"
export EXP="$(pwd)/b0plus-step3d-frozen-replay"

bash scripts/validate_step3i_local.sh --full

bash scripts/run_step3i_frozen_premise_audit.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245

cat "$EXP/analysis/step3i/premise_support.md"
```

Outputs under `$EXP/analysis/step3i`:

- `core_dossiers.json`, `review_templates/`, `review_frontier.csv`:
  repeat the strict core binding and review preparation.
- `premise_support.json`: condition formulas, referenced scenario/activation
  atoms, Boolean countermodels where found, trace hashes and non-release status.
- `premise_frontier.csv`: compact per-item records for analysis.
- `premise_support.md`: human-readable table.

These files can be packaged without copying the frozen inputs:

```bash
cd "$EXP/analysis"
zip -qr ~/Downloads/step3i-results.zip step3i
unzip -t ~/Downloads/step3i-results.zip
```

## Interpretation and research disposition

The older available frozen smoke snapshot establishes that the encoded
scenario entails the recorded rule-activation conditions for `dev-107`
(unconditional personal-card prohibition), `dev-136` (conditional filing
rule `r-007`), and `dev-245` (unconditional agency refusal prohibition), in
both modes. The older replay bound 4/6 trace records, so those records
cannot substitute for the user's current 6/6 Step 3H result.

This reveals an important separation:

1. **Within-IR activation:** scenario-to-rule antecedent entailment can be
   checked mechanically, as Step 3I does.
2. **Source-level applicability:** did the CAR include the applicable
   beneficiary/agency domain, governing heading and every restriction?
   Step 3I cannot certify this.
3. **Unsupported fragment relevance:** could a verified but unencoded clause
   defeat or qualify the action? Not resolved by a quoted source offset.

Particularly for an unconditional prohibition about an agency, a scenario
that mentions a modelling agency does not prove a recruitment-agency rule
covers the actor unless that source-backed relationship is represented.

The next substantive implementation should model and verify *source-backed
actor/domain membership and restrictive scope*, not broadly waive
`policy_overlap`. Evaluate the resulting fix first on synthetic policies,
then a frozen diagnostic cohort. The full 285-item experiment remains on hold.
