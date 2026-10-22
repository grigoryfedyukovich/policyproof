#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
export PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$PYTHON" -m pytest -ra
"$PYTHON" -m ruff check backend/app/translation backend/app/policy_builder/condition_scopes.py \
  backend/app/llm/schemas.py backend/app/llm/frontend_review.py backend/app/llm/source_alignment.py \
  bench/frontend_audit.py bench/summarize_bench_logs.py tests/test_condition_scopes.py \
  tests/test_target_resolution.py tests/test_source_alignment.py
"$PYTHON" -m compileall -q backend bench scripts research
bash scripts/run_step3r_verified.sh
bash scripts/run_step3s_branch_challenge.sh
