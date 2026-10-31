"""Shared CLI/default constants."""

from __future__ import annotations

# ── constants ─────────────────────────────────────────────────────────────────
SEPARATOR = "─" * 72
DEFAULT_BASE = "./ConditionalQA-master/v1_0"
# A source document must be evaluated in full.  This is a safety ceiling, not
# a retrieval budget: a document above it causes an abstention/configuration
# error rather than silently dropping its tail.
MAX_CHARS_DEFAULT = 1_000_000
INDENT = "  "
DEFAULT_TRACE_DIR = "./bench/traces"
