"""Legacy module operations that must survive the arc_bench package split."""
from __future__ import annotations

import gc
import importlib.util
import json
import shutil
import subprocess
import sys
import textwrap
import types
import weakref
from pathlib import Path

import pytest

_BENCH = Path(__file__).resolve().parents[1] / "bench"
_ENTRY = _BENCH / "arc_bench.py"


def _load(name="arc_facade_contract"):
    spec = importlib.util.spec_from_file_location(name, _ENTRY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", ["time", "json", "Path", "argparse", "datetime", "sys", "TYPE_CHECKING"])
def test_imported_names_round_trip_and_patch_undo(name, monkeypatch):
    module = _load()
    original = getattr(module, name)
    fake = object()
    slots = module.__arcbench_instance__.import_slots[name]
    with monkeypatch.context() as patch:
        patch.setattr(module, name, fake)
        assert getattr(module, name) is fake
        assert vars(module)[name] is fake
        assert all(getattr(slot, name) is fake for slot in slots)
    assert getattr(module, name) is original
    assert all(getattr(slot, name) is original for slot in slots)


def test_imported_name_deletion_and_restore_reaches_original_slots(monkeypatch):
    module = _load()
    slots = module.__arcbench_instance__.import_slots["json"]
    with monkeypatch.context() as patch:
        patch.delattr(module, "json")
        assert not hasattr(module, "json")
        assert "json" not in vars(module)
        assert "json" not in dir(module)
        assert all(not hasattr(slot, "json") for slot in slots)
        with pytest.raises(NameError):
            module._strict_parse_response("{}", "")
    assert module.json is json
    assert all(slot.json is json for slot in slots)
    assert module._strict_parse_response("{}", "") == ("abstain", "participant_response_wrong_schema")


def test_namespace_is_complete_before_attributes_are_read(monkeypatch):
    module = _load()
    namespace = vars(module)
    assert namespace is module.__dict__
    for name in ("main", "strict_main", "strip_html", "BenchConfigError", "_raw_call", "json"):
        assert name in namespace
        assert namespace[name] is getattr(module, name)
    name = module.__name__
    monkeypatch.setitem(sys.modules, name, module)
    target = {}
    exec(f"from {name} import *", target)
    assert target["main"] is module.main
    assert target["strip_html"]("<b>hello</b>") == "hello"
    assert target["BenchConfigError"] is module.BenchConfigError
    assert target["json"] is json
    assert "_raw_call" not in target


def test_retained_namespace_tracks_internal_run_state_changes():
    module = _load()
    namespace = vars(module)
    state = module.__arcbench_instance__.modules["state"]
    state._LLM_PROVIDER_NAME = "gemini"
    assert namespace["_LLM_PROVIDER_NAME"] == "gemini"
    del state._LLM_PROVIDER_NAME
    assert "_LLM_PROVIDER_NAME" not in namespace
    assert not hasattr(module, "_LLM_PROVIDER_NAME")
    state._LLM_PROVIDER_NAME = "openai"
    assert namespace["_LLM_PROVIDER_NAME"] == "openai"


def test_dictionary_patching_changes_the_actual_execution_globals(monkeypatch):
    module = _load()
    namespace = vars(module)
    fake = types.SimpleNamespace(
        loads=lambda _: {"decision": "abstain", "reason": "probe", "citations": []},
        JSONDecodeError=json.JSONDecodeError,
    )
    with monkeypatch.context() as patch:
        patch.setitem(namespace, "json", fake)
        assert module.json is fake
        assert module._strict_parse_response("not JSON", "") == ("abstain", "participant_abstained")
    assert module.json is json
    assert module._strict_parse_response("not JSON", "") == ("abstain", "participant_response_not_json")
    namespace.update(_LLM_PROVIDER_NAME="ollama")
    assert module.__arcbench_instance__.modules["state"]._LLM_PROVIDER_NAME == "ollama"
    assert namespace.pop("_LLM_PROVIDER_NAME") == "ollama"
    assert not hasattr(module, "_LLM_PROVIDER_NAME")
    namespace.setdefault("_LLM_PROVIDER_NAME", "openai")
    assert module._LLM_PROVIDER_NAME == "openai"


def test_dictionary_patching_owned_helpers_reaches_cross_module_callers(monkeypatch):
    module = _load()
    original = module._raw_call
    def fake(*_args, **_kwargs):
        return "patched"

    with monkeypatch.context() as patch:
        patch.setitem(vars(module), "_raw_call", fake)
        assert module.__arcbench_instance__.modules["translate"].llm_calls._raw_call() == "patched"
    assert module._raw_call is original


def test_module_annotations_and_exported_definition_metadata_survive():
    module = _load("arc_metadata_probe")
    assert module.__annotations__["_WORK_DIR"] == "Path | None"
    assert module.__annotations__["_ACTIVE_REFINEMENT_RUNTIME"] == "Any"
    assert module.strip_html.__module__ == "arc_metadata_probe"
    assert module.BenchConfigError.__module__ == "arc_metadata_probe"
    assert module.RefinementRuntime.__module__ == "refinement_runtime"


def test_exported_functions_and_exceptions_unpickle_in_a_fresh_process(tmp_path):
    destination = tmp_path / "exports.pickle"
    producer = textwrap.dedent(f"""
        import pickle, sys
        from pathlib import Path
        sys.path.insert(0, {str(_BENCH)!r})
        import arc_bench
        Path({str(destination)!r}).write_bytes(pickle.dumps(
            (arc_bench.strip_html, arc_bench.BenchConfigError('probe'))))
    """)
    consumer = textwrap.dedent(f"""
        import pickle, sys
        from pathlib import Path
        sys.path.insert(0, {str(_BENCH)!r})
        function, error = pickle.loads(Path({str(destination)!r}).read_bytes())
        assert function('<b>hello</b>') == 'hello'
        assert function.__module__ == 'arc_bench'
        assert type(error).__module__ == 'arc_bench'
        assert str(error) == 'probe'
    """)
    for script in (producer, consumer):
        completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        assert completed.returncode == 0, completed.stderr


def test_unregistered_loads_release_private_module_registrations():
    module = _load()
    package = module.__arcbench_instance__.package_name
    reference = weakref.ref(module)
    function = module.strip_html
    assert package in sys.modules
    del module
    gc.collect()
    assert reference() is None
    assert not any(name == package or name.startswith(package + ".") for name in sys.modules)
    # A retained callable remains usable after the original module is released.
    assert function("<i>retained</i>") == "retained"


def test_registered_module_can_be_reexecuted(monkeypatch):
    module = _load("arc_reload_probe")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    module._LLM_PROVIDER_NAME = "changed"
    module.__spec__.loader.exec_module(module)
    assert module._LLM_PROVIDER_NAME == "openai"
    assert module.strip_html("<b>reloaded</b>") == "reloaded"


def test_absolute_loads_of_different_checkouts_use_their_own_package(tmp_path):
    original = _load()
    copied_bench = tmp_path / "bench"
    copied_bench.mkdir()
    shutil.copy2(_ENTRY, copied_bench / "arc_bench.py")
    shutil.copytree(_BENCH / "arcbench", copied_bench / "arcbench",
                    ignore=shutil.ignore_patterns("__pycache__"))
    constants = copied_bench / "arcbench" / "constants.py"
    text = constants.read_text(encoding="utf-8")
    assert 'DEFAULT_BASE = "./ConditionalQA-master/v1_0"' in text
    constants.write_text(text.replace('DEFAULT_BASE = "./ConditionalQA-master/v1_0"',
                                      'DEFAULT_BASE = "clone-probe"'), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("arc_clone_probe", copied_bench / "arc_bench.py")
    cloned = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cloned)
    assert cloned.DEFAULT_BASE == "clone-probe"
    assert original.DEFAULT_BASE == "./ConditionalQA-master/v1_0"
    assert cloned._REPO_ROOT == tmp_path
    assert cloned._BENCH_DIR == copied_bench
    assert cloned.__arcbench_instance__.package_name != original.__arcbench_instance__.package_name
    cloned._LLM_PROVIDER_NAME = "clone-provider"
    assert original._LLM_PROVIDER_NAME == "openai"
    assert cloned.strip_html("<b>clone</b>") == "clone"
    # Re-executing the copied entry keeps its identity and starts fresh state.
    namespace = vars(cloned)
    spec.loader.exec_module(cloned)
    assert vars(cloned) is namespace
    assert cloned.DEFAULT_BASE == "clone-probe"
    assert cloned._LLM_PROVIDER_NAME == "openai"
