#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
export PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$PYTHON" -m pytest -ra
"$PYTHON" -m ruff check backend/app/llm/frontend_review.py bench/frontend_audit.py \
  tests/test_frontend_review.py tests/test_frontend_pilot.py
"$PYTHON" -m compileall -q backend bench scripts research
bash scripts/run_step3r_verified.sh
bash scripts/run_step3s_branch_challenge.sh
