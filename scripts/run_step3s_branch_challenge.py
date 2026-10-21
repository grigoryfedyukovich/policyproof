#!/usr/bin/env python3
"""Reproduce fixed-input dev-136 branch checks using only bundled evidence."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'backend'))
from bench.b0plus_branch_challenge import analyze, render_report
from scripts.run_step3r_verified import fingerprint_tree


def run(output: Path) -> Path:
    output = output.resolve()
    evidence = ROOT / 'evidence'
    if output == ROOT or output == evidence or evidence in output.parents:
        raise ValueError('Output must not overwrite repository or bundled evidence')
    result = analyze()
    with tempfile.TemporaryDirectory(prefix='.branch_challenge_', dir=output.parent) as tmp:
        staged = Path(tmp) / 'results'
        staged.mkdir()
        (staged / 'branch_challenge.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        (staged / 'branch_challenge.md').write_text(render_report(result),encoding='utf8')
        if output.exists():
            if not output.is_dir() or fingerprint_tree(output) != fingerprint_tree(staged):
                raise ValueError(f'Existing output differs: {output}. Use --output with a new location.')
        else:
            shutil.move(str(staged), str(output))
    return output


def main() -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT/'b0plus-step3s-branch-challenge')
    args=p.parse_args()
    try:
        dest=run(args.output)
    except (ValueError,KeyError,TypeError,OSError,ImportError) as exc:
        print(f'Branch challenge failed: {exc}',file=sys.stderr)
        return 1
    print(f'5 frozen-input counterfactual conditions checked; zero certifications; report: {dest/"branch_challenge.md"}')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
