#!/usr/bin/env bash
# Reproduces Step 3R using only archives bundled with the corrected repository.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
"$PYTHON" "$ROOT/scripts/run_step3r_verified.py" "$@"
