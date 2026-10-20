#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 ]]; then
  echo 'Usage: bash scripts/run_step3k_domain_bridge.sh /path/to/step3j-results.zip [--reviews /path/to/annotations]' >&2
  exit 2
fi
EVIDENCE="$1"; shift
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
OUT="${STEP3K_OUTPUT:-$ROOT/step3k-domain-bridge-results}"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m bench.b0plus_step3k_domain_bridge \
  --evidence "$EVIDENCE" --output "$OUT" "$@"
