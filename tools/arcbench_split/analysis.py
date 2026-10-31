"""Build the unit table + cross-module reference graph for the arc_bench split."""
from __future__ import annotations

import ast
import gzip
import hashlib
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from plan import OVERRIDES, RANGES  # noqa: E402
from scopes import GlobalRefCollector, Ref  # noqa: E402

import os  # noqa: E402

# The explicit environment override remains useful for a separately reviewed input.
# By default verification uses exact, compressed bytes of the uploaded monolith.
_REFERENCE_PATH = Path(__file__).resolve().parent / "original_arc_bench.py.gz"
PINNED_SOURCE_SHA256 = "df90c13ebf054e70aa7b33953de0aca0220ebdd64c9e0ce24b05ccaf623d5d3a"
SRC_PATH = Path(os.environ["ARCBENCH_ORIGINAL"]) if "ARCBENCH_ORIGINAL" in os.environ else _REFERENCE_PATH


def read_source() -> str:
    if "ARCBENCH_ORIGINAL" in os.environ:
        return Path(os.environ["ARCBENCH_ORIGINAL"]).read_text(encoding="utf-8")
    data = gzip.decompress(_REFERENCE_PATH.read_bytes())
    if hashlib.sha256(data).hexdigest() != PINNED_SOURCE_SHA256:
        raise ValueError("pinned original source SHA-256 mismatch")
    return data.decode("utf-8")


@dataclass
class Unit:
    node: ast.AST
    names: list[str]            # top-level names defined by this unit
    kind: str                   # def | class | var
    start: int                  # first line incl. decorators
    end: int
    slice_start: int            # first line of text owned by this unit (incl. leading comments)
    module: str = ""
    refs: list[Ref] = field(default_factory=list)


def _defined_names(n: ast.AST) -> list[str]:
    if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, ast.Assign):
        out = []
        for t in n.targets:
            for x in ast.walk(t):
                if isinstance(x, ast.Name):
                    out.append(x.id)
        return out
    if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
        return [n.target.id]
    return []


def load_units(src: str | None = None):
    src = src if src is not None else read_source()
    tree = ast.parse(src)
    lines = src.splitlines()
    # top-level imports (name -> import statement text) of the ORIGINAL module
    imported: dict[str, ast.AST] = {}
    for n in tree.body:
        if isinstance(n, ast.Import):
            for a in n.names:
                imported[(a.asname or a.name).split(".")[0]] = n
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                imported[a.asname or a.name] = n

    units: list[Unit] = []
    prev_end = 0
    for n in tree.body:
        start = n.lineno
        if getattr(n, "decorator_list", None):
            start = min([start] + [d.lineno for d in n.decorator_list])
        names = _defined_names(n)
        if names and n.lineno >= 184:
            kind = {"FunctionDef": "def", "ClassDef": "class"}.get(type(n).__name__, "var")
            units.append(Unit(n, names, kind, start, n.end_lineno, prev_end + 1))
        prev_end = n.end_lineno
    return src, lines, tree, units, imported


def assign_modules(units: list[Unit]) -> None:
    bounds = sorted(RANGES)
    for u in units:
        mod = None
        for first, m in bounds:
            if u.start >= first:
                mod = m
            else:
                break
        # overrides (pinned names)
        pinned = {OVERRIDES[nm] for nm in u.names if nm in OVERRIDES}
        if pinned:
            assert len(pinned) == 1, (u.names, pinned)
            mod = pinned.pop()
        u.module = mod


def analyze():
    src, lines, tree, units, imported = load_units()
    assign_modules(units)
    owner: dict[str, str] = {}
    for u in units:
        for nm in u.names:
            if nm in owner and owner[nm] != u.module:
                raise SystemExit(f"name {nm} defined in two modules: {owner[nm]} / {u.module}")
            owner[nm] = u.module
    top_names = set(owner)
    for u in units:
        col = GlobalRefCollector(top_names)
        u.refs = col.collect(u.node)
    return src, lines, tree, units, imported, owner


if __name__ == "__main__":
    src, lines, tree, units, imported, owner = analyze()
    mods = defaultdict(list)
    for u in units:
        mods[u.module].append(u)
    print(f"{len(units)} units -> {len(mods)} modules\n")
    # sizes
    print(f"{'module':<26}{'lines':>7}{'units':>7}")
    sizes = {}
    for m, us in sorted(mods.items(), key=lambda kv: min(u.start for u in kv[1])):
        n = sum(u.end - u.slice_start + 1 for u in us)
        sizes[m] = n
        print(f"{m:<26}{n:>7}{len(us):>7}")
    # edges
    body_edges = defaultdict(lambda: defaultdict(set))
    import_edges = defaultdict(lambda: defaultdict(set))
    for u in units:
        for r in u.refs:
            if r.name in owner and owner[r.name] != u.module:
                tgt = owner[r.name]
                (import_edges if r.import_time else body_edges)[u.module][tgt].add(r.name)
    print("\nIMPORT-TIME edges (must be acyclic):")
    for a, d in sorted(import_edges.items()):
        for b, names in sorted(d.items()):
            print(f"  {a} -> {b}: {sorted(names)}")
    # cycle detect on import-time graph
    def cycles(g):
        seen, stack, out = set(), [], []
        def dfs(x, path):
            if x in path:
                out.append(path[path.index(x):] + [x]); return
            if x in seen: return
            seen.add(x)
            for y in g.get(x, {}):
                dfs(y, path + [x])
        for k in list(g):
            dfs(k, [])
        return out
    print("import-time cycles:", cycles({k: dict(v) for k, v in import_edges.items()}) or "none")
    allg = defaultdict(set)
    for g in (body_edges, import_edges):
        for a, d in g.items():
            for b in d:
                allg[a].add(b)
    print("\nmodule fan-out / fan-in (all edges):")
    fanin = defaultdict(int)
    for a, bs in allg.items():
        for b in bs:
            fanin[b] += 1
    for m in sizes:
        print(f"  {m:<26} out={len(allg.get(m, ())):>2} in={fanin[m]:>2}")
    tot = sum(len(names) for d in body_edges.values() for names in d.values())
    print("\ntotal distinct (module,target,name) body edges:", tot)
    nrefs = sum(1 for u in units for r in u.refs if r.name in owner and owner[r.name] != u.module)
    print("total cross-module Name references to rewrite:", nrefs)
