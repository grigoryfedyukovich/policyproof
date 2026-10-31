"""Compatibility contract of the ``bench/arcbench`` package split.

``bench/arc_bench.py`` used to be a single 19k-line module.  Other scripts and the test-suite
depend on behaviours of *that module object* which a plain package split silently loses.
These tests pin them down:

* every former top-level name is still reachable as ``arc_bench.<name>``;
* each load of ``arc_bench.py`` is an independent copy (tests load it with
  ``module_from_spec`` + ``exec_module`` and never register it in ``sys.modules``);
* ``arc._REPO_ROOT = path`` (done by ``paired_decision.py``) and ``monkeypatch.setattr`` reach
  the code that reads the name -- and monkeypatch *restores* rather than deletes;
* ``__file__``-relative lookups (``policy_vocab.json``) still resolve to ``bench/``;
* the ``__main__`` guard keeps mapping exceptions to exit codes (EmitPending -> 0, others -> 2).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_BENCH = Path(__file__).resolve().parents[1] / "bench"
_ENTRY = _BENCH / "arc_bench.py"


def _load(name: str = "arc_bench_compat"):
    spec = importlib.util.spec_from_file_location(name, _ENTRY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # deliberately NOT registered in sys.modules
    return mod


def _owners() -> dict[str, str]:
    spec = importlib.util.spec_from_file_location("_manifest_for_test", _BENCH / "arcbench" / "_manifest.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.OWNERS


def test_every_former_top_level_name_is_reachable() -> None:
    ab = _load()
    missing = []
    for name in _owners():
        try:
            getattr(ab, name)
        except AttributeError:
            missing.append(name)
    assert not missing, missing
    assert callable(ab.main) and callable(ab.build_parser)


def test_each_load_is_an_independent_copy() -> None:
    a, b = _load("arc_a"), _load("arc_b")
    assert a._LLM_PROVIDER_NAME == b._LLM_PROVIDER_NAME == "openai"
    a._LLM_PROVIDER_NAME = "gemini"
    assert a._LLM_PROVIDER_NAME == "gemini"
    assert b._LLM_PROVIDER_NAME == "openai"          # no leakage between copies
    assert a.BenchConfigError is not b.BenchConfigError
    assert a._VOCAB_CACHE is None and b._VOCAB_CACHE is None


def test_plain_assignment_of_run_state_is_visible_to_the_owning_module() -> None:
    ab = _load()
    ab._ACTIVE_REFINEMENT_RUNTIME = object()
    inst = ab.__arcbench_instance__
    assert inst.modules["state"]._ACTIVE_REFINEMENT_RUNTIME is ab._ACTIVE_REFINEMENT_RUNTIME


def test_monkeypatch_reaches_callers_in_other_modules_and_restores(monkeypatch) -> None:
    ab = _load()
    inst = ab.__arcbench_instance__
    original = ab._raw_call

    def fake(*_a, **_k):
        return "fake"

    with monkeypatch.context() as m:
        m.setattr(ab, "_raw_call", fake)
        assert ab._raw_call is fake
        # a *different* module reaches _raw_call through the late-bound ``llm_calls`` reference
        assert inst.modules["translate"].llm_calls._raw_call is fake
    # pytest snapshots module.__dict__ before patching; undo must RESTORE, not delete.
    assert ab._raw_call is original
    assert inst.modules["llm_calls"]._raw_call is original
    # ... and the same for plain run-state that main() reassigns
    with monkeypatch.context() as m:
        m.setattr(ab, "_LLM_PROVIDER_NAME", "ollama")
        assert inst.modules["state"]._LLM_PROVIDER_NAME == "ollama"
    assert inst.modules["state"]._LLM_PROVIDER_NAME == "openai"


def test_repo_root_override_is_honoured_by_main(tmp_path, monkeypatch) -> None:
    """paired_decision.py does ``arc._REPO_ROOT = runtime``; main() must read the new value."""
    ab = _load()
    key = "ARC_COMPAT_PROBE_VALUE"
    (tmp_path / ".env").write_text(f"{key}=from-override\n", encoding="utf-8")
    monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(sys, "argv", ["arc_bench.py", "--help"])
    ab._REPO_ROOT = tmp_path
    try:
        with pytest.raises(SystemExit) as ei:
            ab.main()
        assert ei.value.code == 0
        assert os.environ.get(key) == "from-override"
    finally:
        os.environ.pop(key, None)


def test_file_relative_vocab_paths_still_point_at_bench() -> None:
    ab = _load()
    assert (_BENCH / "policy_vocab.json").is_file()
    paths = list(ab._VOCAB_ONTOLOGY_PATHS)
    assert paths[0] == _BENCH / "policy_vocab.json"
    assert paths[1] == _BENCH.parent / "policy_vocab.json"
    assert ab._resolve_vocab_write_path(None) == _BENCH / "policy_vocab.json"
    # _load_vocab_ontology swallows errors and falls back to an empty ontology, so a wrong
    # path would be silent; make sure it actually found and parsed the file.
    assert ab._load_vocab_ontology() != {"concepts": {}, "keyword_buckets": {}}


@pytest.mark.parametrize(
    "exc, code, stream, needle",
    [
        ("EmitPending", 0, "stdout", "probe-message"),        # staged --work-dir flow
        ("BenchConfigError", 2, "stderr", "error: probe-message"),
        ("ValueError", 2, "stderr", "error: refinement/application: probe-message"),
        # NB: BenchmarkLeakError subclasses RuntimeError, so the guard's
        # ``except (ValueError, RuntimeError)`` shadows its own BenchmarkLeakError clause.
        # Preserved from the original single-file module; pinned here so a change is deliberate.
        ("BenchmarkLeakError", 2, "stderr", "error: refinement/application: probe-message"),
    ],
)
def test_main_guard_exit_codes(exc, code, stream, needle) -> None:
    probe = textwrap.dedent(
        f"""
        import runpy, sys
        sys.path.insert(0, {str(_BENCH)!r})
        sys.argv = ["arc_bench.py"]
        import arcbench._instance as I
        _load = I.load_instance
        def load():
            inst = _load()
            cls = getattr(inst.modules["bench_errors"], {exc!r}, None) or {{"ValueError": ValueError}}[{exc!r}]
            def boom():
                raise cls("probe-message")
            inst.modules["cli"].main = boom
            return inst
        I.load_instance = load
        runpy.run_path({str(_ENTRY)!r}, run_name="__main__")
        """
    )
    p = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120)
    assert p.returncode == code, (p.returncode, p.stdout, p.stderr)
    assert needle in (p.stdout if stream == "stdout" else p.stderr)


def test_cli_help_runs_from_a_foreign_cwd(tmp_path) -> None:
    p = subprocess.run([sys.executable, str(_ENTRY), "--help"], capture_output=True, text=True,
                       cwd=tmp_path, timeout=120)
    assert p.returncode == 0
    assert "usage: arc_bench.py" in p.stdout
