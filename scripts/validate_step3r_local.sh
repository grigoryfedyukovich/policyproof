#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
"$PYTHON" -m compileall -q bench/b0plus_step3r_review_triage.py tests/test_b0plus_step3r_review_triage.py
bash -n scripts/run_step3r_review_triage.sh
PYTHONPATH="$ROOT:$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m pytest -q \
  tests/test_b0plus_step3r_review_triage.py tests/test_b0plus_step3q_fragment_review.py \
  tests/test_b0plus_step3p_semantic_sensitivity.py
if [[ "${1:-}" == '--full' ]]; then
  PYTHONPATH="$ROOT:$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m pytest -q tests
fi
# Also validate the self-contained reproduction inputs and failure paths.
PYTHONPATH="$ROOT:$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m pytest -q tests/test_step3r_verified_bundle.py
