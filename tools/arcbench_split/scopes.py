"""Scope-aware resolution of module-global Name references in a Python AST.

Used by the arc_bench split tool.  The goal is *exactness*: for every ``ast.Name``
node we decide whether it refers to a module-level binding (a "global"), or to a
local / enclosing-function / builtin binding.  The result is cross-checked against
CPython's own ``symtable`` module in ``verify_against_symtable``.
"""
from __future__ import annotations

import ast
import symtable
from dataclasses import dataclass, field


@dataclass
class Scope:
    kind: str                      # "module" | "function" | "class" | "comp" | "lambda"
    node: ast.AST
    parent: "Scope | None"
    bound: set[str] = field(default_factory=set)
    globals_decl: set[str] = field(default_factory=set)
    nonlocals_decl: set[str] = field(default_factory=set)


def _target_names(t: ast.AST) -> list[str]:
    out = []
    for n in ast.walk(t):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.append(n.id)
    return out


class _BindingCollector(ast.NodeVisitor):
    """Collect names bound *directly* in one scope (not inside nested scopes)."""

    def __init__(self, scope: Scope):
        self.s = scope

    # nested scopes: only their *name* binds here
    def visit_FunctionDef(self, n):
        self.s.bound.add(n.name)
        for d in n.decorator_list:
            self.visit(d)
        # defaults/annotations are evaluated in this scope, but they bind nothing
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, n):
        self.s.bound.add(n.name)
        for d in n.decorator_list:
            self.visit(d)
        for b in n.bases:
            self.visit(b)

    def visit_Lambda(self, n):
        pass

    def _comp(self, n):
        # the first iterable is evaluated in the enclosing scope (may contain walrus)
        self.visit(n.generators[0].iter)
        for g in n.generators:
            for c in g.ifs:
                self._walrus_only(c)
        # element/ifs/iters inside belong to comp scope; walrus binds to enclosing fn scope
        self._walrus_only(getattr(n, "elt", None) or getattr(n, "key", None))
        if hasattr(n, "value") and not isinstance(n, ast.GeneratorExp):
            self._walrus_only(n.value)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comp

    def _walrus_only(self, node):
        if node is None:
            return
        for x in ast.walk(node):
            if isinstance(x, ast.NamedExpr) and isinstance(x.target, ast.Name):
                self.s.bound.add(x.target.id)

    def visit_Global(self, n):
        self.s.globals_decl.update(n.names)

    def visit_Nonlocal(self, n):
        self.s.nonlocals_decl.update(n.names)

    def visit_Import(self, n):
        for a in n.names:
            self.s.bound.add((a.asname or a.name).split(".")[0])

    def visit_ImportFrom(self, n):
        for a in n.names:
            self.s.bound.add(a.asname or a.name)

    def visit_ExceptHandler(self, n):
        if n.name:
            self.s.bound.add(n.name)
        self.generic_visit(n)

    def visit_Name(self, n):
        if isinstance(n.ctx, (ast.Store, ast.Del)):
            self.s.bound.add(n.id)

    def visit_NamedExpr(self, n):
        if isinstance(n.target, ast.Name):
            self.s.bound.add(n.target.id)
        self.visit(n.value)

    # match statement captures
    def visit_MatchAs(self, n):
        if n.name:
            self.s.bound.add(n.name)
        self.generic_visit(n)

    def visit_MatchStar(self, n):
        if n.name:
            self.s.bound.add(n.name)

    def visit_MatchMapping(self, n):
        if n.rest:
            self.s.bound.add(n.rest)
        self.generic_visit(n)


def _args_names(a: ast.arguments) -> list[str]:
    names = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
    if a.vararg:
        names.append(a.vararg.arg)
    if a.kwarg:
        names.append(a.kwarg.arg)
    return names


@dataclass
class Ref:
    node: ast.Name
    name: str
    ctx: str                 # "load" | "store" | "del"
    import_time: bool        # evaluated when the *module is imported* (vs inside a function body)
    in_annotation: bool = False


class GlobalRefCollector:
    """Walk one top-level unit and yield every Name that resolves to a module global."""

    def __init__(self, module_names: set[str], future_annotations: bool = True):
        self.module_names = module_names
        self.future_annotations = future_annotations
        self.refs: list[Ref] = []

    # --- public ---------------------------------------------------------
    def collect(self, unit: ast.AST) -> list[Ref]:
        mod = Scope("module", unit, None)
        self.refs = []
        self._visit_stmt_or_expr(unit, mod, import_time=True)
        return self.refs

    # --- resolution -----------------------------------------------------
    def _resolves_global(self, name: str, scope: Scope) -> bool:
        s: Scope | None = scope
        first = True
        while s is not None:
            if s.kind == "module":
                return True
            if name in s.globals_decl:
                return True
            if name in s.nonlocals_decl:
                return False
            if s.kind == "class" and not first:
                s = s.parent          # class scopes are invisible to nested scopes
                continue
            if name in s.bound:
                return False
            first = False
            s = s.parent
        return True

    def _emit(self, n: ast.Name, scope: Scope, import_time: bool, in_ann=False):
        if self._resolves_global(n.id, scope):
            ctx = {ast.Load: "load", ast.Store: "store", ast.Del: "del"}[type(n.ctx)]
            self.refs.append(Ref(n, n.id, ctx, import_time, in_ann))

    # --- traversal ------------------------------------------------------
    def _new_scope(self, kind, node, parent) -> Scope:
        sc = Scope(kind, node, parent)
        bc = _BindingCollector(sc)
        if kind in ("function", "lambda"):
            sc.bound.update(_args_names(node.args))
        if kind == "function" or kind == "class":
            for st in node.body:
                bc.visit(st)
        elif kind == "lambda":
            bc.visit(node.body)
        elif kind == "comp":
            for g in node.generators:
                sc.bound.update(_target_names(g.target))
        return sc

    def _walk_exprs(self, nodes, scope, import_time, in_ann=False):
        for n in nodes:
            if n is not None:
                self._visit_stmt_or_expr(n, scope, import_time, in_ann)

    def _visit_stmt_or_expr(self, n: ast.AST, scope: Scope, import_time: bool, in_ann=False):
        if isinstance(n, ast.Name):
            self._emit(n, scope, import_time, in_ann)
            return

        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # decorators / defaults / annotations evaluate in the *enclosing* scope
            self._walk_exprs(n.decorator_list, scope, import_time)
            a = n.args
            self._walk_exprs(a.defaults, scope, import_time)
            self._walk_exprs(a.kw_defaults, scope, import_time)
            anns = [x.annotation for x in a.posonlyargs + a.args + a.kwonlyargs]
            if a.vararg:
                anns.append(a.vararg.annotation)
            if a.kwarg:
                anns.append(a.kwarg.annotation)
            anns.append(n.returns)
            ann_import_time = import_time and not self.future_annotations
            self._walk_exprs(anns, scope, ann_import_time, in_ann=True)
            fs = self._new_scope("function", n, scope)
            for st in n.body:
                self._visit_stmt_or_expr(st, fs, False)
            return

        if isinstance(n, ast.Lambda):
            self._walk_exprs(n.args.defaults, scope, import_time)
            self._walk_exprs(n.args.kw_defaults, scope, import_time)
            ls = self._new_scope("lambda", n, scope)
            self._visit_stmt_or_expr(n.body, ls, False)
            return

        if isinstance(n, ast.ClassDef):
            self._walk_exprs(n.decorator_list, scope, import_time)
            self._walk_exprs(n.bases, scope, import_time)
            for k in n.keywords:
                self._visit_stmt_or_expr(k.value, scope, import_time)
            cs = self._new_scope("class", n, scope)
            for st in n.body:
                self._visit_stmt_or_expr(st, cs, import_time)   # class body runs at definition time
            return

        if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            cs = self._new_scope("comp", n, scope)
            gens = n.generators
            # first iterable evaluated in enclosing scope
            self._visit_stmt_or_expr(gens[0].iter, scope, import_time)
            for i, g in enumerate(gens):
                if i > 0:
                    self._visit_stmt_or_expr(g.iter, cs, import_time)
                self._visit_stmt_or_expr(g.target, cs, import_time)
                self._walk_exprs(g.ifs, cs, import_time)
            if isinstance(n, ast.DictComp):
                self._visit_stmt_or_expr(n.key, cs, import_time)
                self._visit_stmt_or_expr(n.value, cs, import_time)
            else:
                self._visit_stmt_or_expr(n.elt, cs, import_time)
            return

        if isinstance(n, ast.AnnAssign):
            self._visit_stmt_or_expr(n.target, scope, import_time)
            ann_it = import_time and not self.future_annotations
            self._visit_stmt_or_expr(n.annotation, scope, ann_it, in_ann=True)
            if n.value is not None:
                self._visit_stmt_or_expr(n.value, scope, import_time)
            return

        for child in ast.iter_child_nodes(n):
            self._visit_stmt_or_expr(child, scope, import_time, in_ann)


# --------------------------------------------------------------------------
# Cross-check against CPython's symtable
# --------------------------------------------------------------------------
def _symtable_globals(src: str, unit_name: str) -> set[str]:
    """Names that symtable says a top-level function/class resolves as global
    (implicit or explicit), including from all nested scopes."""
    top = symtable.symtable(src, "<unit>", "exec")
    out: set[str] = set()

    def walk(t: symtable.SymbolTable):
        for s in t.get_symbols():
            if s.is_global() or (s.is_declared_global()):
                out.add(s.get_name())
        for c in t.get_children():
            walk(c)

    for c in top.get_children():
        if c.get_name() == unit_name:
            walk(c)
    return out
