# Park policy replay

The synthetic park policy uses a season flag and a budget. The single claim asks whether entry follows in low season with a budget of 40. The expected finding is `VALID`.

From the source checkout, verify the JSON files with the installed CLI:

```console
policyproof verify-json examples/park_policy.json examples/valid_claim.json
```

From an extracted synthetic replay bundle, run the digest-checked replay with PolicyProof 0.12.35 installed:

```console
python examples/replay.py
```

The bundle includes its manifest and [license](../LICENSE). The replay prints `valid: VALID`.
