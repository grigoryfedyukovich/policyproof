#!/usr/bin/env bash
# No model calls or corpus required. Full semantics suite plus archived replay.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
export PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$PYTHON" -m pytest -ra
"$PYTHON" -m compileall -q backend bench scripts research
"$PYTHON" -m ruff check bench/make_heldout_split.py bench/restore_refinement_round.py \
  bench/summarize_bench_logs.py bench/run_ordinary_benchmark.py bench/b0plus_local_eval.py \
  bench/b0plus_api.py bench/b0plus_fixtures.py backend/app/policy_builder/b0plus.py \
  backend/app/llm/services.py research tests/test_generality_cleanup.py scripts/prepare_step3d_replay.py
"$PYTHON" bench/b0plus_fixtures.py
bash scripts/run_step3r_verified.sh
bash scripts/run_step3s_branch_challenge.sh
