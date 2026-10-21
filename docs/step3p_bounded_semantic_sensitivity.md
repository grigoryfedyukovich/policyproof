# Step 3P — bounded, **unapproved** source-semantic sensitivity

## Purpose

Steps 3M–3O established an immutable, source-anchored typed annotation for
`dev-245` and found three interpretive candidates: a positive exclusion marker
that might express an explicit negative domain literal, and two membership
rules that might have non-source-backed non-permanent-engagement guards.
Step 3O properly left all three **unreviewed**, and Step 3N demonstrated that
scenario evidence for the actor/domain prerequisites was still missing.

Step 3P answers a narrower question **without making review decisions**:
*If every possible subset of the identified semantic candidates were applied
hypothetically, would the already recorded scenario facts prove the missing
role goals?* It enumerates all `2^n` subsets (`n <= 7`, at most 128) per
item/mode. It neither fills reviews nor synthesizes missing scenario facts.

## Inputs and immutable binding

1. Frozen Step 3J source-scope evidence (`step3j-results.zip`).
2. Independently reviewed and assembled Step 3M typed source/scenario evidence
   (`step3m-reviewed-results.zip`).
3. Step 3N gap audit (`step3n-gap-diagnostics.zip`).
4. **Unreviewed** Step 3O semantic-candidate results
   (`step3o-signed-exclusions.zip`).

All records must pass existing evidence-chain checks, and each Step 3O record
must still be unreviewed, hash-valid, and consistent with the original Step 3M
annotations. A changed file, approved/edited candidate, wrong item/mode,
nonempty output target, or certified input fails closed. A hypothetical rule
projection must preserve exactly the source scenario facts and typed goals.
The repository's production CAR, replay artifacts, and release decisions are
never modified.

## Reproduce on the six-report cohort

From the updated repository root, with the four archives in `~/Downloads`:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3p_local.sh --full
bash scripts/run_step3p_semantic_sensitivity.sh \
  ~/Downloads/step3j-results.zip \
  ~/Downloads/step3m-reviewed-results.zip \
  ~/Downloads/step3n-gap-diagnostics.zip \
  ~/Downloads/step3o-signed-exclusions.zip \
  "$(pwd)/b0plus-step3p-sensitivity"
cat b0plus-step3p-sensitivity/semantic_sensitivity.md
```

Outputs: `semantic_sensitivity.json` (full bound variants and hypothetical
missing leaves), `semantic_sensitivity.csv` (cohort frontier), and
`semantic_sensitivity.md` (reader-facing result). Run into an empty directory;
do **not** pass previous output as the next input.

## Verified six-report diagnostic result

The existing six-report input leads to 20 hypothesis branches: one baseline
each for four reports without typed role candidates (`dev-107`, `dev-136` in
each mode), and eight combinations per mode for `dev-245`. All 20 projected
annotations are type-checked and source-quote-checked by Step 3L, and none
proves all required role goals. Specifically, the permissive hypothesis still
lacks an independently grounded `looks_for_work_through_agency` fact to use
the modelling route, or both `has_contract_with_agency` and
`works_temporarily_for_hirer` for the contract/temporary-placement route. The
actor-binding proof still requires the latter pair regardless of the two
membership-guard hypotheses. The signed exclusion condition is also not
established by scenario facts.

**Important distinction:** the alternatives in JSON are *hypothetical formal
changes*, not legitimate source interpretations or source-supported scenario
facts. A minimal missing leaf is not evidence that the leaf is true. Exact
source-quote containment and replay consistency do not certify translation
semantics, source completeness, or who the question refers to.

Consequently: **0 source-applicability certifications, 0 releases**. All 26
non-domain source obligations remain outside this module. The 285-item run
remains on hold.

## Next checkpoint

The semantics review itself should be decided through independent examination
of the source passage; separately, only *scenario-text-entailing* participant
facts may be added to a new reviewed annotation. If the source does not
establish those facts, abstention is the correct result, not another schema
revision. Do not automatically migrate any Step 3P hypothesis into Step 3M.
