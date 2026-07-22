# PolicyProof local synthetic corpus 0.1

This directory contains deterministic, synthetic translator fixtures. It is designed for
schema, intake, semantic-alignment, solver, mock-provider, and regression testing. It is
**not** empirical evidence of natural-language accuracy and must not be mixed with held-out
human evaluation data.

- Policies: 6
- User queries: 6000
- Stored translator outputs: 18000
- Translators per query: 3
- Generator: `policyproof-0.3.1`
- Seed: `20260719`

Use `policyproof verify-corpus <this-directory>` to verify every shard hash and record count.
See `docs/synthetic_corpus_spec.md` for the data contract and use restrictions.
