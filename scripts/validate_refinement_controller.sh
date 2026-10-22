#!/usr/bin/env bash
# Whole suite, controller lint/compile, and bundled historical integrity checks.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
export PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$PYTHON" -m pytest -ra
"$PYTHON" -m ruff check backend/app/refinement bench/refinement_runtime.py \
  tests/test_refinement_planner.py tests/test_refinement_controller.py \
  tests/test_refinement_runtime.py tests/test_refinement_workflow.py
"$PYTHON" -m compileall -q backend bench scripts research
bash scripts/run_step3r_verified.sh
bash scripts/run_step3s_branch_challenge.sh
