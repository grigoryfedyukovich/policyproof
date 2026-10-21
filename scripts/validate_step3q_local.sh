#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
cd "$ROOT"
PYTHONPATH="$ROOT/backend:$ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m pytest -q \
  tests/test_b0plus_step3k_domain_bridge.py \
  tests/test_b0plus_step3l_role_scope.py \
  tests/test_b0plus_step3m_annotation_workflow.py \
  tests/test_b0plus_step3n_gap_diagnostics.py \
  tests/test_b0plus_step3o_signed_exclusions.py \
  tests/test_b0plus_step3p_semantic_sensitivity.py \
  tests/test_b0plus_step3q_fragment_review.py
if [[ "${1:-}" == "--full" ]]; then bash scripts/validate_step3p_local.sh --full; fi
