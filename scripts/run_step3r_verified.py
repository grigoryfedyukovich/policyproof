#!/usr/bin/env python3
"""Reproduce the supplied Step 3R six-report triage from bundled evidence.

No Downloads paths, prior working-directory state, web, or LLM are needed.
The audit is diagnostic and cannot certify source completeness or release answers.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'backend'))

EVIDENCE = ROOT / 'evidence' / 'step3r'
REQUIRED = (
    'step3j-results.zip',
    'step3p-semantic-sensitivity.zip',
    'policyproof-step3r-six-report-reviewed-evidence.zip',
)
REVIEW_ITEMS = ('dev-107', 'dev-136', 'dev-245')
MODES = ('classical', 'normal-case')
REVIEW_NAMES = {f'reviews/{item}__{mode}.json' for item in REVIEW_ITEMS for mode in MODES}


def verify_evidence() -> dict[str, Path]:
    manifest_path = EVIDENCE / 'MANIFEST.json'
    if not manifest_path.is_file():
        raise ValueError(f'Missing bundled manifest: {manifest_path}')
    manifest = json.loads(manifest_path.read_text(encoding='utf8'))
    if (manifest.get('format') != 'step3r-evidence-v1' or
        manifest.get('release_certified') is not False or
        set(manifest.get('inputs', {})) != set(REQUIRED)):
        raise ValueError('Invalid or incomplete Step 3R evidence manifest')
    sources = {}
    for name in REQUIRED:
        path = EVIDENCE / name
        if not path.is_file():
            raise ValueError(f'Missing bundled archive: {path}; reinstall the complete corrected repository ZIP')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != manifest['inputs'][name]:
            raise ValueError(f'Evidence SHA-256 mismatch: {name}; refuse to run')
        with zipfile.ZipFile(path) as bundle:
            if bundle.testzip() is not None:
                raise ValueError(f'ZIP CRC check failed: {name}')
        sources[name] = path
    return sources


def extract_review_json(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as bundle:
        names = set(bundle.namelist())
        if not REVIEW_NAMES.issubset(names):
            raise ValueError('Reviewed evidence archive is missing one or more of six review JSON files')
        actual_json = {n for n in names if n.startswith('reviews/') and n.endswith('.json')}
        if actual_json != REVIEW_NAMES:
            raise ValueError('Unexpected review JSON files in evidence archive')
        for name in sorted(REVIEW_NAMES):
            member = bundle.getinfo(name)
            if member.file_size > 1024 * 1024:
                raise ValueError(f'Oversized review: {name}')
            payload = bundle.read(member)
            json.loads(payload.decode('utf8'))
            (destination / Path(name).name).write_bytes(payload)


def fingerprint_tree(path: Path) -> dict[str, str]:
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.rglob('*') if p.is_file()}


def run(output: Path) -> Path:
    from bench.b0plus_step3r_review_triage import run as review_run
    source = verify_evidence()
    output = output.resolve()
    if output == ROOT or output == EVIDENCE or EVIDENCE in output.parents:
        raise ValueError('Refusing to write inside source evidence or repository root')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.step3r_verify_', dir=output.parent) as scratch:
        temp = Path(scratch)
        reviews = temp / 'reviews'
        extract_review_json(source['policyproof-step3r-six-report-reviewed-evidence.zip'], reviews)
        staged_output = temp / 'triage'
        result = review_run(source['step3j-results.zip'], source['step3p-semantic-sensitivity.zip'],
                            reviews, staged_output)
        if (result['source_reports'] != 6 or result['mode_specific_obligations'] != 26 or
            result['distinct_source_obligations'] != 13 or
            result['release_certified'] is not False or
            result['source_applicability_certified'] is not False or
            result['source_completeness_certified'] is not False):
            raise ValueError('Unexpected Step 3R result; refuse to publish')
        if output.exists():
            if not output.is_dir():
                raise ValueError(f'Output is not a directory: {output}')
            if fingerprint_tree(output) != fingerprint_tree(staged_output):
                raise ValueError(f'Output already exists with different contents: {output}. '
                                 'Pass --output with a new empty directory.')
            print(f'Already verified; identical results at: {output}')
        else:
            shutil.move(str(staged_output), str(output))
            print(f'Verified six reports; 26 reviewed obligations; 13 distinct anchors. Output: {output}')
        print('0 formal source-applicability certifications; 0 answer releases.')
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'b0plus-step3r-verified',
                        help='Output directory; default: <repository>/b0plus-step3r-verified')
    args = parser.parse_args()
    try:
        output = run(args.output)
    except (ValueError, OSError, zipfile.BadZipFile, KeyError, ImportError) as exc:
        print(f'Step 3R verification failed: {exc}', file=sys.stderr)
        return 1
    print(f'Report: {output / "review_triage.md"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
