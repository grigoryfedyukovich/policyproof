"""Fail-closed structural contracts surrounding the reversible AST comparison.

This checks ownership, imports and bootstrap effects that a name-indexed body
comparison cannot establish. It parses source; it never imports the application.
The compatibility facade itself is covered by separate behavioral tests.
"""

from __future__ import annotations

import ast
import builtins
import copy
import symtable
from collections import defaultdict
from pathlib import Path

_BOOT_IMPORTS = {"RefinementRuntime": "bootstrap", "RefinementStopped": "bootstrap"}
_SPECIAL_MODULES = {"_instance", "_manifest", "__init__"}
_IMPLICIT_NAMES = {
    "__name__", "__file__", "__package__", "__spec__", "__path__", "__doc__",
    "__loader__", "__cached__", "__builtins__",
}


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _docstring(node):
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _defined(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
    return [n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


def _import_bindings(node):
    if isinstance(node, ast.Import):
        return {(a.asname or a.name.split(".")[0]): (a.name, None) for a in node.names}
    if isinstance(node, ast.ImportFrom) and node.level == 0:
        return {(a.asname or a.name): (node.module, a.name) for a in node.names}
    return {}


def _manifest(package):
    problems, values = [], {}
    path = package / "_manifest.py"
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        # Newer Python versions reject unknown future imports during parsing.
        if error.msg.startswith("future feature "):
            return {}, ["changed manifest future imports"]
        raise
    for node in tree.body:
        if _docstring(node):
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if ast.unparse(node) != "from __future__ import annotations":
                problems.append("changed manifest future imports")
            continue
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            problems.append("manifest contains executable or unsupported top-level code")
            continue
        name = node.targets[0].id
        if name in values:
            problems.append(f"duplicate manifest assignment: {name}")
        if name not in {"OWNERS", "IMPORTED", "MODULE_ORDER"}:
            problems.append(f"unexpected manifest assignment: {name}")
        if isinstance(node.value, ast.Dict):
            keys = [ast.literal_eval(key) for key in node.value.keys if key is not None]
            if len(keys) != len(node.value.keys) or len(keys) != len(set(keys)):
                problems.append(f"duplicate or expanded manifest keys: {name}")
        try:
            values[name] = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            problems.append(f"nonliteral manifest value: {name}")
    if not isinstance(values.get("OWNERS"), dict) or not isinstance(values.get("IMPORTED"), dict):
        problems.append("manifest requires OWNERS and IMPORTED dictionaries")
    if not isinstance(values.get("MODULE_ORDER"), (tuple, list)):
        problems.append("manifest requires MODULE_ORDER sequence")
    return values, problems


def read_manifest(package: Path) -> dict:
    """Read manifest literals without executing package code; reject ambiguity."""
    values, problems = _manifest(Path(package))
    if problems:
        raise ValueError("; ".join(problems))
    return values


def _check_bootstrap(tree, actual):
    start = next(i for i, n in enumerate(tree.body) if isinstance(n, ast.Try))
    end = max(i for i, n in enumerate(tree.body) if set(_import_bindings(n)) & set(_BOOT_IMPORTS))
    expected = copy.deepcopy(tree.body[start:end + 1])
    for node in expected:
        names = _defined(node)
        if names == ["_REPO_ROOT"]:
            node.value = ast.parse("Path(__file__).resolve().parent.parent.parent", mode="eval").body
        elif names == ["_BENCH_DIR"]:
            node.value = ast.parse("Path(__file__).resolve().parent.parent", mode="eval").body
    prefix = ast.parse("from __future__ import annotations\nimport sys\nfrom pathlib import Path\n").body
    observed = [n for n in actual.body if not _docstring(n)]
    prefix_end = next((i for i, n in enumerate(observed) if not isinstance(n, (ast.Import, ast.ImportFrom))), len(observed))
    # Pure standard-library header order may vary; the subsequent side-effect
    # sequence, including the two application imports, must remain exact.
    if (sorted(_dump(n) for n in observed[:prefix_end]) != sorted(_dump(n) for n in prefix)
            or [_dump(n) for n in observed[prefix_end:]] != [_dump(n) for n in expected]):
        return ["bootstrap path/stdio/import sequence differs from the original contract"]
    return []


def _check_guard(tree, package):
    def guards(t):
        return [n for n in t.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'"]

    old = guards(tree)
    shim_tree = ast.parse((package.parent / "arc_bench.py").read_text(encoding="utf-8"))
    new = guards(shim_tree)
    if len(old) != 1 or len(new) != 1:
        return ["expected exactly one original and facade __main__ guard"]
    aliases = ("main", "EmitPending", "BenchConfigError", "BenchmarkLeakError")
    expected = ast.parse("\n".join(f"{name} = _INSTANCE.{name}" for name in aliases)).body
    if [_dump(n) for n in new[0].body[:4]] != [_dump(n) for n in expected]:
        return ["facade __main__ aliases differ from their original names"]
    normalized = copy.deepcopy(new[0])
    normalized.body = normalized.body[4:]
    return [] if _dump(normalized) == _dump(old[0]) else ["facade __main__ guard differs from original"]


def _missing_runtime_globals(source, filename):
    table = symtable.symtable(source, str(filename), "exec")
    bound = {s.get_name() for s in table.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    required = set()

    def visit(scope):
        required.update(s.get_name() for s in scope.get_symbols() if s.is_global() and s.is_referenced())
        for child in scope.get_children():
            visit(child)

    visit(table)
    annotation_state = "__conditional_annotations__"
    if annotation_state in required and not any(
        isinstance(node, ast.Name) and node.id == annotation_state
        for node in ast.walk(ast.parse(source, filename=str(filename)))
    ):
        # Python can introduce this global for conditional annotations. A
        # reference written in the source still needs an ordinary binding.
        required.remove(annotation_state)
    return sorted(required - bound - set(dir(builtins)) - _IMPLICIT_NAMES)


class _NormalizeOwners(ast.NodeTransformer):
    def __init__(self, owners):
        self.owners = owners

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and self.owners.get(node.attr) == node.value.id:
            return ast.copy_location(ast.Name(id=node.attr, ctx=node.ctx), node)
        return node


def _signature(node, owners=None):
    node = copy.deepcopy(node)
    if owners is not None:
        node = _NormalizeOwners(owners).visit(node)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return (_dump(node.args), _dump(node.returns) if node.returns is not None else None,
                tuple(_dump(n) for n in node.decorator_list), tuple(_dump(n) for n in node.type_params))
    if isinstance(node, ast.ClassDef):
        return (tuple(_dump(n) for n in node.bases), tuple(_dump(n) for n in node.keywords),
                tuple(_dump(n) for n in node.decorator_list), tuple(_dump(n) for n in node.type_params))
    return None


def check_contract(tree, units, owner, package: Path, *, extra_modules=()) -> list[str]:
    """Return every structural failure; an empty result means these checks pass.

    `extra_modules` is only for stage-2 phase/context modules whose complete ASTs
    have already been checked by split_cli.inline_verified_main. They introduce
    no facade exports. Callers must treat every returned diagnostic as failure.
    """
    package = Path(package)
    problems = []
    try:
        manifest, manifest_problems = _manifest(package)
        problems.extend(manifest_problems)
        if manifest_problems:
            return problems
        expected_owner = {**owner, **_BOOT_IMPORTS, "build_parser": "cli_args"}
        observed_owner = manifest["OWNERS"]
        for name in sorted(set(expected_owner) | set(observed_owner)):
            if name not in observed_owner:
                problems.append(f"missing manifest owner: {name}")
            elif name not in expected_owner:
                problems.append(f"extra manifest owner: {name}")
            elif observed_owner[name] != expected_owner[name]:
                problems.append(f"wrong manifest owner: {name}: {observed_owner[name]} != {expected_owner[name]}")

        imported = {}
        for node in tree.body:
            if not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                imported.update(_import_bindings(node))
        expected_imported = {k: v for k, v in imported.items() if k not in _BOOT_IMPORTS}
        if manifest["IMPORTED"] != expected_imported:
            problems.append("IMPORTED manifest does not match original module/attribute bindings")

        expected_modules = set(expected_owner.values()) | set(extra_modules)
        order = manifest["MODULE_ORDER"]
        if any(not isinstance(name, str) for name in order):
            return problems + ["MODULE_ORDER contains a non-string name"]
        if len(order) != len(set(order)):
            problems.append("duplicate MODULE_ORDER entries")
        if set(order) != expected_modules:
            problems.append(f"MODULE_ORDER inventory differs: missing={sorted(expected_modules - set(order))}; extra={sorted(set(order) - expected_modules)}")
        if not order or order[0] != "bootstrap":
            problems.append("bootstrap must be the first loaded module")
        files = {p.stem for p in package.glob("*.py")}
        if files != expected_modules | _SPECIAL_MODULES:
            problems.append(f"package module files differ: missing={sorted((expected_modules | _SPECIAL_MODULES) - files)}; extra={sorted(files - expected_modules - _SPECIAL_MODULES)}")

        originals = defaultdict(list)
        original_by_name = {}
        for unit in units:
            originals[unit.module].append(tuple(unit.names))
            for name in unit.names:
                if name in original_by_name:
                    problems.append(f"duplicate original definition: {name}")
                original_by_name[name] = unit.node
        observed = defaultdict(list)
        original_type_checks = [_dump(n) for n in tree.body if isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == "TYPE_CHECKING"]
        for module in sorted(expected_modules & files):
            path = package / f"{module}.py"
            source = path.read_text(encoding="utf-8")
            parsed = ast.parse(source)
            if module == "bootstrap":
                problems.extend(_check_bootstrap(tree, parsed))
            if module in extra_modules:
                # The complete file is pinned by the separate stage-2 checker.
                continue
            names_here = []
            for index, node in enumerate(parsed.body):
                names = _defined(node)
                if names:
                    names_here.append(tuple(names))
                    for name in names:
                        observed[name].append((module, node))
                        if name not in expected_owner:
                            problems.append(f"unowned definition: {module}.{name}")
                    continue
                if module == "bootstrap":
                    continue  # Its full sequence was checked above.
                if index == 0 and _docstring(node):
                    continue
                if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                    if ast.unparse(node) != "from __future__ import annotations":
                        problems.append(f"changed future imports: {module}")
                    continue
                if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is None:
                    if any(a.name not in expected_modules or a.asname not in (None, a.name) for a in node.names):
                        problems.append(f"changed sibling import bindings: {module}")
                    continue
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    bindings = _import_bindings(node)
                    if not bindings or any(imported.get(name) != value for name, value in bindings.items()):
                        problems.append(f"changed external import bindings: {module}: {ast.unparse(node)}")
                    continue
                if _dump(node) in original_type_checks:
                    continue
                problems.append(f"unaccounted top-level statement: {module}:{node.lineno} {type(node).__name__}")
            if module != "bootstrap":
                expected_sequence = [("build_parser",)] if module == "cli_args" else originals[module]
                if names_here != expected_sequence:
                    problems.append(f"definition sequence differs or duplicates occur: {module}")
            missing = _missing_runtime_globals(source, path)
            if missing:
                problems.append(f"missing global/import bindings: {module}: {missing}")

        for name, module in expected_owner.items():
            if name in _BOOT_IMPORTS:
                continue  # The exact imported names are checked in bootstrap.
            occurrences = observed[name]
            if len(occurrences) != 1:
                problems.append(f"definition must occur exactly once: {name}: {len(occurrences)} occurrences")
                continue
            actual_module, node = occurrences[0]
            if actual_module != module:
                problems.append(f"definition in wrong module: {name}: {actual_module} != {module}")
            original = original_by_name.get(name)
            if original is not None and _signature(original) != _signature(node, expected_owner):
                problems.append(f"callable signature/class bases differ: {name}")
        parser = observed.get("build_parser", [])
        if len(parser) == 1:
            expected_parser = ast.parse("def build_parser() -> argparse.ArgumentParser:\n    pass\n").body[0]
            if _signature(parser[0][1]) != _signature(expected_parser):
                problems.append("build_parser extraction signature differs")

        init_tree = ast.parse((package / "__init__.py").read_text(encoding="utf-8"))
        if any(not _docstring(n) for n in init_tree.body):
            problems.append("package __init__ introduces import-time behavior")
        problems.extend(_check_guard(tree, package))
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, StopIteration) as error:
        problems.append(f"structural contract could not be verified: {type(error).__name__}: {error}")
    return problems
