# Contributing to PolicyProof

PolicyProof is a **research kernel**. The trust boundary is formal: DSL, typechecker, compiler, verifier, and semantic hashing. Prefer changes that keep that boundary small and testable.

## Setup

```bash
python -m pip install -e '.[dev,llm]'
pytest
ruff check backend bench
ruff format --check backend bench
mypy backend
policyproof demo
```

## What to change carefully

- `backend/app/dsl/`, `compiler/`, `verifier/` — core soundness path
- Finding taxonomy and conservative abstention behavior
- Semantic hashes and PolicyModule wire format (document migrations)

## What belongs in bench, not the kernel

- Dataset-specific prompting for ConditionalQA
- Report HTML layout and experiment logging
- Batch runners and paper metrics CSVs

## Pull requests

1. State the invariant or capability changed.
2. Add or update unit tests under `tests/` for kernel changes.
3. If you touch formalization, note impact on `bench/arc_bench.py` (prefer `--replay-dir` for CI).
4. Do not reintroduce FastAPI, tenancy, OIDC, or product review UIs without an explicit architecture decision.

## Local checks

```bash
pytest tests/ -q
policyproof demo
python -c "from app.verifier.verification import verify_claim; print('ok')"
```
