"""Exceptions raised by the benchmark runner."""

from __future__ import annotations


class BenchConfigError(RuntimeError):
    """Raised for invalid CLI args / missing data, not LLM failures."""


class EmitPending(RuntimeError):
    """Staged offline mode: prompt pack written; LLM response not filled yet.

    The runner stops cleanly so a frontier model (or human) can fill
    ``{phase}.json`` under --work-dir, then the same command is re-run.
    """


class OfflineSecondarySkip(RuntimeError):
    """Offline bundle: skip an LLM audit/repair hop rather than inventing a pass."""


class BenchmarkLeakError(RuntimeError):
    """Raised when held-out gold would be sent to the LLM or learned into vocab."""
