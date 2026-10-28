#!/usr/bin/env python3
"""Typed plan protocol using the common journal/intake/freezing controller."""

# ruff: noqa: E402
import sys
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[1] / "backend"),
]
from app.translation import clause_plan_service

from bench.obligation_measurement import main

if __name__ == "__main__":
    raise SystemExit(main(default_protocol=clause_plan_service.PROTOCOL))
