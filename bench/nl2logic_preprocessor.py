"""
Compatibility shim — this module moved to app.policy_builder.discourse.

It now lives under backend/app so both bench/ and the production
formalization path can share one implementation instead of maintaining
two copies that can silently drift apart (see relation_rules.py's
promotion for the same reason). This file re-exports the same names
so existing imports (`from nl2logic_preprocessor import ...`) and the
`python bench/nl2logic_preprocessor.py <input.txt>` CLI keep working
unchanged.

Prefer importing app.policy_builder.discourse directly in new code.
"""

from __future__ import annotations

from app.policy_builder.discourse import (  # noqa: F401
    Node,
    analyse,
    demo,
    normalise,
    process_text,
    reconstruct,
    split_sentences,
    trees_to_llm_jobs,
)

if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "input.txt"
    try:
        raw = open(path, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        sys.exit(f"Input file not found: {path!r}\nUsage: python {sys.argv[0]} <input.txt>")
    demo(raw, max_sentences=15)
