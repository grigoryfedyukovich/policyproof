"""Process bootstrap: line-buffered stdio, repo paths and ``sys.path`` setup.

Imported first by every other module, so ``app.*`` and the sibling bench scripts
(``refinement_runtime``, ``nl2logic_preprocessor`` ...) are importable.  Also owns the
two imports that depend on that setup: ``RefinementRuntime`` and ``RefinementStopped``.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Line-buffer stdout/stderr when redirected to a file so a hard kill
# (OOM / external wall-clock) mid-Phase-2a still leaves a readable trail
# instead of truncating the last few KB of fully-buffered output.
# Equivalent to running under `python -u` / PYTHONUNBUFFERED=1.
try:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    sys.stderr.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
except Exception:
    pass

# ── path bootstrap ────────────────────────────────────────────────────────────
# This file lives in bench/arcbench/, so the repo root is three levels up
# (the original single-file arc_bench.py sat in bench/ and used two).
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
# Allow importing nl2logic_preprocessor from the same directory as the
# arc_bench.py entry point (bench/) or from artifacts/ during local experiments.
_BENCH_DIR = Path(__file__).resolve().parent.parent
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

# These need the sys.path entries above; other modules use them as bootstrap.<name>.
from refinement_runtime import RefinementRuntime  # noqa: E402, F401
from app.refinement.controller import RefinementStopped  # noqa: E402, F401
