# PolicyLogicBench pilot v0.1

`manifest.json` is a deterministic, content-addressed selection from `evals/corpus/v0.1`.
`report.json` is the checkpoint 0.7 replay result.

Regenerate and run:

```bash
policyproof generate-pilot-benchmark \
  evals/corpus/v0.1 evals/pilot/v0.1/manifest.json \
  --single-per-domain-finding 20 --multi-per-domain 20 --overwrite
policyproof run-pilot-benchmark \
  evals/corpus/v0.1 evals/pilot/v0.1/manifest.json
```

These fixtures support deterministic regression only; they do not measure live-model accuracy.
