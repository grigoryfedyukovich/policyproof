#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 ]]; then
  echo 'Usage: bash scripts/run_step3i_frozen_premise_audit.sh EXP [--item dev-N ...]' >&2
  exit 2
fi
EXP="$1"; shift
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" \
  "$PYTHON" -m bench.b0plus_step3i_premise_support --root "$EXP" --mode both "$@"
