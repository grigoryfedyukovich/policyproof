#!/usr/bin/env bash
# Artifact-verified, read-only rule-witness analysis; never changes answer gates.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -lt 1 ]]; then
  echo "Usage: bash scripts/run_step3f_frozen_audit.sh EXPERIMENT_ROOT [--item ITEM ...]" >&2
  exit 2
fi
root="$1"; shift
if [[ -n "${PYTHON:-}" ]]; then py="$PYTHON"
elif [[ -x .venv/bin/python ]]; then py=.venv/bin/python
else py=python3; fi
export PYTHONPATH="$(pwd):$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$py" -m bench.b0plus_step3f_rule_witness --root "$root" --mode both "$@"
