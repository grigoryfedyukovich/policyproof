"""Compatibility import for the archived fixed-input branch diagnostic."""
import sys

from research.b0plus import branch_challenge as _implementation

# Preserve the module object so existing callers can patch its evidence paths.
sys.modules[__name__] = _implementation
