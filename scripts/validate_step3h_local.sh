#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -n "${PYTHON:-}" ]]; then py="$PYTHON"
elif [[ -x .venv/bin/python ]]; then py=.venv/bin/python
else py=python3; fi
"$py" -m compileall -q bench/b0plus_step3{f_rule_witness,g_core_review,h_replay_parity}.py tests/test_b0plus_step3h_replay_parity.py
export PYTHONPATH="$(pwd):$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$py" -m pytest -q tests/test_b0plus_step3h_replay_parity.py tests/test_b0plus_step3g_core_review.py tests/test_b0plus_step3f_rule_witness.py tests/test_b0plus_step3e_audit.py tests/test_b0plus_step3d.py
if [[ "${1:-}" == "--full" ]]; then "$py" -m pytest -q tests; fi
