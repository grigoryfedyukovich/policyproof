"""Mutation controls for the refactor verifier, using actual package copies."""

from __future__ import annotations

import ast
import gzip
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "arcbench_split"


def _verify(bench: Path, tools: Path = TOOLS):
    env = dict(os.environ)
    env.pop("ARCBENCH_ORIGINAL", None)
    env["ARCBENCH_BENCH_DIR"] = str(bench)
    return subprocess.run(
        [sys.executable, str(tools / "verify.py")], check=False, env=env,
        cwd=bench.parent, capture_output=True, text=True, timeout=90,
    )


@pytest.fixture
def bench_copy(tmp_path):
    bench = tmp_path / "bench"
    shutil.copytree(ROOT / "bench" / "arcbench", bench / "arcbench", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "bench" / "arc_bench.py", bench / "arc_bench.py")
    return bench


def _replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (path, old)
    changed = text.replace(old, new, 1)
    assert changed != text
    path.write_text(changed, encoding="utf-8")
    assert path.read_text(encoding="utf-8") == changed


def test_self_contained_reference_passes_from_foreign_directory(bench_copy):
    result = _verify(bench_copy)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("relative", "old", "new", "diagnostic"),
    [
        ("_manifest.py", '    "strip_html": "dataset",\n', "", "missing manifest owner"),
        ("_manifest.py", '    "strip_html": "dataset",\n', '    "strip_html": "scoring",\n', "wrong manifest owner"),
        ("_manifest.py", '    "strip_html": "dataset",\n', '    "strip_html": "dataset",\n    "invented": "dataset",\n', "extra manifest owner"),
        ("_manifest.py", '    "strip_html": "dataset",\n', '    "strip_html": "dataset",\n    "strip_html": "dataset",\n', "duplicate or expanded manifest keys"),
        ("_manifest.py", '    "dataset",\n', '    "dataset",\n    "dataset",\n', "duplicate MODULE_ORDER"),
        ("_manifest.py", '    "dataset",\n', "", "MODULE_ORDER inventory differs"),
        ("bootstrap.py", '_BENCH_DIR = Path(__file__).resolve().parent.parent\n', '_BENCH_DIR = Path(__file__).resolve().parent\n', "bootstrap path/stdio/import sequence"),
        ("bootstrap.py", 'sys.stdout.reconfigure(line_buffering=True)', 'sys.stdout.reconfigure(line_buffering=False)', "bootstrap path/stdio/import sequence"),
        ("bootstrap.py", 'from refinement_runtime import RefinementRuntime  # noqa: E402, F401\nfrom app.refinement.controller import RefinementStopped  # noqa: E402, F401\n', 'from app.refinement.controller import RefinementStopped  # noqa: E402, F401\nfrom refinement_runtime import RefinementRuntime  # noqa: E402, F401\n', "bootstrap path/stdio/import sequence"),
        ("dataset.py", 'import json\n', 'import hashlib as json\n', "changed external import bindings"),
        ("dataset.py", 'import re\n', '', "missing global/import bindings"),
        ("cli_args.py", 'def build_parser() -> argparse.ArgumentParser:', 'def build_parser(unexpected) -> argparse.ArgumentParser:', "build_parser extraction signature"),
    ],
)
def test_real_file_mutations_fail_closed(bench_copy, relative, old, new, diagnostic):
    _replace(bench_copy / "arcbench" / relative, old, new)
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert diagnostic in result.stdout + result.stderr


def test_identical_duplicate_definition_is_not_hidden_by_index(bench_copy):
    path = bench_copy / "arcbench" / "dataset.py"
    text = path.read_text(encoding="utf-8")
    node = next(n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == "strip_html")
    duplicate = ast.get_source_segment(text, node)
    assert duplicate
    path.write_text(text + "\n\n" + duplicate + "\n", encoding="utf-8")
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "definition must occur exactly once: strip_html" in result.stdout + result.stderr


def test_extra_import_time_statement_is_not_ignored(bench_copy):
    path = bench_copy / "arcbench" / "dataset.py"
    with path.open("a", encoding="utf-8") as stream:
        stream.write('\nprint("unexpected import-time behavior")\n')
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "unaccounted top-level statement" in result.stdout + result.stderr


def test_guard_alias_target_is_checked(bench_copy):
    _replace(bench_copy / "arc_bench.py", 'main = _INSTANCE.main\n', 'main = _INSTANCE.strict_main\n')
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "facade __main__ aliases differ" in result.stdout + result.stderr


def test_unindexed_package_module_is_rejected(bench_copy):
    (bench_copy / "arcbench" / "unregistered.py").write_text("def surprise():\n    return 1\n", encoding="utf-8")
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "package module files differ" in result.stdout + result.stderr


def test_modified_pinned_reference_is_rejected_before_comparison(bench_copy, tmp_path):
    tools = tmp_path / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
    source = tools / "original_arc_bench.py.gz"
    original = gzip.decompress(source.read_bytes())
    changed = original.replace(b"MAX_CHARS_DEFAULT = 1_000_000", b"MAX_CHARS_DEFAULT = 2_000_000", 1)
    assert changed != original
    source.write_bytes(gzip.compress(changed, mtime=0))
    result = _verify(bench_copy, tools)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "pinned original source SHA-256 mismatch" in result.stdout + result.stderr


def test_invalid_manifest_future_cannot_hide_in_literal_parser(bench_copy):
    _replace(bench_copy / "arcbench" / "_manifest.py", "from __future__ import annotations\n", "from __future__ import nonexistent_feature\n")
    result = _verify(bench_copy)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "changed manifest future imports" in result.stdout + result.stderr


def test_standard_library_import_order_is_not_pinned(bench_copy):
    _replace(bench_copy / "arcbench" / "bootstrap.py", "import sys\nfrom pathlib import Path\n", "from pathlib import Path\nimport sys\n")
    _replace(bench_copy / "arcbench" / "dataset.py", "import json\nimport re\n", "import re\nimport json\n")
    result = _verify(bench_copy)
    assert result.returncode == 0, result.stdout + result.stderr
