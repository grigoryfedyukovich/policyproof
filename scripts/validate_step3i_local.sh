#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" \
  "$PYTHON" -m pytest -q \
  tests/test_b0plus_step3f_rule_witness.py \
  tests/test_b0plus_step3g_core_review.py \
  tests/test_b0plus_step3h_replay_parity.py \
  tests/test_b0plus_step3i_premise_support.py
if [[ "${1:-}" == "--full" ]]; then
  bash scripts/validate_step3h_local.sh --full
fi
