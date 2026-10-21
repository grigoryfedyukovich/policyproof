# Step 3R — Evidence-bound independent source review and mode consolidation

## Purpose

Step 3Q emitted 26 **unreviewed** non-domain obligations for six reports. The review
stage below supplies independent, conservative interpretations of the quoted
source passages; it does **not** label any answer correct or certify source
completeness. Step 3R groups mode-specific obligations by exact source anchor,
item, kind, original-source digest and replay core. This avoids treating the
same passage in classical and normal-case as two independent semantic findings.

## Candidate review conclusions

- `dev-107`: personal credit-card prohibition is categorical **in its quoted
  passage**. Four other quoted fragments concern penalties, bank transfer
  times, corporate card/debit card fees and alternatives when card payment
  cannot be completed. The reviewer marked these four as apparently irrelevant
  to authorization of *personal credit card* payments, and did not identify a
  qualifier in the bound core clause. This is a *reviewer claim*, not a proof
  of source completeness, or an authorization to clear the overlap gate.
- `dev-136`: the return count depends on the initial dormant/trading interval
  and registration relative to the accounting reference date. The short
  replay-core quotation is not enough to establish source-wide scope.
  Examples and the usual dormant treatment need to be reconciled with the
  governing branch; an undetermined example is marked `unknown`.
- `dev-245`: agency-worker status and the participant relationship are
  potentially governing conditions. The frozen scenario mentions signing up
  with a modelling agency and two jobs, but does not affirmatively establish
  a contract plus temporary hirer placement or every alternative route.

The reviews preserve the distinction among **missing evidence**, **possibly
material context**, and **an analyst finding no qualifier**. No judgment
is a formally checked materiality result.

## Execution

Keep the six reviewed JSON files under `reviews/` in the Step 3R results archive.
From this repository:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3r_local.sh --full
bash scripts/run_step3r_review_triage.sh \
  ~/Downloads/step3j-results.zip \
  ~/Downloads/step3p-semantic-sensitivity.zip \
  ~/Downloads/step3r-reviewed-packs/reviews \
  "$(pwd)/b0plus-step3r-triage"
cat b0plus-step3r-triage/review_triage.md
```

The runner reuses Step 3Q's evidence checks (source hashes, exact excerpts,
review completeness, cross-mode consistency). It also rejects tampered
bindings and any incoming release flag. For full replay reproducibility use
unchanged Step 3J/3P archives from the frozen experiment.

## Guarantees / non-guarantees

The checker counts verified *textual anchors* and reported analyst dispositions.
It does **not** prove the analyst's semantics, derive missing facts, validate
exhaustive source-policy extraction or certify applicability/release. No
production code path imports the research module. In particular, the four
role goals for `dev-245` remain missing, even after reviewing the source.

The full 285-item benchmark remains on hold.
