"""Behavior and falsification checks for the sequential CLI phase extraction."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from _arc_source import _run_locals

_ROOT = Path(__file__).resolve().parents[1]


def _context():
    spec = importlib.util.spec_from_file_location("arc_phase_contract", _ROOT / "bench" / "arc_bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.__arcbench_instance__.modules["cli_context"].RunContext()


def _error(call):
    with pytest.raises(NameError) as caught:
        call()
    error = caught.value
    return type(error), str(error), error.name


def test_unbound_context_keeps_python_local_and_free_cell_errors() -> None:
    def local():
        if False:
            args = None
        return args

    def free():
        if False:
            args = None
        return (lambda: args)()

    ctx = _context()
    assert _error(lambda: ctx.args) == _error(local)
    assert _error(lambda: ctx.read_free("args")) == _error(free)
    ctx.args = None
    assert ctx.args is None and ctx.read_free("args") is None


def test_shared_generator_cells_observe_later_phase_assignments() -> None:
    def original():
        item = "before"
        result = (item for _ in range(1))
        item = "after"
        return next(result)

    ctx = _context()
    ctx.item = "before"
    result = (ctx.read_free("item") for _ in range(1))
    ctx.item = "after"
    assert next(result) == original() == "after"


def test_source_view_keeps_current_literals_and_comments_visible() -> None:
    source = '''value = ctx.item
free = ctx.read_free('item')
literal = "ctx.item and ctx.read_free('item')"
# ctx.item must remain visible in comments too
'''
    normalized = _run_locals(source, {"item"})
    assert normalized.startswith("value = item\nfree = item\n")
    assert '''literal = "ctx.item and ctx.read_free('item')"''' in normalized
    assert "# ctx.item must remain visible in comments too" in normalized


def _verify(bench: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["ARCBENCH_BENCH_DIR"] = str(bench)
    return subprocess.run(
        [sys.executable, str(_ROOT / "tools" / "arcbench_split" / "verify.py")],
        cwd=_ROOT, env=env, text=True, capture_output=True, timeout=120,
    )


def test_complete_main_reconstructs_from_current_phase_sources() -> None:
    result = _verify(_ROOT / "bench")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "definitions compared: 464" in result.stdout


def test_annotation_bookkeeping_does_not_hide_a_source_reference() -> None:
    from tools.arcbench_split.verify_contract import _missing_runtime_globals

    guarded = "from __future__ import annotations\nif False:\n    value: str\n"
    assert _missing_runtime_globals(guarded, "guarded.py") == []
    explicit = guarded + "print(__conditional_annotations__)\n"
    assert _missing_runtime_globals(explicit, "explicit.py") == ["__conditional_annotations__"]


@pytest.mark.parametrize(
    "filename, old, new",
    [
        ("cli_setup.py", "state._ACTIVE_REFINEMENT_RUNTIME = None", "state._ACTIVE_REFINEMENT_RUNTIME = 0"),
        ("cli.py", "cli_setup.load_item(ctx)", "cli_setup.configure_provider(ctx)"),
        ("cli_setup.py", "ctx.Claim = Claim", "ctx.Claim = None"),
        ("cli_context.py", "raise UnboundLocalError(", "raise AttributeError("),
        ("_manifest.py", '    "cli_policy",\n', ""),
    ],
)
def test_verifier_rejects_phase_or_scaffolding_mutations(tmp_path, filename, old, new) -> None:
    bench = tmp_path / "bench"
    shutil.copytree(_ROOT / "bench" / "arcbench", bench / "arcbench", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(_ROOT / "bench" / "arc_bench.py", bench / "arc_bench.py")
    path = bench / "arcbench" / filename
    original = path.read_text(encoding="utf-8")
    assert old in original, "negative control did not find its intended mutation"
    path.write_text(original.replace(old, new, 1), encoding="utf-8")
    result = _verify(bench)
    assert result.returncode != 0, "the equivalence verifier accepted a deliberate regression"
    assert "<CLI phases>" in result.stdout, result.stdout + result.stderr


@pytest.mark.parametrize(
    "test_name, filename, old, new",
    [
        (
            "test_main_no_longer_exits_on_dev0_matched_false_before_phase3",
            "cli_translation.py",
            "if not ctx.target_resolution.verifier_eligible:",
            "if True:",
        ),
        (
            "test_apply_refine_all_main_no_longer_exits_early_on_empty_or_noop_batch",
            "cli_policy.py",
            "    if ctx.apply_refine_all_arg is not None:\n",
            "    if ctx.apply_refine_all_arg is not None:\n        raise SystemExit(0)\n",
        ),
    ],
)
def test_original_main_source_regressions_reject_live_phase_mutations(
    tmp_path, test_name, filename, old, new,
) -> None:
    bench = tmp_path / "bench"
    shutil.copytree(_ROOT / "bench" / "arcbench", bench / "arcbench", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(_ROOT / "bench" / "arc_bench.py", bench / "arc_bench.py")
    spec = importlib.util.spec_from_file_location("_refinement_source_assertions", _ROOT / "tests" / "test_refine_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    regression = getattr(module, test_name)
    arc = SimpleNamespace(__file__=str(bench / "arc_bench.py"))
    regression(arc)
    path = bench / "arcbench" / filename
    original = path.read_text(encoding="utf-8")
    assert old in original, "negative control did not find its intended mutation"
    path.write_text(original.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(AssertionError):
        regression(arc)
