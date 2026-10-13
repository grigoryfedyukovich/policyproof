#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -n "${PYTHON:-}" ]]; then
  py="$PYTHON"
elif [[ -x .venv/bin/python ]]; then
  py=.venv/bin/python
else
  py=python3
fi
"$py" -m compileall -q bench/b0plus_step3e_audit.py tests/test_b0plus_step3e_audit.py
PYTHONPATH="$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}" "$py" -m pytest -q \
  tests/test_b0plus_step3e_audit.py \
  tests/test_b0plus_step3d.py \
  tests/test_b0plus_metadata.py \
  tests/test_b0plus_source_fidelity.py \
  tests/test_services_boolean_combination_guidance.py
