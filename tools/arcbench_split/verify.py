"""Prove the split lost nothing: every original top-level definition must be AST-identical
to its new counterpart after reversing the (listed) mechanical rewrites.

Reversed rewrites:
  R1  ``<module>.<name>``  (late-bound cross-module reference)      -> ``<name>``
  R2  ``bootstrap._BENCH_DIR`` / ``Path(__file__).resolve().parent`` -> ``_BENCH_DIR``
  R3  ``global <state names>`` declarations (state moved to state.py) -> removed
  R4  ``parser = cli_args.build_parser()``                          -> inlined build_parser() body
  R5  Checked CLI phase helpers / RunContext bindings              -> inlined original main locals
Anything else that differs is reported as a failure.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from analysis import analyze  # noqa: E402
from verify_contract import check_contract, read_manifest  # noqa: E402
from generate import PKG, build_chunks, header_for, is_file_parent  # noqa: E402

# The index is data: parse literals so verification cannot silently execute it.
_manifest_values = read_manifest(PKG)
OWNERS = _manifest_values["OWNERS"]
MODULES = set(_manifest_values["MODULE_ORDER"]) | {"cli_args"}
STATE = {n for n, m in OWNERS.items() if m == "state"}


class NormNew(ast.NodeTransformer):
    def visit_Attribute(self, node):
        self.generic_visit(node)
        v = node.value
        if isinstance(v, ast.Name) and v.id in MODULES and OWNERS.get(node.attr) == v.id:
            return ast.copy_location(ast.Name(id=node.attr, ctx=node.ctx), node)
        return node


class NormOrig(ast.NodeTransformer):
    def visit_Attribute(self, node):
        if is_file_parent(node):                       # R2
            return ast.copy_location(ast.Name(id="_BENCH_DIR", ctx=ast.Load()), node)
        self.generic_visit(node)
        return node

    def visit_Global(self, node):                       # R3
        keep = [n for n in node.names if n not in STATE]
        if not keep:
            return None
        node.names = keep
        return node


def dump(n):
    return ast.dump(n, annotate_fields=True, include_attributes=False)


def top_defs(path: Path) -> dict[tuple, ast.AST]:
    t = ast.parse(path.read_text())
    out = {}
    for n in t.body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            out[(n.name,)] = n
        elif isinstance(n, ast.Assign):
            names = tuple(x.id for tg in n.targets for x in ast.walk(tg) if isinstance(x, ast.Name))
            out[names] = n
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            out[(n.target.id,)] = n
    return out



# --------------------------------------------------------------------------------------
# Non-definition top-level statements (the blind spot that once hid the __main__ guard)
# --------------------------------------------------------------------------------------
EXPECTED_NON_UNIT = {          # (type, first line) -> where it went
    ("Expr", 1): "shim docstring",
    ("If", 170): "per-module TYPE_CHECKING import",
    ("Try", 177): "bootstrap.py (stdio line buffering)",
    ("If", 186): "bootstrap.py (sys.path backend)",
    ("If", 191): "bootstrap.py (sys.path bench)",
    ("ImportFrom", 194): "per-module import (RefinementRuntime)",
    ("ImportFrom", 195): "per-module import (RefinementStopped)",
    ("If", 19332): "shim __main__ guard (verified below)",
}


def check_non_unit(tree, units) -> list[str]:
    problems = []
    unit_ids = {id(u.node) for u in units}
    for n in tree.body:
        if id(n) in unit_ids or isinstance(n, (ast.Import, ast.ImportFrom)) and n.lineno < 170:
            continue
        key = (type(n).__name__, n.lineno)
        if key not in EXPECTED_NON_UNIT:
            problems.append(f"UNACCOUNTED top-level statement {key}")
    return problems


def check_guard(tree) -> list[str]:
    shim = ast.parse((PKG.parent / "arc_bench.py").read_text())
    new = next(n for n in shim.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
    old = next(n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
    alias = {"main", "EmitPending", "BenchConfigError", "BenchmarkLeakError"}
    new.body = [st for st in new.body if not (isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name)
                                              and st.targets[0].id in alias and isinstance(st.value, ast.Attribute))]
    return [] if dump(new) == dump(old) else ["__main__ guard differs from original"]


def main() -> int:
    src, lines, tree, units, imported, owner = analyze()
    new_defs: dict[str, dict[tuple, ast.AST]] = {m.stem: top_defs(m) for m in PKG.glob("*.py")}
    # name -> (module, node)
    index: dict[str, tuple[str, ast.AST]] = {}
    dup = []
    for mod, d in new_defs.items():
        if mod in ("_manifest", "_instance"):
            continue
        for names, node in d.items():
            for nm in names:
                if nm in index:
                    dup.append(nm)
                index[nm] = (mod, node)
    print(f"original units: {len(units)}   generated top-level defs: {len(index)}")
    if dup:
        print("DUPLICATE definitions:", dup)

    fails = []
    inlined_main = None
    phase_modules = ()
    if (PKG / "cli_context.py").exists():
        from split_cli import MODULE_DOCS, inline_verified_main
        _, _, _, _, original_imports, original_owner, chunks = build_chunks()
        cli_chunks = [chunk for chunk in chunks if chunk.module == "cli"]
        assert len(cli_chunks) == 1
        original_owner = {**original_owner, "build_parser": "cli_args"}
        unsplit_cli = (header_for("cli", cli_chunks, original_imports, original_owner)
                       + "\n\n" + "\n".join(cli_chunks[0].lines) + "\n")
        try:
            inlined_main = inline_verified_main(PKG, unsplit_cli)
            phase_modules = tuple(MODULE_DOCS)
        except (ValueError, AssertionError, OSError, SyntaxError) as exc:
            fails.append(("<CLI phases>", str(exc)))
    fails.extend(("<contract>", message) for message in check_contract(
        tree, units, owner, PKG, extra_modules=phase_modules))
    if dup:
        fails.append(("<contract>", f"duplicate definitions: {dup}"))
    checked = 0
    skip = {"_REPO_ROOT", "_BACKEND", "_BENCH_DIR"}        # hand-written bootstrap (checked separately)
    bp_node = index["build_parser"][1]
    for u in units:
        nm = u.names[0]
        if set(u.names) <= skip:
            continue
        if nm not in index:
            fails.append((nm, "MISSING in new package"))
            continue
        mod, new_node = index[nm]
        if mod != u.module and not (nm == "build_parser"):
            fails.append((nm, f"in {mod}, plan says {u.module}"))
        if nm == "main" and inlined_main is not None:
            new_node = inlined_main
        o = NormOrig().visit(ast.parse(ast.unparse(u.node)).body[0])
        n = NormNew().visit(ast.parse(ast.unparse(new_node)).body[0])
        if nm == "main":
            # R4: inline build_parser() body (minus docstring and `return parser`)
            bp = NormNew().visit(ast.parse(ast.unparse(bp_node)).body[0])
            block = bp.body[1:-1]
            assert isinstance(bp.body[-1], ast.Return)
            new_body = []
            for st in n.body:
                if (isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name)
                        and st.targets[0].id == "parser" and isinstance(st.value, ast.Call)
                        and ast.unparse(st.value) == "build_parser()"):
                    new_body.extend(block)
                else:
                    new_body.append(st)
            n.body = new_body
        checked += 1
        if dump(o) != dump(n):
            fails.append((nm, "AST differs after reversing rewrites"))
    print(f"definitions compared: {checked}")

    # every original name must be owned by exactly one module in the manifest
    missing_owner = [n for n in owner if n not in OWNERS]
    print("names missing from OWNERS manifest:", missing_owner or "none")
    if missing_owner:
        fails.append(("<contract>", f"missing owners: {missing_owner}"))
    extra = sorted(set(OWNERS) - set(owner))
    print("names added by refactor:", extra)

    for msg in check_non_unit(tree, units) + check_guard(tree):
        fails.append(("<top-level>", msg))
    print("top-level/bootstrap/ownership/signature contracts checked")
    if fails:
        print(f"\nFAILURES ({len(fails)}):")
        for f in fails[:40]:
            print("  ", f)
        return 1
    print("\nPASS: moved definitions AST-identical modulo documented rewrites; structural contracts pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
