#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
"$PYTHON" -m pytest -ra
"$PYTHON" -m ruff check backend/app/llm/car_document.py \
  bench/translation_acceptance.py tests/test_translation_acceptance.py
"$PYTHON" -m compileall -q backend bench scripts research
