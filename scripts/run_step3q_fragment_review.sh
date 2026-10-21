#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 3 && $# -ne 4 ]]; then
  echo "Usage: $0 STEP3J_ZIP STEP3P_ZIP OUTPUT_DIR [REVIEW_DIR]" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
if [[ $# -eq 4 ]]; then
  PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
    -m bench.b0plus_step3q_fragment_review \
    --evidence "$1" --step3p "$2" --output "$3" --reviews "$4"
else
  PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
    -m bench.b0plus_step3q_fragment_review \
    --evidence "$1" --step3p "$2" --output "$3"
fi
