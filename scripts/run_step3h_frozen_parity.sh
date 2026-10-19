#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -lt 1 ]]; then
  echo "usage: $0 <frozen-experiment-root> [--item dev-N ...]" >&2
  exit 2
fi
root="$1"; shift
if [[ -n "${PYTHON:-}" ]]; then py="$PYTHON"
elif [[ -x .venv/bin/python ]]; then py=.venv/bin/python
else py=python3; fi
export PYTHONPATH="$(pwd):$(pwd)/backend${PYTHONPATH:+:$PYTHONPATH}"
"$py" bench/b0plus_step3h_replay_parity.py --root "$root" --mode both "$@"
