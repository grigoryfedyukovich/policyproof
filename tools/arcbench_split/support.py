"""Hand-written support files for the arcbench package (emitted by generate.py)."""
from __future__ import annotations

import ast
from pathlib import Path

INSTANCE_PY = r'''"""Per-load package instances and the ``arc_bench`` compatibility facade.

Each execution of the entry point gets independent state. Legacy module reads,
assignments, deletions and namespace edits reach the same objects used by the
split implementation. A complete live namespace also preserves star imports,
``vars(module)`` and pytest's module-dictionary patch restoration.
"""
from __future__ import annotations

import gc
import importlib
import importlib.machinery
import importlib.util
import itertools
import sys
import types
import weakref
from pathlib import Path

from ._manifest import IMPORTED, MODULE_ORDER, OWNERS

_PKG_DIR = Path(__file__).resolve().parent
_COUNTER = itertools.count(1)


class _FacadeNamespace(dict):
    """The ordinary-dict interface of the legacy module, with forwarded writes."""

    def __init__(self, instance, values):
        super().__init__(values)
        self.instance = instance

    def __setitem__(self, name, value):
        if not self.instance.assign(name, value):
            self.instance.publish(name, value)

    def __delitem__(self, name):
        if name not in self:
            raise KeyError(name)
        if not self.instance.remove(name):
            self.instance.unpublish(name)

    def update(self, *args, **kwargs):
        for name, value in dict(*args, **kwargs).items():
            self[name] = value

    def setdefault(self, name, default=None):
        if name not in self:
            self[name] = default
        return self[name]

    def pop(self, name, *default):
        if len(default) > 1:
            raise TypeError(f"pop expected at most 2 arguments, got {1 + len(default)}")
        if name not in self:
            if default:
                return default[0]
            raise KeyError(name)
        value = self[name]
        del self[name]
        return value

    def popitem(self):
        if not self:
            raise KeyError("popitem(): dictionary is empty")
        name = next(reversed(self))
        return name, self.pop(name)

    def clear(self):
        for name in list(self):
            del self[name]

    def __ior__(self, values):
        self.update(values)
        return self


class _OwnedModule(types.ModuleType):
    """Mirror package state reassignments into a retained legacy namespace."""

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        bridge = self.__dict__.get("__arcbench_bridge__")
        if bridge is not None and OWNERS.get(name) == bridge[1]:
            bridge[0].publish(name, value)

    def __delattr__(self, name):
        super().__delattr__(name)
        bridge = self.__dict__.get("__arcbench_bridge__")
        if bridge is not None and OWNERS.get(name) == bridge[1]:
            bridge[0].unpublish(name)


class Instance:
    """One private copy of every arcbench module (one legacy module execution)."""

    def __init__(self, package_name: str, modules: dict[str, types.ModuleType]):
        self.package_name = package_name
        self.modules = modules
        # Capture imported objects once. Reimporting on every lookup would undo
        # replacements such as ``arc.time = fake`` and resurrect deleted names.
        self.imports = {}
        self.import_slots = {}
        for name, (module, attr) in IMPORTED.items():
            imported = importlib.import_module(module)
            self.imports[name] = imported if attr is None else getattr(imported, attr)
            self.import_slots[name] = tuple(m for m in modules.values() if name in vars(m))
        self.module_globals = None
        self.namespace = None

    def lookup(self, name: str):
        owner = OWNERS.get(name)
        if owner is not None:
            return getattr(self.modules[owner], name)
        if name in IMPORTED:
            try:
                return self.imports[name]
            except KeyError:
                raise AttributeError(name) from None
        raise AttributeError(name)

    def publish(self, name: str, value) -> None:
        if self.module_globals is not None:
            self.module_globals[name] = value
            dict.__setitem__(self.namespace, name, value)

    def unpublish(self, name: str) -> None:
        if self.module_globals is not None:
            self.module_globals.pop(name, None)
            dict.pop(self.namespace, name, None)

    def assign(self, name: str, value) -> bool:
        owner = OWNERS.get(name)
        if owner is not None:
            setattr(self.modules[owner], name, value)
        elif name in IMPORTED:
            self.imports[name] = value
            # Slots are recorded before any deletion, so delete/restore also
            # restores names in modules whose dictionaries no longer hold them.
            for module in self.import_slots[name]:
                setattr(module, name, value)
        else:
            return False
        self.publish(name, value)
        return True

    def remove(self, name: str) -> bool:
        owner = OWNERS.get(name)
        if owner is not None:
            delattr(self.modules[owner], name)
        elif name in IMPORTED:
            if name not in self.imports:
                raise AttributeError(name)
            del self.imports[name]
            for module in self.import_slots[name]:
                module.__dict__.pop(name, None)
        else:
            return False
        self.unpublish(name)
        return True

    def refresh_namespace(self):
        # Entry-point execution writes its globals directly, bypassing module
        # __setattr__ (e.g. the retained __main__ guard). Include those bindings.
        for name, value in self.module_globals.items():
            dict.__setitem__(self.namespace, name, value)
        for name in (*OWNERS, *IMPORTED):
            try:
                self.publish(name, self.lookup(name))
            except AttributeError:
                self.unpublish(name)
        return self.namespace

    def attach(self, module_globals, namespace=None):
        self.module_globals = module_globals
        self.namespace = namespace if namespace is not None else _FacadeNamespace(self, module_globals)
        self.namespace.instance = self
        for label, module in self.modules.items():
            module.__dict__["__arcbench_bridge__"] = self, label
            module.__class__ = _OwnedModule
        annotations = {}
        for module in self.modules.values():
            annotations.update(module.__dict__.get("__annotations__", {}))
        self.publish("__annotations__", annotations)
        # Keep exported functions and exception classes addressable through the
        # stable entry module (including pickle in a fresh Python process).
        for name in OWNERS:
            value = self.lookup(name)
            if getattr(value, "__module__", "").startswith(self.package_name + "."):
                if isinstance(value, (types.FunctionType, type)):
                    value.__module__ = module_globals["__name__"]
                    if isinstance(value, type):
                        for member in vars(value).values():
                            if isinstance(member, (staticmethod, classmethod)):
                                member = member.__func__
                            if isinstance(member, types.FunctionType):
                                member.__module__ = module_globals["__name__"]
        self.refresh_namespace()

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return self.lookup(name)


def _discard_package(name: str) -> None:
    for key in tuple(sys.modules):
        if key == name or key.startswith(name + "."):
            sys.modules.pop(key, None)


def load_instance() -> Instance:
    """Import a private copy of the whole package under a unique name."""
    name = f"_arcbench_i{next(_COUNTER)}"
    spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
    spec.submodule_search_locations = [str(_PKG_DIR)]
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    mods: dict[str, types.ModuleType] = {}
    try:
        for module in MODULE_ORDER:
            mods[module] = importlib.import_module(f"{name}.{module}")
    except BaseException:
        _discard_package(name)
        raise
    return Instance(name, mods)


class FacadeModule(types.ModuleType):
    """The original module surface backed by the split implementation."""

    def __getattribute__(self, name: str):
        values = types.ModuleType.__getattribute__(self, "__dict__")
        inst = values.get("__arcbench_instance__")
        if inst is not None:
            if name == "__dict__":
                return inst.refresh_namespace()
            if name in OWNERS or name in IMPORTED:
                # Do not fall back to an old mirror if the owner deleted a name.
                value = inst.lookup(name)
                inst.publish(name, value)
                return value
        return super().__getattribute__(name)

    def __setattr__(self, name: str, value) -> None:
        values = types.ModuleType.__getattribute__(self, "__dict__")
        inst = values.get("__arcbench_instance__")
        if inst is not None and inst.assign(name, value):
            return
        super().__setattr__(name, value)
        if inst is not None and name in values:
            inst.publish(name, values[name])

    def __delattr__(self, name: str) -> None:
        values = types.ModuleType.__getattribute__(self, "__dict__")
        inst = values.get("__arcbench_instance__")
        if inst is not None and inst.remove(name):
            return
        super().__delattr__(name)
        if inst is not None:
            inst.unpublish(name)

    def __dir__(self):
        return sorted(self.__dict__)


def _find_module(module_globals: dict) -> types.ModuleType:
    if isinstance(module_globals, _FacadeNamespace):
        module_globals = module_globals.instance.module_globals
    module = sys.modules.get(module_globals.get("__name__"))
    if module is not None and types.ModuleType.__getattribute__(module, "__dict__") is module_globals:
        return module
    # module_from_spec + exec_module need not register the result in sys.modules.
    for referrer in gc.get_referrers(module_globals):
        if isinstance(referrer, types.ModuleType) and types.ModuleType.__getattribute__(referrer, "__dict__") is module_globals:
            return referrer
    raise RuntimeError("arc_bench: cannot locate its own module object")


def install(module_globals: dict) -> Instance:
    """Load a private instance and attach it to the legacy entry-point module."""
    inst = load_instance()
    module = _find_module(module_globals)
    namespace = module_globals if isinstance(module_globals, _FacadeNamespace) else None
    real_globals = types.ModuleType.__getattribute__(module, "__dict__")
    if namespace is not None:
        real_globals.update(namespace)
    previous = real_globals.get("__arcbench_instance__")
    real_globals["__arcbench_instance__"] = inst
    inst.attach(real_globals, namespace)
    inst.publish("_INSTANCE", inst)
    if previous is not None:
        _discard_package(previous.package_name)
    module.__class__ = FacadeModule
    # Unregistered test/module loads must not leave 40+ modules alive forever.
    # Retained function aliases still hold their implementation globals normally.
    weakref.finalize(module, _discard_package, inst.package_name)
    return inst
'''


def init_py(module_docs: dict[str, str], by_mod_order: list[str]) -> str:
    rows = "\n".join(f"    {m:<24} {module_docs[m].splitlines()[0]}" for m in by_mod_order)
    return f'''"""arcbench: the implementation behind ``bench/arc_bench.py``.

``bench/arc_bench.py`` is the stable entry point (CLI and legacy imports); the
code lives here, one concern per module.  Cross-module calls are written as
``module.name(...)`` (late-bound) on purpose: it keeps monkeypatching and the
mutable run-state in ``state`` working exactly as in the old single file.

Modules:

{rows}
"""
'''


def shim_py(original_src: str) -> str:
    tree = ast.parse(original_src)
    lines = original_src.splitlines()
    doc = "\n".join(lines[:tree.body[0].end_lineno])
    # The original ``if __name__ == "__main__":`` guard maps exceptions to exit codes
    # (EmitPending -> 0 for the staged --work-dir flow; config/leak/runtime errors -> 2).
    guard = next(n for n in tree.body if isinstance(n, ast.If)
                 and ast.unparse(n.test) == "__name__ == '__main__'")
    glines = lines[guard.lineno - 1:guard.end_lineno]
    glines[1:1] = [
        "    # The guard below is the original, verbatim; these names used to be module",
        "    # globals and are now resolved from the loaded arcbench instance.",
        "    main = _INSTANCE.main",
        "    EmitPending = _INSTANCE.EmitPending",
        "    BenchConfigError = _INSTANCE.BenchConfigError",
        "    BenchmarkLeakError = _INSTANCE.BenchmarkLeakError",
    ]
    return doc + '''

from __future__ import annotations

import sys
from pathlib import Path

# The implementation moved to bench/arcbench/ (see its __init__ for the layout).
# This file stays the CLI entry point and the import surface for the other bench
# scripts and tests: every name the old single-file module defined is still
# reachable as ``arc_bench.<name>`` -- reads, monkeypatching and plain assignment
# are forwarded to the module that owns the name (see arcbench/_instance.py).
_BENCH_DIR = Path(__file__).resolve().parent
_BACKEND = _BENCH_DIR.parent / "backend"
# Same sys.path order as before: bench/ first, then backend/.
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

from arcbench import _instance  # noqa: E402

# importlib may already have cached arcbench from a different checkout. Keep
# absolute-path loads bound to the implementation beside this entry point.
if Path(_instance.__file__).resolve().parent != _BENCH_DIR / "arcbench":
    import hashlib as _support_hashlib
    import importlib as _support_importlib
    import importlib.machinery as _support_machinery
    import importlib.util as _support_util

    _support_dir = _BENCH_DIR / "arcbench"
    _support_name = "_arcbench_support_" + _support_hashlib.sha256(
        str(_support_dir).encode("utf-8")
    ).hexdigest()
    _support = sys.modules.get(_support_name + "._instance")
    if _support is None:
        _support_spec = _support_machinery.ModuleSpec(_support_name, None, is_package=True)
        _support_spec.submodule_search_locations = [str(_support_dir)]
        sys.modules[_support_name] = _support_util.module_from_spec(_support_spec)
        try:
            _support = _support_importlib.import_module(_support_name + "._instance")
            # Every helper shares one allocator, so private module names cannot
            # collide when two independently loaded checkouts run together.
            _support._COUNTER = _instance._COUNTER
        except BaseException:
            for _support_key in tuple(sys.modules):
                if _support_key == _support_name or _support_key.startswith(_support_name + "."):
                    sys.modules.pop(_support_key, None)
            raise
    _instance = _support

_INSTANCE = _instance.install(globals())


''' + "\n".join(glines) + "\n"


def write_all(pkg: Path, bench_dir: Path, original_src: str, module_docs, order):
    (pkg / "_instance.py").write_text(INSTANCE_PY, encoding="utf-8")
    (pkg / "__init__.py").write_text(init_py(module_docs, order), encoding="utf-8")
    (bench_dir / "arc_bench.py").write_text(shim_py(original_src), encoding="utf-8")
