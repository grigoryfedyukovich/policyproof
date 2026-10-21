#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
if [[ $# -lt 1 ]]; then
  echo 'Usage: bash scripts/run_step3l_role_scope.sh step3j-results.zip [--reviews reviewed_inputs/] [--output out/]' >&2
  exit 2
fi
EVIDENCE="$1"; shift
OUT="${STEP3L_OUTPUT:-$ROOT/b0plus-step3l-analysis}"
ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --reviews) [[ $# -ge 2 ]] || exit 2; ARGS+=(--reviews "$2"); shift 2;;
    --output) [[ $# -ge 2 ]] || exit 2; OUT="$2"; shift 2;;
    *) echo "Unsupported option: $1" >&2; exit 2;;
  esac
done
cd "$ROOT"
CMD=("$PYTHON" -m bench.b0plus_step3l_role_scope --evidence "$EVIDENCE" --output "$OUT")
if [[ ${#ARGS[@]} -gt 0 ]]; then
  CMD+=("${ARGS[@]}")
fi
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "${CMD[@]}"
