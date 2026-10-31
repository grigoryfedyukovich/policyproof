"""Source access for tests that inspect ``arc_bench``'s implementation *text*.

``bench/arc_bench.py`` is now a thin entry point; the code it used to contain lives in
``bench/arcbench/*.py``.  Tests that assert on source text (or pluck functions out of the
AST by name) go through these helpers so they keep checking the same code, wherever it lives.

The helpers return the code *as the former single file read*: inside the package, a call to
a function owned by another module is written ``llm_calls._raw_call(...)`` (late-bound on
purpose); here that ``owner.`` prefix is stripped again, using the package manifest, so the
literal strings the tests were written against still match.

Order: package modules first, the entry point last -- so ``src[src.rindex('if __name__ ...'):]``
is the ``__main__`` guard, as it was.  Not a test module (no ``test_`` prefix).
"""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

_DEFAULT_ENTRY = Path(__file__).resolve().parents[1] / "bench" / "arc_bench.py"


def _owners(entry: Path) -> dict[str, str]:
    manifest = entry.parent / "arcbench" / "_manifest.py"
    if not manifest.is_file():
        return {}
    spec = importlib.util.spec_from_file_location("_arcbench_manifest_view", manifest)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return dict(mod.OWNERS)


def arc_bench_files(entry: str | Path | None = None) -> list[Path]:
    """Package modules (sorted; infrastructure ``_*.py`` excluded), then the entry point."""
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    pkg = entry.parent / "arcbench"
    files = sorted(p for p in pkg.glob("*.py") if not p.name.startswith("_")) if pkg.is_dir() else []
    return [*files, entry]


def _unprefix(text: str, owners: dict[str, str]) -> str:
    if not owners:
        return text
    mods = "|".join(sorted(set(owners.values()), key=len, reverse=True))
    rx = re.compile(rf"\b({mods})\.([A-Za-z_]\w*)\b")
    return rx.sub(lambda m: m.group(2) if owners.get(m.group(2)) == m.group(1) else m.group(0), text)


def arc_bench_source(entry: str | Path | None = None) -> str:
    """Concatenated text of the package modules and the entry point (owner prefixes stripped)."""
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    owners = _owners(entry)
    parts = []
    for p in arc_bench_files(entry):
        t = p.read_text(encoding="utf-8")
        parts.append(t if p == entry else _unprefix(t, owners))
    return "\n".join(parts)


def arc_bench_tree(entry: str | Path | None = None) -> ast.Module:
    """One ``ast.Module`` whose body is the concatenated top-level bodies (prefixes stripped)."""
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    owners = _owners(entry)
    body: list[ast.stmt] = []
    for p in arc_bench_files(entry):
        text = p.read_text(encoding="utf-8")
        if p != entry:
            text = _unprefix(text, owners)
        body.extend(ast.parse(text, filename=str(p)).body)
    return ast.Module(body=body, type_ignores=[])
