from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bench" / "make_heldout_split.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("make_heldout_split", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bucket_is_deterministic_and_salt_sensitive() -> None:
    module = _load_module()
    first = module._bucket("dev-28", "experiment-a")
    assert first == module._bucket("dev-28", "experiment-a")
    assert first != module._bucket("dev-28", "experiment-b")


def test_split_manifest_never_places_excluded_controls_in_heldout(tmp_path: Path) -> None:
    base = tmp_path / "ConditionalQA"
    base.mkdir()
    rows = [{"id": f"dev-{i}", "answer": "label-must-not-affect-membership"} for i in range(40)]
    (base / "dev.json").write_text(json.dumps(rows), encoding="utf-8")
    output = tmp_path / "split.json"

    subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--base",
            str(base),
            "--split",
            "dev",
            "--heldout-fraction",
            "0.5",
            "--salt",
            "frozen-step24",
            "--exclude-from-heldout",
            "dev-6",
            "dev-28",
            "dev-132",
            "--output",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    manifest = json.loads(output.read_text(encoding="utf-8"))
    assert "dev-6" in manifest["development"]
    assert "dev-28" in manifest["development"]
    assert "dev-6" not in manifest["heldout"]
    assert "dev-28" not in manifest["heldout"]
    # Unknown excluded ids are not injected into the manifest.
    assert "dev-132" not in manifest["excluded_from_heldout"]
    assert set(manifest["development"]).isdisjoint(manifest["heldout"])
    assert len(manifest["development"]) + len(manifest["heldout"]) == len(rows)
