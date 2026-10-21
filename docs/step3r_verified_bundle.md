# Step 3R — verified, self-contained six-report replay

## Why this is a packaging correction

The earlier Step 3R runbook assumed that `~/Downloads/step3j-results.zip`,
`~/Downloads/step3p-semantic-sensitivity.zip`, and an **extracted**
`~/Downloads/step3r-reviewed-packs/reviews` folder existed. The repository ZIP
included none of them; the separately delivered review ZIP instead contained
`reviews/` internally. Those instructions were not executable from the
provided artifacts alone.

## Correct command

After extracting the **corrected full repository ZIP** (`policyproof/`), from
its root run:

```bash
bash scripts/run_step3r_verified.sh
cat b0plus-step3r-verified/review_triage.md
```

The wrapper finds the project root relative to its own location and selects
`.venv/bin/python`, falling back to `python3`. The Python script verifies
archive SHA-256 against `evidence/step3r/MANIFEST.json`, ZIP CRC, exact presence
of all six review JSON packs, Step 3J/Step 3P evidence-hash bindings, quote
provenance, and cross-mode consistency using the actual Step 3Q/3R validators.
Only then does it write results. No Downloads directory, prior step output,
network access, LLM calls, or frozen-artifact regeneration are needed.

The command is idempotent: identical existing output is accepted, but different
results cannot be overwritten accidentally. To use an alternative location:

```bash
bash scripts/run_step3r_verified.sh --output "$(pwd)/my-new-step3r-results"
```

An unexpected missing archive or hash mismatch is a **hard error** with a
specific file name. Do not patch the hashes or manufacture substitute archives.

## Expected output

- `b0plus-step3r-verified/review_triage.md`
- `b0plus-step3r-verified/review_triage.json`
- `b0plus-step3r-verified/review_triage.csv`
- `b0plus-step3r-verified/verified_step3q/*`

Expected diagnostic counts for this **specific six-report bundle**: six
reports, 26 reviewed mode-specific obligations, 13 distinct source anchors,
zero source certifications and zero releases.

This packaging fix makes the **supplied** Step 3R cohort reproducible, not the
full 285-item evaluation. It does not convert reviewer judgments into proofs.
All frozen inputs and production verifier behavior remain unchanged.

## Local validation

```bash
bash scripts/validate_step3r_local.sh
```

This includes self-contained archive integrity and failure-path tests; add
`--full` for the full repository test suite. No test is permitted to promote
source certifications or releases.
