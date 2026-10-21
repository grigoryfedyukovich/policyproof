#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
if [[ $# -ne 4 && $# -ne 5 ]]; then
  echo "Usage: $0 STEP3J_ZIP STEP3M_REVIEWED_ZIP STEP3N_RESULTS_ZIP OUTPUT_DIR [REVIEW_DECISIONS_DIR]" >&2
  exit 2
fi
args=(--evidence "$1" --reviewed "$2" --step3n "$3" --output "$4")
if [[ $# -eq 5 ]]; then args+=(--decisions "$5"); fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
  -m bench.b0plus_step3o_signed_exclusions "${args[@]}"
