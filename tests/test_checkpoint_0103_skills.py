from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = ROOT / ".agents" / "skills" / "checkpointed-neurosymbolic-engineering"


def test_repository_local_skill_has_codex_discovery_layout() -> None:
    assert SKILL_ROOT.is_dir()
    entry = SKILL_ROOT / "SKILL.md"
    text = entry.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "name: checkpointed-neurosymbolic-engineering" in text
    assert "description:" in text
    assert "## Core operating loop" in text


def test_skill_manifest_lists_every_supporting_artifact() -> None:
    manifest = SKILL_ROOT / "manifest.txt"
    listed = {
        line.strip() for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()
    }
    actual = {
        path.relative_to(SKILL_ROOT).as_posix()
        for path in SKILL_ROOT.rglob("*")
        if path.is_file() and path.name != "manifest.txt"
    }
    assert listed == actual


def test_skill_support_files_are_nontrivial_and_do_not_contain_placeholders() -> None:
    for relative in (SKILL_ROOT / "manifest.txt").read_text(encoding="utf-8").splitlines():
        if not relative.strip():
            continue
        path = SKILL_ROOT / relative
        text = path.read_text(encoding="utf-8")
        assert len(text.splitlines()) >= 8, relative
        assert "TODO" not in text, relative
