#!/usr/bin/env python3
"""Shared executable document programs using the frozen measurement controller."""

# ruff: noqa: E402
import sys
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[1] / "backend"),
]
from app.translation import source_program_service

from bench.obligation_measurement import main

if __name__ == "__main__":
    raise SystemExit(main(default_protocol=source_program_service.PROTOCOL))
