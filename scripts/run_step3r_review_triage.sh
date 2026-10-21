#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 4 ]]; then
  echo "Usage: $0 STEP3J_ZIP STEP3P_ZIP COMPLETED_REVIEWS_DIR OUTPUT_DIR" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
PYTHONPATH="$ROOT:$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
  -m bench.b0plus_step3r_review_triage \
  --step3j "$1" --step3p "$2" --reviews "$3" --output "$4"
