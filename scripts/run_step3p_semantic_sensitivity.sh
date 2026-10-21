#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 5 ]]; then
  echo "Usage: $0 STEP3J_ZIP STEP3M_REVIEWED_ZIP STEP3N_ZIP STEP3O_ZIP OUTPUT_DIR" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
  -m bench.b0plus_step3p_semantic_sensitivity \
  --evidence "$1" --reviewed "$2" --step3n "$3" --step3o "$4" --output "$5"
