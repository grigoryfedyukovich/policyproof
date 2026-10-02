from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_restore_module():
    repo = Path(__file__).resolve().parent.parent
    path = repo / "bench" / "restore_refinement_round.py"
    spec = importlib.util.spec_from_file_location("restore_refinement_round", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _seed(tmp_path: Path):
    mod = _load_restore_module()
    bd = tmp_path / "work" / "dev-71"
    bd.mkdir(parents=True)
    for name in ("formalize_car.json", "scenario.json", "question.json", "manifest.json"):
        (bd / name).write_text(f"current:{name}", encoding="utf-8")
    round_dir = bd / "refinement_history" / "round-0001"
    originals = round_dir / "originals"
    originals.mkdir(parents=True)
    for name in ("formalize_car.json", "scenario.json", "question.json", "manifest.json"):
        (originals / name).write_text(f"original:{name}", encoding="utf-8")
    (bd / "refine_car.json").write_text("filled", encoding="utf-8")
    (bd / "action_identity_preview.json").write_text("{}", encoding="utf-8")
    preview = bd / ".refinement_preview"
    preview.mkdir()
    (preview / "preview_meta.json").write_text("{}", encoding="utf-8")
    sibling = bd.parent / f"{bd.name}_refine_question.zip"
    sibling.write_bytes(b"zip")
    return mod, bd, round_dir, sibling


def test_restore_is_dry_run_until_apply(tmp_path) -> None:
    mod, bd, round_dir, sibling = _seed(tmp_path)
    plan = mod.build_restore_plan(bd, round_dir)
    assert (bd / "formalize_car.json").read_text() == "current:formalize_car.json"
    assert sibling.exists()
    assert plan["restore_files"]


def test_restore_backs_up_current_state_and_restores_originals(tmp_path) -> None:
    mod, bd, round_dir, sibling = _seed(tmp_path)
    plan = mod.build_restore_plan(bd, round_dir)
    backup = mod.apply_restore(plan)
    assert (bd / "formalize_car.json").read_text() == "original:formalize_car.json"
    assert (bd / "scenario.json").read_text() == "original:scenario.json"
    assert not (bd / "refine_car.json").exists()
    assert not (bd / ".refinement_preview").exists()
    assert not sibling.exists()
    assert (backup / "live_before_restore" / "formalize_car.json").read_text() == "current:formalize_car.json"
    assert (backup / "top_level_refinement_before_restore" / "refine_car.json").exists()
    assert (backup / "sibling_zips_before_restore" / sibling.name).exists()
    assert (backup / "RESTORED_FROM.txt").exists()
