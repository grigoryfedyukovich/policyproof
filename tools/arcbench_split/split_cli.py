"""Mechanically extract the runner's sequential phases, with reversible locals.

This is a migration aid, not runtime metaprogramming.  The emitted package uses
ordinary Python functions and an explicitly declared run context.  Every
original statement stays in order; only names shared by phases move to context
attributes.  ``verify.py`` validates the scaffolding and inlines these phases
before comparing the complete original ``main`` AST.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import symtable
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from scopes import GlobalRefCollector


@dataclass(frozen=True)
class Phase:
    name: str
    module: str
    start: int
    stop: int
    doc: str


# Boundaries refer to complete top-level statements in the parser-extracted
# main.  No try/with/loop/conditional block is cut across helpers.
PHASES = (
    Phase("configure_run", "cli_setup", 0, 25, "Parse options, select offline modes, and load runtime dependencies."),
    Phase("load_item", "cli_setup", 25, 45, "Load and display the selected item without exposing gold to models."),
    Phase("configure_provider", "cli_setup", 45, 57, "Select the provider, open tracing, and reset per-item accounting."),
    Phase("prepare_source", "cli_policy", 57, 76, "Resolve complete source evidence and construct its normalized document."),
    Phase("dispatch_bundle", "cli_policy", 76, 85, "Apply the isolated bundle operation and prepare offline consumption."),
    Phase("formalize_policy", "cli_policy", 85, 116, "Formalize and validate policy rules, declarations, and outcome candidates."),
    Phase("encode_scenario", "cli_translation", 116, 137, "Translate scenario facts and preserve structural diagnostics."),
    Phase("encode_question", "cli_translation", 137, 188, "Translate and audit the question, then build the verifier claim."),
    Phase("verify_theory", "cli_verification", 188, 210, "Run the primary solver check and collect actionable SAT diagnostics."),
    Phase("inspect_frontier", "cli_diagnostics", 210, 215, "Collect the optional frontier and grounding review diagnostics."),
    Phase("check_support", "cli_verification", 215, 220, "Run confirmatory support checks and the existing heuristic branch."),
    Phase("assess_translation", "cli_assessment", 220, 240, "Collect scoring inputs, robustness results, and translation blockers."),
    Phase("collect_reviews", "cli_assessment", 240, 259, "Load current policy-materiality, proof-trust, and target reviews."),
    Phase("compute_gates", "cli_assessment", 259, 273, "Apply the configured answer gates and record their diagnostics."),
    Phase("write_review_reports", "cli_review_reports", 273, 277, "Write the existing materiality, trust, fidelity, and core reports."),
    Phase("emit_refinement", "cli_refinement", 277, 281, "Route refinement emissions and record a terminal controller outcome."),
    Phase("report_result", "cli_report", 281, 291, "Print the verdict and scoring, then write the existing run reports."),
)


MODULE_DOCS = {
    "cli_context": "Explicit state shared by the sequential benchmark runner phases.",
    "cli_setup": "CLI configuration, item loading, and provider setup.",
    "cli_policy": "Source preparation, bundle dispatch, and policy formalization.",
    "cli_translation": "Scenario and question translation with their original acceptance gates.",
    "cli_verification": "Primary theory verification and confirmatory support checks.",
    "cli_diagnostics": "Optional frontier, action-identity, and scenario-grounding diagnostics.",
    "cli_assessment": "Translation assessment, semantic reviews, and answer gates.",
    "cli_review_reports": "Materiality, trust, target-fidelity, and core-check report writing.",
    "cli_refinement": "Refinement planning, isolated pack emission, and controller completion.",
    "cli_report": "Final verdict, scoring, token accounting, and experiment reporting.",
}

# These names are independently assigned before every use in each phase; their
# spelling was reused for unrelated temporaries in the monolith.  The exact
# input-main AST digest below pins that reviewed def/use fact and the phase
# boundaries.  A changed input requires reviewing this migration plan.
PRIVATE_REUSED = {"decision", "detail", "downgraded", "ev", "gt", "reason",
                  "relation_counts", "rule", "uf", "written"}
EXPECTED_MAIN_AST_SHA256 = "c81381f434b386d9004d06f4467ac05fdfa591bb408582d289362f97d691bc38"


@dataclass
class LocalRef:
    node: ast.Name
    free: bool


class LocalRefs(GlobalRefCollector):
    """Resolve main's locals while respecting nested lexical scopes.

    Main's body is viewed as the root scope.  In Python >=3.12, list/set/dict
    comprehensions are inlined; generator expressions, lambdas, and nested
    functions retain free-variable semantics, including their NameError type.
    """

    def __init__(self, names: set[str]):
        super().__init__(names)
        self.local_refs: list[LocalRef] = []

    def _emit(self, node, scope, import_time, in_ann=False):
        if node.id not in self.module_names or not self._resolves_global(node.id, scope):
            return
        free = False
        current = scope
        while current.kind != "module":
            if current.kind in {"function", "lambda"} or isinstance(current.node, ast.GeneratorExp):
                free = True
            current = current.parent
        self.local_refs.append(LocalRef(node, free))


def _imports(node: ast.AST) -> list[ast.Import | ast.ImportFrom]:
    return [n for n in ast.walk(node) if isinstance(n, (ast.Import, ast.ImportFrom))]


def _binding(alias: ast.alias) -> str:
    return alias.asname or alias.name.split(".")[0]


def _context_source(shared: set[str]) -> str:
    fields = "\n".join(f"    {name}: Any = field(init=False)" for name in sorted(shared))
    return '''"""Explicit state shared by the sequential benchmark runner phases.

Fields deliberately have no initial value.  Each is assigned at the same
point as its former main-local binding; None is a real value, not an unbound
sentinel.  Phase-private temporaries and exception targets stay local.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunContext:
    """The main-local bindings that are read or written by more than one phase."""

''' + fields + '''

    def __getattr__(self, name: str) -> Any:
        if name in self.__dataclass_fields__:
            raise UnboundLocalError(
                f"cannot access local variable '{name}' where it is not associated with a value"
            ) from None
        raise AttributeError(name)

    def read_free(self, name: str) -> Any:
        """Preserve a generator/lambda/nested function's unbound-cell error."""
        try:
            return vars(self)[name]
        except KeyError:
            raise NameError(
                f"cannot access free variable '{name}' where it is not associated with a value in enclosing scope",
                name=name,
            ) from None
'''


def _main_source() -> str:
    modules = list(dict.fromkeys(phase.module for phase in PHASES))
    imports = "\n".join(f"    {module}," for module in sorted(["cli_context", *modules]))
    calls = "\n".join(f"    {phase.module}.{phase.name}(ctx)" for phase in PHASES)
    return f'''"""The end-to-end ConditionalQA runner, expressed as sequential phases."""

from __future__ import annotations

from . import (
{imports}
)


def main() -> None:
    ctx = cli_context.RunContext()
{calls}
'''


def _module_header(module: str, bodies: list[str], original: ast.Module) -> str:
    code = "\n\n".join(bodies)
    collector = GlobalRefCollector(set())
    referenced = {r.name for r in collector.collect(ast.parse(code))}
    imports = []
    siblings = {"cli_context"}
    for node in original.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        node = copy.deepcopy(node)
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        node.names = [alias for alias in node.names if _binding(alias) in referenced]
        if node.names:
            if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is None:
                siblings.update(alias.name for alias in node.names)
            else:
                imports.append(ast.unparse(node))
    relative = "from . import " + ", ".join(sorted(siblings))
    if len(relative) > 88:
        relative = "from . import (\n" + "".join(f"    {name},\n" for name in sorted(siblings)) + ")"
    blocks = ["\n".join(imports), relative] if imports else [relative]
    return f'"""{MODULE_DOCS[module]}"""\n\nfrom __future__ import annotations\n\n' + "\n\n".join(blocks) + "\n\n\n"


def render_split(source: str) -> tuple[dict[str, str], set[str]]:
    """Return generated modules without writing them or executing the runner."""
    tree = ast.parse(source)
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    # Python 3.12 includes empty fields by default. Later versions omit them
    # unless requested. Pin the full-field representation in every runtime.
    dump = ast.dump(main, show_empty=True) if sys.version_info >= (3, 13) else ast.dump(main)
    digest = hashlib.sha256(dump.encode()).hexdigest()
    assert digest == EXPECTED_MAIN_AST_SHA256, "main changed: review phase boundaries and private binding lifetimes"
    assert len(main.body) == PHASES[-1].stop, "main changed: review phase boundaries"
    assert all(a.stop == b.start for a, b in zip(PHASES, PHASES[1:], strict=False))
    table = next(c for c in symtable.symtable(source, "cli.py", "exec").get_children()
                 if c.get_name() == "main")
    local_names = set(table.get_locals())
    assert "ctx" not in local_names
    collector = LocalRefs(local_names)
    collector.collect(ast.Module(body=main.body, type_ignores=[]))
    refs = collector.local_refs

    by_phase: dict[str, set[int]] = defaultdict(set)
    for index, phase in enumerate(PHASES):
        lo, hi = main.body[phase.start].lineno, main.body[phase.stop - 1].end_lineno
        for ref in refs:
            if lo <= ref.node.lineno <= hi:
                by_phase[ref.node.id].add(index)
        for node in _imports(ast.Module(body=main.body[phase.start:phase.stop], type_ignores=[])):
            for alias in node.names:
                by_phase[_binding(alias)].add(index)

    # Exception targets have their own mandatory implicit deletion at handler
    # exit.  They never carry state across phases, even if handlers reuse a name.
    handlers = [n for n in ast.walk(main) if isinstance(n, ast.ExceptHandler) and n.name]
    exception_names = {n.name for n in handlers}
    for ref in refs:
        if ref.node.id in exception_names:
            assert any(h.name == ref.node.id and h.lineno <= ref.node.lineno <= h.end_lineno
                       for h in handlers), ("exception target escapes its handler", ref.node.id)
    shared = {name for name, phases in by_phase.items() if len(phases) > 1} - exception_names - PRIVATE_REUSED
    assert "routing_plan" not in shared

    # The only frame inspection is a membership query for a phase-private
    # routing_plan; assignments and query remain together in emit_refinement.
    inspections = [n for n in ast.walk(main) if isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Name)
                   and n.func.id in {"locals", "globals", "vars", "eval", "exec"}]
    assert len(inspections) == 1 and ast.unparse(inspections[0]) == "locals()"
    assert all(not isinstance(n, (ast.Global, ast.Nonlocal, ast.Delete, ast.NamedExpr))
               for n in ast.walk(main)), "review new binding forms before extraction"

    edits: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
    for ref in refs:
        if ref.node.id not in shared:
            continue
        assert not ref.free or isinstance(ref.node.ctx, ast.Load), "review a closure store"
        replacement = (f"ctx.read_free({ref.node.id!r})" if ref.free
                       else f"ctx.{ref.node.id}")
        edits[ref.node.lineno].append((ref.node.col_offset, ref.node.end_col_offset, replacement))

    captures: dict[int, list[str]] = defaultdict(list)
    lint_notes: dict[int, str] = {}
    for node in _imports(main):
        for alias in node.names:
            name = _binding(alias)
            if name in shared:
                captures[node.end_lineno].append(" " * node.col_offset + f"ctx.{name} = {name}")
            if name == "TargetStatus":
                lint_notes[node.end_lineno] = "  # noqa: F401 (original lazy import retained)"
    for node in ast.walk(main):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"apply_result", "target_fidelity_preview"}
                                               for t in node.targets):
            lint_notes[node.lineno] = "  # noqa: F841 (original binding retained)"
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in shared and node.value is None:
            lint_notes[node.end_lineno] = "  # noqa: B032 (original unbound declaration retained)"

    lines = source.splitlines()
    transformed: dict[int, list[str]] = {}
    for lineno in range(main.lineno + 1, main.end_lineno + 1):
        line = lines[lineno - 1].encode("utf-8")
        for start, stop, replacement in sorted(edits[lineno], reverse=True):
            line = line[:start] + replacement.encode("utf-8") + line[stop:]
        transformed[lineno] = [line.decode("utf-8") + lint_notes.get(lineno, ""), *captures[lineno]]

    modules: dict[str, list[str]] = defaultdict(list)
    previous = main.lineno
    for phase in PHASES:
        end = main.body[phase.stop - 1].end_lineno
        body = [line for lineno in range(previous + 1, end + 1) for line in transformed[lineno]]
        while body and not body[0].strip():
            body.pop(0)
        declaration = [f"def {phase.name}(ctx: cli_context.RunContext) -> None:",
                       f'    """{phase.doc}"""', *body]
        modules[phase.module].append("\n".join(declaration))
        previous = end

    result = {module: _module_header(module, bodies, tree) + "\n\n\n".join(bodies) + "\n"
              for module, bodies in modules.items()}
    result["cli_context"] = _context_source(shared)
    result["cli"] = _main_source()
    # Compile without running imports so every emitted file is ordinary Python.
    for module, contents in result.items():
        compile(contents, f"{module}.py", "exec")
    return result, shared


def write_split(package: Path) -> None:
    modules, shared = render_split((package / "cli.py").read_text())
    for module, contents in modules.items():
        (package / f"{module}.py").write_text(contents, encoding="utf-8")
    manifest = package / "_manifest.py"
    text = manifest.read_text()
    marker = '    "cli",\n'
    assert text.count(marker) == 1
    names = [name for name in MODULE_DOCS if name != "cli"]
    text = text.replace(marker, "".join(f'    "{name}",\n' for name in names) + marker)
    manifest.write_text(text, encoding="utf-8")
    init = package / "__init__.py"
    text = init.read_text()
    marker = "    cli                      "
    assert marker in text
    addition = "".join(f"    {name:24} {doc}\n" for name, doc in MODULE_DOCS.items())
    text = text.replace(marker, addition + marker, 1)
    init.write_text(text, encoding="utf-8")
    print(f"extracted {len(PHASES)} CLI phases; {len(shared)} shared bindings; main is {len(PHASES) + 1} statements")


class _RestoreLocals(ast.NodeTransformer):
    def __init__(self, shared: set[str]):
        self.shared = shared

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and node.value.id == "ctx":
            if node.attr not in self.shared:
                raise ValueError(f"unknown context field: {node.attr}")
            return ast.copy_location(ast.Name(id=node.attr, ctx=node.ctx), node)
        return self.generic_visit(node)

    def visit_Call(self, node):
        if (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "ctx" and node.func.attr == "read_free"):
            if (len(node.args) != 1 or node.keywords or not isinstance(node.args[0], ast.Constant)
                    or node.args[0].value not in self.shared):
                raise ValueError("invalid free-variable context read")
            return ast.copy_location(ast.Name(id=node.args[0].value, ctx=ast.Load()), node)
        return self.generic_visit(node)

    def visit_AnnAssign(self, node):
        was_field = isinstance(node.target, ast.Attribute) and isinstance(node.target.value, ast.Name) and node.target.value.id == "ctx"
        self.generic_visit(node)
        if was_field:
            node.simple = 1
        return node


def inline_verified_main(package: Path, unsplit_source: str) -> ast.FunctionDef:
    """Validate every piece of scaffolding, then undo just the documented moves.

    Exact generated-AST comparisons are deliberately stronger than merely
    erasing context syntax: changed call order, argument lists, imports,
    captures, helper bodies, or context error behavior are all rejected.
    """
    expected, shared = render_split(unsplit_source)
    actual = {}
    for module, contents in expected.items():
        tree = ast.parse((package / f"{module}.py").read_text())
        wanted = ast.parse(contents)
        if ast.dump(tree, include_attributes=False) != ast.dump(wanted, include_attributes=False):
            raise ValueError(f"{module}.py differs from the verified CLI phase extraction")
        actual[module] = tree
    manifest = ast.parse((package / "_manifest.py").read_text())
    order = next(ast.literal_eval(n.value) for n in manifest.body
                 if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                 and n.targets[0].id == "MODULE_ORDER")
    for name in MODULE_DOCS:
        if order.count(name) != 1:
            raise ValueError(f"CLI phase module missing or duplicated in manifest: {name}")

    main = next(n for n in ast.parse(unsplit_source).body
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    restored = []
    for phase in PHASES:
        function = next(n for n in actual[phase.module].body
                        if isinstance(n, ast.FunctionDef) and n.name == phase.name)

        # Remove only captures immediately following the import that defines
        # their RHS.  The full AST comparison above has already pinned the
        # expected capture sequence and every surrounding statement.
        class RemoveCaptures(ast.NodeTransformer):
            def visit_Assign(self, node):
                if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute)
                        and isinstance(node.targets[0].value, ast.Name)
                        and node.targets[0].value.id == "ctx"
                        and isinstance(node.value, ast.Name)
                        and node.targets[0].attr == node.value.id):
                    return None
                return self.generic_visit(node)

        body = copy.deepcopy(function.body[1:])
        body = RemoveCaptures().visit(ast.Module(body=body, type_ignores=[])).body
        body = _RestoreLocals(shared).visit(ast.Module(body=body, type_ignores=[])).body
        restored.extend(body)
    main.body = restored
    return main
