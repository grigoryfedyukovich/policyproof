#!/usr/bin/env bash
# Solver-backed preflight. No LLM calls and no corpus changes.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
OUT="${OUT:-b0plus-local-validation}"
mkdir -p "$OUT"
export PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
echo "Python: $($PYTHON --version)" | tee "$OUT/environment.txt"
"$PYTHON" - <<'PY' | tee -a "$OUT/environment.txt"
import pydantic, z3
print("Pydantic", pydantic.__version__)
print("Z3", z3.get_version_string())
PY
"$PYTHON" -m compileall -q backend bench
"$PYTHON" -m pytest -q tests/test_b0plus.py tests/test_b0plus_metadata.py \
  tests/test_b0plus_local_eval.py tests/test_restore_refinement_round.py \
  tests/test_car_prompt_schema_contract.py tests/test_relation_encoding_shapes.py \
  tests/test_deontic_encoding.py tests/test_permission_encoding.py \
  tests/test_refusal_polarity.py tests/test_sep30_batch_regressions.py \
  2>&1 | tee "$OUT/targeted-tests.txt"
"$PYTHON" -m pytest -q 2>&1 | tee "$OUT/all-tests.txt"
"$PYTHON" bench/b0plus_fixtures.py 2>&1 | tee "$OUT/fixtures.txt"
echo 'All preflight checks passed.' | tee "$OUT/READY.txt"
