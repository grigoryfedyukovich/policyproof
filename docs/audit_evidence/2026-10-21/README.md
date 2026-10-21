# Audit validation evidence — 2026-10-21

`validation.log` records the complete validation command on CPython 3.12.14,
Pydantic 2.14.0 and Z3 4.16.0. Two optional checks report their missing external inputs.
`synthetic_pipeline_validation.json` records three deliberately constructed cases,
with JSON fills supplied by the script, not by a model. These are tooling checks.

Reproduce from any directory:

```bash
python /absolute/path/to/repo/docs/audit_evidence/2026-10-21/synthetic_pipeline_check.py
```

The script makes a new temporary corpus and experiment, runs the actual
init/emit/advance/freeze/replay/report commands and copied ordinary runner, then
asserts approval, explicit denial and open-information abstention. It does not
read the real ConditionalQA corpus or make model calls. Its historical report
is synthetic mechanics evidence, not an estimate of B0/B0+ performance.

The normal one-command validation is `bash scripts/validate_generality_cleanup.sh`.
