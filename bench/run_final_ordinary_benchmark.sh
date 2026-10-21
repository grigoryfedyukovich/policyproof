#!/usr/bin/env bash
# Compatibility command. Existing output is never deleted; input bundles are copied.
set -euo pipefail
cd "$(dirname "$0")/.."
exec "${PYTHON:-python3}" bench/run_ordinary_benchmark.py \
  --base "${BASE:?Set BASE to the corpus directory}" \
  --work "${WORK:?Set WORK to the current bundle directory}" \
  --output "${OUT:?Set OUT to a new result directory}"
