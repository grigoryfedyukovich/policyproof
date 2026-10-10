#!/usr/bin/env bash
# Step 3D focused gate; --full includes the existing complete test suite.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
export PYTHONPATH="${PWD}/backend:${PWD}${PYTHONPATH:+:${PYTHONPATH}}"
"$PYTHON" - <<'PY'
import pydantic, z3
print('Pydantic', pydantic.__version__, 'Z3', z3.get_version_string())
PY
"$PYTHON" -m compileall -q backend/app bench/arc_bench.py scripts/prepare_step3d_replay.py
"$PYTHON" -m pytest -q \
    tests/test_b0plus_step3d.py \
    tests/test_b0plus.py tests/test_b0plus_metadata.py \
    tests/test_b0plus_source_fidelity.py \
    tests/test_car_prompt_schema_contract.py \
    tests/test_arc_bench_gate_controls.py \
    tests/test_sep30_batch_regressions.py
if [[ "${1:-}" == '--full' ]]; then
    "$PYTHON" -m pytest -q
fi
