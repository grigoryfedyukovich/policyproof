# Step 3R frozen diagnostic inputs (bundled)

These archives are byte-identical copies of the three diagnostic artifacts used
for the original six-report Step 3R triage. `MANIFEST.json` pins their SHA-256.
They are deliberately included so Step 3R reproduction does **not** depend on
files independently present in `~/Downloads` or locally named analysis folders.

- `step3j-results.zip`: six frozen scenario/source/replay-bound dossiers.
- `step3p-semantic-sensitivity.zip`: six corresponding mode reports.
- `policyproof-step3r-six-report-reviewed-evidence.zip`: six reviewed JSON packs.

This small evidence bundle is diagnostic; it does not include an entire external
ConditionalQA source corpus, user secrets, or any executable generated content.
It does not certify semantics, source completeness, or answer releases.

Run from the repository root (or using the absolute path from elsewhere):

```bash
bash scripts/run_step3r_verified.sh
cat b0plus-step3r-verified/review_triage.md
```

To write somewhere else: `bash scripts/run_step3r_verified.sh --output /path/to/empty/dir`.
If the default output already exists with identical content, the run succeeds
without overwriting it. Different content is never overwritten automatically.
