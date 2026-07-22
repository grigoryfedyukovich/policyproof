# PolicyProof — implementation seed

This repository is the first executable vertical slice of the PolicyProof specification.
It implements the trusted logic kernel before adding any LLM integration:

- canonical typed PolicyDSL models;
- deterministic typechecking, canonicalization, hashing, and rendering;
- exact rational arithmetic;
- Z3 compilation with activation literals;
- independent concrete evaluator;
- conservative `VALID`, `INVALID`, `SATISFIABLE_BUT_NOT_ENTAILED`,
  `IMPOSSIBLE_PREMISES`, and `SOLVER_UNKNOWN` verdicts;
- unsat-core evidence and dual witnesses;
- policy linting;
- a FastAPI surface and a runnable park-policy example.

The LLM is intentionally absent from the trust path. Future model adapters may only
produce `TranslationEnvelope` objects, which must pass the same deterministic gates.

## Run

```bash
python -m pip install -e '.[dev]'
pytest
policyproof demo
uvicorn app.main:app --app-dir backend --reload
```

Then open `/docs` for the API. The main executable endpoint is:

```text
POST /api/verifications
```

with a `policy_model` and `claim` in canonical JSON.

## Current boundary

This seed supports quantifier-free Boolean, integer, real, and enum expressions.
Strings, quantifiers, implicit defaults, defeasible priorities, temporal logic, and
unrestricted nonlinear reasoning are not yet part of the accepted production tier.
