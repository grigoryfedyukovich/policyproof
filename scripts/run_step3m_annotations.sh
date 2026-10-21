#!/usr/bin/env bash
# Safe on macOS Bash 3.2: no unbound empty-array expansion.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
if [[ $# -lt 3 ]]; then
  echo "Usage: bash scripts/run_step3m_annotations.sh {emit-source|emit-scenario|assemble} STEP3J_ZIP WORK_DIR [ASSEMBLED_OUTPUT]" >&2
  exit 2
fi
PHASE="$1"; EVIDENCE="$2"; OUT="$3"
cd "$ROOT"
case "$PHASE" in
  emit-source|emit-scenario)
    if [[ $# -ne 3 ]]; then echo 'unexpected arguments' >&2; exit 2; fi
    PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
      -m bench.b0plus_step3m_annotation_workflow "$PHASE" --evidence "$EVIDENCE" --root "$OUT"
    ;;
  assemble)
    if [[ $# -ne 4 ]]; then echo 'assemble requires ASSEMBLED_OUTPUT' >&2; exit 2; fi
    PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" \
      -m bench.b0plus_step3m_annotation_workflow assemble \
      --evidence "$EVIDENCE" --root "$OUT" --output "$4"
    ;;
  *) echo "Unknown phase: $PHASE" >&2; exit 2;;
esac
