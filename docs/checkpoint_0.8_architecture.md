# Checkpoint 0.8 architecture

```text
Synthetic or external source corpus
  -> BenchmarkCaseRef (policy/query hash + immutable split)
  -> Annotation A + Annotation B
       -> consensus
       -> disagreement -> adjudicator decision
  -> content-addressed benchmark package
       -> source-manifest verification
       -> split leakage analysis
       -> resolved hidden-test labels

Hidden test case
  -> translator A / B / C structured-provider calls
  -> policy-hash and translator-ID intake validation
  -> canonical claim fingerprints
  -> semantic alignment + solver verification
  -> repeat ensemble N times
  -> stability, exact finding, false-positive, latency, usage metrics
  -> content-addressed certification artifact
```

## Trust boundaries

- Generated fixture annotations never masquerade as human judgments.
- Benchmark labels are resolved only by distinct-annotator consensus or explicit adjudication.
- Exact query duplicates cannot cross splits.
- Provider output is re-parsed through the same hash-bound intake used in production.
- Certification artifacts include raw evidence and verify their own canonical hash.
- Local replay is clearly separated from live-provider certification.
