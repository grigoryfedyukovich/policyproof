"""Terminal output helpers (headers, ok/warn/err lines, wrapped fields)."""

from __future__ import annotations

import sys
import textwrap

from . import constants

# ── terminal helpers ──────────────────────────────────────────────────────────

def _c(text: str, code: str) -> str:
    if not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def header(title: str) -> None:
    print()
    print(_c(constants.SEPARATOR, "90"))
    print(_c(f"  {title}", "1"))
    print(_c(constants.SEPARATOR, "90"))


def subheader(title: str) -> None:
    print(_c(f"\n── {title} ──", "36"))


def ok(msg: str) -> None:
    print(_c(f"  ✓ {msg}", "32"))


def warn(msg: str) -> None:
    print(_c(f"  ⚠ {msg}", "33"))


def err(msg: str) -> None:
    print(_c(f"  ✗ {msg}", "31"))


def field(label: str, value: str, width: int = 16) -> None:
    print(f"  {label:<{width}}: {value}")


def wrap_print(text: str, indent: str = constants.INDENT, width: int = 72) -> None:
    for line in textwrap.wrap(text, width=width - len(indent)):
        print(f"{indent}{line}")
