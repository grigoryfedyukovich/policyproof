#!/usr/bin/env python3
"""Step 3R: consolidate evidence-bound analyst reviews across diagnostic modes.

Read-only research utility. It NEVER turns analyst judgments into a semantic
certificate and NEVER changes frozen artifacts or production gates.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3k_domain_bridge import load_step3j
from bench.b0plus_step3q_fragment_review import KINDS, run as verify_step3q


def fail(message: str) -> None:
    raise ValueError(message)


def consolidate(rows: list[dict[str, Any]], reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse ONLY source-identical obligations; never use gold labels.

    Step 3Q validation must have been performed before calling this on real data.
    Separate item/source/core/obligation type keys prevent accidental deduping.
    """
    evidence = {(r['item'], r['mode']): r for r in rows}
    seen = {(r['item'], r['mode']): r for r in reports}
    if len(seen) != len(reports) or len(evidence) != len(rows) or set(seen) != set(evidence):
        fail('report cohort mismatch or duplicate item/mode')
    grouped: dict[tuple, dict[str, Any]] = {}
    for key, source in sorted(evidence.items()):
        result = seen[key]
        if (result['step3j_evidence_sha256'] != source['evidence_sha256'] or
            result.get('release_certified') is not False or
            result.get('source_applicability_certified') is not False or
            result.get('source_completeness_certified') is not False):
            fail('stale binding or a release flag changed')
        obligations = [o for o in source['obligations'] if o['kind'] in KINDS]
        entries = result['entries']
        if len(entries) != len(obligations):
            fail('missing or extra reviewed obligations')
        for ob, entry in zip(obligations, entries):
            if (entry['obligation_id'] != ob['obligation_id'] or
                entry['kind'] != ob['kind'] or
                entry['source_anchor_sha256'] != canonical_sha(ob['source'])):
                fail('review/source obligation binding mismatch')
            group_key = (source['item'], source['original_source_sha256'],
                         tuple(source['core_ids']), ob['kind'], canonical_sha(ob['source']))
            if group_key not in grouped:
                grouped[group_key] = {
                    'item': source['item'], 'kind': ob['kind'],
                    'source_anchor_sha256': canonical_sha(ob['source']),
                    'core_rule_ids': list(source['core_ids']),
                    'source_quote': ob['source']['quote'],
                    'reviewer_disposition': entry['disposition'],
                    'reviewer_reason': entry['reason'],
                    'required_repair': entry['required_repair'],
                    'modes': [], 'obligation_ids': [],
                    'materiality_formally_proved': False,
                    'source_completeness_certified': False,
                    'source_applicability_certified': False,
                    'release_certified': False,
                }
            target = grouped[group_key]
            if (target['reviewer_disposition'] != entry['disposition'] or
                target['source_quote'] != ob['source']['quote']):
                fail('contradictory mode-specific source review')
            target['modes'].append(source['mode'])
            target['obligation_ids'].append(entry['obligation_id'])
    return sorted(grouped.values(), key=lambda r: (r['item'],r['kind'],r['source_anchor_sha256']))


def run(evidence: Path, sensitivity: Path, reviews: Path, output: Path) -> dict[str, Any]:
    if output.exists() and any(output.iterdir()):
        fail('output must be empty')
    # Step 3Q performs comprehensive digest, quote, completeness and mode checks.
    # Place its validated outputs inside ours without writing any input directory.
    staged = output / 'verified_step3q'
    for source in (evidence, sensitivity, reviews):
        if source.is_dir() and source.resolve() in output.resolve().parents:
            fail('output must not be inside source/reviews')
        if source.resolve() == output.resolve():
            fail('output cannot be an input')
    reports = verify_step3q(evidence, sensitivity, staged, review_dir=reviews)
    rows = load_step3j(evidence)
    groups = consolidate(rows, reports)
    expected = sum(r['nonrole_obligations'] for r in reports)
    actual = sum(len(g['modes']) for g in groups)
    if actual != expected:
        fail('consolidation lost or duplicated an obligation')
    reviewer_claims = Counter(g['reviewer_disposition'] for g in groups)
    out = {
        'schema_version': '1.0',
        'source_reports': len(reports),
        'mode_specific_obligations': expected,
        'distinct_source_obligations': len(groups),
        'reviewer_claim_counts_unique': dict(sorted(reviewer_claims.items())),
        'reviewer_findings_are_proofs': False,
        'source_completeness_certified': False,
        'source_applicability_certified': False,
        'release_certified': False,
        'entries': groups,
        'limitations': ('Analyst judgments alone cannot establish source-wide coverage or '
                        'formal irrelevance. No review may clear policy_overlap.'),
    }
    out['evidence_sha256'] = canonical_sha(out)
    (output / 'review_triage.json').write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
    fields = ['item','kind','reviewer_disposition','modes','source_anchor_sha256',
              'required_repair','release_certified']
    with (output / 'review_triage.csv').open('w', newline='', encoding='utf8') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        for group in groups:
            writer.writerow({field: ','.join(group[field]) if field=='modes' else group[field]
                             for field in fields})
    lines = [
        '# Step 3R — Mode-consolidated source review', '',
        f"Evidence-bound mode reports: **{len(reports)}**.",
        f"Mode-specific reviewed obligations: **{expected}**.",
        f"Distinct anchored source obligations: **{len(groups)}**.", '',
        '| Item | Unique obligations | Reviewer no-concern claims | Remaining concerns/unknown |',
        '|---|---:|---:|---:|',
    ]
    for item in sorted({g['item'] for g in groups}):
        its = [g for g in groups if g['item']==item]
        nonconcerns = sum(g['reviewer_disposition'] in ('irrelevant_with_explanation',
                            'no_missing_qualifier_identified') for g in its)
        lines.append(f'| {item} | {len(its)} | {nonconcerns} | {len(its)-nonconcerns} |')
    lines.extend(['', '**No source-fidelity or materiality certification was produced.**',
                  'Review conclusions are interpretations, not formal proofs. All answer '
                  'releases and production gates are unchanged.', ''])
    (output / 'review_triage.md').write_text('\n'.join(lines),encoding='utf8')
    return out


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--step3j',required=True,type=Path)
    parser.add_argument('--step3p',required=True,type=Path)
    parser.add_argument('--reviews',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    result=run(args.step3j,args.step3p,args.reviews,args.output)
    print(f"Step 3R: {result['mode_specific_obligations']} reviewed obligations; "
          f"{result['distinct_source_obligations']} unique source anchors; "
          '0 certifications, 0 releases')

if __name__=='__main__':
    main()
