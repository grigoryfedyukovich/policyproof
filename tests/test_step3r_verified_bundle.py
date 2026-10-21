"""Packaging and negative-path checks for the self-contained Step 3R runner."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_step3r_verified as bundled


def test_all_bundled_archives_match_manifest_and_have_valid_crc():
    entries = bundled.verify_evidence()
    assert set(entries) == set(bundled.REQUIRED)
    assert all(path.is_file() for path in entries.values())


def test_missing_archive_is_explicit_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    manifest = json.loads((bundled.EVIDENCE / 'MANIFEST.json').read_text())
    (tmp_path / 'MANIFEST.json').write_text(json.dumps(manifest))
    monkeypatch.setattr(bundled, 'EVIDENCE', tmp_path)
    with pytest.raises(ValueError, match='Missing bundled archive'):
        bundled.verify_evidence()


def test_tampered_archive_rejected_before_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    manifest = json.loads((bundled.EVIDENCE / 'MANIFEST.json').read_text())
    (tmp_path / 'MANIFEST.json').write_text(json.dumps(manifest))
    for name in bundled.REQUIRED:
        (tmp_path / name).write_bytes((bundled.EVIDENCE / name).read_bytes())
    path = tmp_path / 'step3p-semantic-sensitivity.zip'
    path.write_bytes(path.read_bytes() + b'tampered')
    monkeypatch.setattr(bundled, 'EVIDENCE', tmp_path)
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        bundled.verify_evidence()


def test_exactly_six_review_packs_are_extracted(tmp_path: Path):
    bundled.extract_review_json(
        bundled.EVIDENCE / 'policyproof-step3r-six-report-reviewed-evidence.zip', tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {
        Path(name).name for name in bundled.REVIEW_NAMES
    }
    assert all(json.loads(p.read_text())['review_status'] == 'analyst_reviewed'
               for p in tmp_path.iterdir())


def test_six_report_end_to_end_is_idempotent_and_fail_closed(tmp_path: Path):
    dest = tmp_path / 'triage'
    assert bundled.run(dest) == dest
    assert bundled.run(dest) == dest
    output = json.loads((dest / 'review_triage.json').read_text())
    assert output['source_reports'] == 6
    assert output['mode_specific_obligations'] == 26
    assert output['distinct_source_obligations'] == 13
    assert output['release_certified'] is False
    (dest / 'review_triage.md').write_text('local change!')
    with pytest.raises(ValueError, match='different contents'):
        bundled.run(dest)
    assert (dest / 'review_triage.md').read_text() == 'local change!'
