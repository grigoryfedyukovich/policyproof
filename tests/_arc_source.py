"""Source access for tests that inspect ``arc_bench``'s implementation *text*.

``bench/arc_bench.py`` is now a thin entry point; the code it used to contain lives in
``bench/arcbench/*.py``.  Tests that assert on source text (or pluck functions out of the
AST by name) go through these helpers so they keep checking the same code, wherever it lives.

The helpers return the code *as the former single file read*: inside the package, a call to
a function owned by another module is written ``llm_calls._raw_call(...)`` (late-bound on
purpose); here that ``owner.`` prefix is stripped again, using the package manifest, so the
literal strings the tests were written against still match.

For extracted CLI phases, the explicit RunContext qualifiers are also removed
at their AST source spans.  String literals and comments are never rewritten
by that normalization, so leakage checks still inspect the current source.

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


def _run_fields(entry: Path) -> set[str]:
    context = entry.parent / "arcbench" / "cli_context.py"
    if not context.is_file():
        return set()
    tree = ast.parse(context.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RunContext")
    return {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign)
            and isinstance(n.target, ast.Name)}


def _run_locals(text: str, fields: set[str]) -> str:
    """Remove only explicit context access syntax, leaving literal text intact."""
    if not fields:
        return text
    edits: dict[int, list[tuple[int, int, str]]] = {}
    for node in ast.walk(ast.parse(text)):
        replacement = None
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "ctx" and node.attr in fields):
            replacement = node.attr
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and isinstance(node.func.value, ast.Name) and node.func.value.id == "ctx"
              and node.func.attr == "read_free" and len(node.args) == 1 and not node.keywords
              and isinstance(node.args[0], ast.Constant) and node.args[0].value in fields):
            replacement = node.args[0].value
        if replacement is not None:
            assert node.lineno == node.end_lineno
            edits.setdefault(node.lineno, []).append((node.col_offset, node.end_col_offset, replacement))
    lines = text.splitlines(keepends=True)
    for lineno, changes in edits.items():
        line = lines[lineno - 1].encode("utf-8")
        for start, stop, replacement in sorted(changes, reverse=True):
            line = line[:start] + replacement.encode("utf-8") + line[stop:]
        lines[lineno - 1] = line.decode("utf-8")
    return "".join(lines)


def _source_text(path: Path, entry: Path, owners: dict[str, str], fields: set[str]) -> str:
    text = path.read_text(encoding="utf-8")
    if path == entry:
        return text
    if path.stem.startswith("cli_") and path.stem not in {"cli_context", "cli_args"}:
        text = _run_locals(text, fields)
    return _unprefix(text, owners)


def arc_bench_source(entry: str | Path | None = None) -> str:
    """Concatenated text of the package modules and the entry point (owner prefixes stripped)."""
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    owners = _owners(entry)
    fields = _run_fields(entry)
    parts = []
    for p in arc_bench_files(entry):
        parts.append(_source_text(p, entry, owners, fields))
    return "\n".join(parts)


def arc_bench_main_source(entry: str | Path | None = None) -> str:
    """Read current main/phase source in execution order for source regressions.

    This follows actual call statements and reads the corresponding live
    helper functions.  It never substitutes the pinned pre-refactor source.
    Literal text, comments, and unrecognized main statements remain visible.
    """
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    package = entry.parent / "arcbench"
    path = package / "cli.py" if package.is_dir() else entry
    owners, fields = _owners(entry), _run_fields(entry)
    source = _source_text(path, entry, owners, fields)
    definitions = [n for n in ast.parse(source).body
                   if isinstance(n, ast.FunctionDef) and n.name == "main"]
    if len(definitions) != 1:
        raise ValueError("source inspection requires one main definition")
    main = definitions[0]
    lines = source.splitlines(keepends=True)
    previous = main.lineno - 1
    parts = []
    for statement in main.body:
        if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
            continue
        call = statement.value
        if not (isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                and call.func.value.id.startswith("cli_") and len(call.args) == 1
                and isinstance(call.args[0], ast.Name) and call.args[0].id == "ctx"
                and not call.keywords):
            continue
        helper = package / f"{call.func.value.id}.py"
        helper_source = _source_text(helper, entry, owners, fields)
        functions = [n for n in ast.parse(helper_source).body
                     if isinstance(n, ast.FunctionDef) and n.name == call.func.attr]
        if len(functions) != 1:
            raise ValueError(f"source inspection requires one helper: {call.func.attr}")
        function = functions[0]
        parts.extend(lines[previous:statement.lineno - 1])
        parts.extend(helper_source.splitlines(keepends=True)[function.lineno:function.end_lineno])
        previous = statement.end_lineno
    parts.extend(lines[previous:main.end_lineno])
    return "".join(parts)


def arc_bench_tree(entry: str | Path | None = None) -> ast.Module:
    """One ``ast.Module`` whose body is the concatenated top-level bodies (prefixes stripped)."""
    entry = Path(entry) if entry is not None else _DEFAULT_ENTRY
    owners = _owners(entry)
    fields = _run_fields(entry)
    body: list[ast.stmt] = []
    for p in arc_bench_files(entry):
        text = _source_text(p, entry, owners, fields)
        body.extend(ast.parse(text, filename=str(p)).body)
    return ast.Module(body=body, type_ignores=[])
