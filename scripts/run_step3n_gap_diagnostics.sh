#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
if [[ $# -ne 3 ]]; then
  echo "Usage: $0 STEP3J_EVIDENCE_ZIP STEP3M_REVIEWED_ZIP OUTPUT_DIR" >&2
  exit 2
fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
  -m bench.b0plus_step3n_gap_diagnostics \
  --evidence "$1" --reviewed "$2" --output "$3"
