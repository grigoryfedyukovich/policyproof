#!/usr/bin/env python3
"""Step 3P: exhaustive bounded *hypothetical* sensitivity of Step 3O candidates.

No decision is made on behalf of a source reviewer. Every scenario hypothesis
reuses unchanged, quote-bound facts and reviewed rules, and records provenance.
This module must not certify source applicability or release benchmark answers.
"""
from __future__ import annotations

import argparse
import csv
import json
import zipfile
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError, require_hash
from bench.b0plus_step3l_role_scope import audit_one
from bench.b0plus_step3n_gap_diagnostics import missing_options
from bench.b0plus_step3o_signed_exclusions import (
    candidates, diagnostic_projection, load_inputs, template,
)

MAX_HYPOTHESES = 128  # 7 candidates maximum per report
SCHEMA = '1.0'


def fail(msg: str) -> None:
    raise EvidenceError(msg)


def read_o(location: Path) -> list[dict[str, Any]]:
    basename = 'signed_exclusion_results.json'
    if location.is_dir():
        matches = list(location.rglob(basename))
        if len(matches) != 1:
            fail('expected one Step 3O results JSON under input directory')
        data = json.loads(matches[0].read_text(encoding='utf-8'))
    else:
        with zipfile.ZipFile(location) as z:
            matches = [n for n in z.namelist() if not n.startswith('__MACOSX/') and
                       (n == basename or n.endswith('/' + basename))]
            if len(matches) != 1:
                fail('expected exactly one Step 3O results JSON in ZIP')
            data = json.loads(z.read(matches[0]).decode('utf-8'))
    if not isinstance(data, list) or not data:
        fail('Step 3O results missing')
    seen = set()
    for r in data:
        require_hash(r, 'Step 3O result')
        key = (r.get('item'), r.get('mode'))
        if key in seen:
            fail('duplicated Step 3O item and mode')
        seen.add(key)
        if r.get('release_certified') is not False or r.get('source_applicability_certified') is not False:
            fail('certified Step 3O input is not a diagnostic')
    return data


def _flat(checked: dict[str, Any]) -> dict[str, str]:
    return {g['obligation_id']: g['status'] for part in
            ('domain_membership_goals', 'participant_binding_goals') for g in checked[part]}


def _goal_details(checked: dict[str, Any], review: dict[str, Any]) -> list[dict[str, Any]]:
    named = {g['obligation_id']: g['atom'] for g in review['goals']}
    results = []
    for part in ('domain_membership_goals', 'participant_binding_goals'):
        for g in checked[part]:
            atom = named[g['obligation_id']]
            results.append({
                'obligation_id': g['obligation_id'],
                'kind': 'domain' if part == 'domain_membership_goals' else 'actor',
                'status': g['status'],
                'hypothetical_positive_missing_sets': missing_options(review, atom) if atom else [],
                'definition_anchor': g.get('source_definition_anchored'),
                'core_consumer_proved': g.get('core_clause_consumes_binding'),
            })
    return results


def enumerate_one(row: dict[str, Any], annotation: dict[str, Any],
                  diagnostic: dict[str, Any], o_report: dict[str, Any],
                  scenario: str | None) -> dict[str, Any]:
    """Require Step 3O's recorded original to agree with the current frozen inputs."""
    cs = candidates(row, annotation)
    original = audit_one(row, annotation, scenario)
    expected = template(row, annotation, diagnostic, cs)
    if (o_report['item'] != row['item'] or o_report['mode'] != row['mode'] or
        o_report['step3j_evidence_sha256'] != row['evidence_sha256'] or
        o_report['step3n_evidence_sha256'] != diagnostic['evidence_sha256'] or
        o_report['annotation_sha256'] != canonical_sha(annotation) or
        o_report['baseline_goal_statuses'] != _flat(original) or
        o_report['diagnostic_goal_statuses'] != _flat(original) or
        o_report.get('changes_projected') != 0):
        fail('Step 3O baseline diverges from the reviewed inputs')
    recorded = o_report['candidates']
    if len(recorded) != len(cs) or any(
            got != {**wanted, 'disposition': 'unreviewed'}
            for wanted, got in zip(cs, recorded)):
        fail('Step 3O contains edited, stale or reordered candidates')
    if len(cs) > 7 or (1 << len(cs)) > MAX_HYPOTHESES:
        fail('too many hypotheses; research-only enumeration must stay bounded')
    variants = []
    for mask in range(1 << len(cs)):
        chosen = [c['candidate_id'] for i, c in enumerate(cs) if mask & (1 << i)]
        # These are counterfactual flags, NOT reviewed source decisions.
        hypotheticals = {c['candidate_id']: {'disposition':
                         'revise' if c['candidate_id'] in chosen else 'retain'} for c in cs}
        try:
            projected = diagnostic_projection(annotation, cs, hypotheticals)
            if projected['facts'] != annotation['facts'] or projected['goals'] != annotation['goals']:
                fail('sensitivity projection attempted to rewrite scenario facts or role goals')
            result = audit_one(row, projected, scenario)
            goals = _goal_details(result, projected)
            error = None
        except EvidenceError as exc:
            # Invalid formal hypotheses are reported, never treated as releases.
            goals, error = [], str(exc)
        variants.append({
            'hypothesis_ids': chosen,
            'hypothesis_sha256': canonical_sha({'candidates': chosen, 'annotation_sha256': canonical_sha(annotation)}),
            'valid': error is None,
            'invalid_reason': error,
            'goals': goals,
            'all_role_goals_annotation_entailed': result['all_role_goals_annotation_entailed'] if error is None else False,
            'source_applicability_certified': False,
            'release_certified': False,
        })
    baseline = variants[0]
    if not baseline['valid'] or {g['obligation_id']: g['status'] for g in baseline['goals']} != _flat(original):
        fail('baseline hypothesis changed Step 3L result')
    baseline_by_id = {g['obligation_id']: g['status'] for g in baseline['goals']}
    for v in variants:
        v['changed_goal_count'] = sum(g['status'] != baseline_by_id[g['obligation_id']]
                                      for g in v['goals']) if v['valid'] else 0
    output = {
        'schema_version': SCHEMA, 'item': row['item'], 'mode': row['mode'],
        'step3j_evidence_sha256': row['evidence_sha256'],
        'step3n_evidence_sha256': diagnostic['evidence_sha256'],
        'step3o_evidence_sha256': o_report['evidence_sha256'],
        'annotation_sha256': canonical_sha(annotation),
        'candidate_ids': [c['candidate_id'] for c in cs],
        'baseline_goal_statuses': baseline_by_id,
        'hypotheses': variants,
        'semantic_decisions_verified': False,
        'source_applicability_certified': False,
        'release_certified': False,
        'limitations': 'Every nonbaseline hypothesis is unapproved and counterfactual. '
                       'Missing leaves are NOT scenario facts. Exact text anchors do not '
                       'establish source semantics, applicability, or completeness.',
    }
    output['evidence_sha256'] = canonical_sha(output)
    return output


def run(evidence: Path, reviewed: Path, step3n: Path, step3o: Path, output: Path) -> list[dict[str, Any]]:
    inputs = (evidence, reviewed, step3n, step3o)
    if output.exists() and any(output.iterdir()):
        fail('output must be an empty or absent directory')
    for source in inputs:
        if output.resolve() == source.resolve() or (source.is_dir() and source.resolve() in output.resolve().parents):
            fail('output directory overlaps evidence')
    rows, dossiers, annotations, diagnostics = load_inputs(evidence, reviewed, step3n)
    observed = read_o(step3o)
    indexed = {(r['item'], r['mode']): r for r in observed}
    if set(indexed) != {(r['item'], r['mode']) for r in rows}:
        fail('Step 3O report set differs from the frozen Step 3J cohort')
    results = []
    for row in rows:
        key = (row['item'], row['mode'])
        dossier = dossiers.get(key)
        results.append(enumerate_one(row, annotations[f'{key[0]}__{key[1]}.json'],
                                     diagnostics[f'{key[0]}__{key[1]}.json'],
                                     indexed[key], dossier.get('scenario_text') if dossier else None))
    output.mkdir(parents=True, exist_ok=True)
    (output / 'semantic_sensitivity.json').write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    columns = ('item','mode','candidates','variants','valid_variants','changed_variants',
               'variants_entailing_all_role_goals','all_variants_keep_goals_unresolved','role_goals','certifications','releases')
    with (output / 'semantic_sensitivity.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in results:
            vs = r['hypotheses']
            pos = sum(v['all_role_goals_annotation_entailed'] for v in vs)
            w.writerow(dict(item=r['item'],mode=r['mode'],candidates=len(r['candidate_ids']),
                            variants=len(vs),valid_variants=sum(v['valid'] for v in vs),
                            changed_variants=sum(v['changed_goal_count'] > 0 for v in vs),
                            variants_entailing_all_role_goals=pos,
                            all_variants_keep_goals_unresolved=(not pos if r['baseline_goal_statuses'] else 'not_applicable'),
                            role_goals=len(r['baseline_goal_statuses']), certifications=0,releases=0))
    md = ['# Step 3P — Unreviewed semantic hypotheses: exhaustive bounded sensitivity', '',
          'Every nonbaseline branch below is **hypothetical**, NOT a source-review approval.',
          'No new scenario fact is introduced; no production inference or release is changed.', '',
          '| Item | Mode | Candidates | Tested variants | Goal-changing variants | All role goals entailed |',
          '|---|---|---:|---:|---:|---:|']
    for r in results:
        vs = r['hypotheses']
        md.append(f"| {r['item']} | {r['mode']} | {len(r['candidate_ids'])} | {len(vs)} | "
                  f"{sum(v['changed_goal_count'] > 0 for v in vs)} | "
                  f"{sum(v['all_role_goals_annotation_entailed'] for v in vs)} |")
        if r['candidate_ids']:
            md += ['',f"## {r['item']} — {r['mode']}", '',
                   f"- Candidate IDs: {', '.join('`'+x+'`' for x in r['candidate_ids'])}"]
            for v in vs:
                md.append(f"- Hypothesis [{', '.join(v['hypothesis_ids']) or 'baseline'}]: "
                          f"{'invalid: '+v['invalid_reason'] if not v['valid'] else 'valid'}; "
                          f"{v['changed_goal_count']} changed goal(s); "
                          f"{sum(g['status'] == 'missing_prerequisite' for g in v['goals'])} missing-prerequisite goal(s)")
            maximal = vs[-1]
            if maximal['valid']:
                md += ['', '**Remaining positive-proof premises under the most permissive hypothesis (not evidence):**']
                for goal in maximal['goals']:
                    sets = goal['hypothetical_positive_missing_sets']
                    if goal['status'] == 'missing_prerequisite':
                        alternatives = [' + '.join(x['atom']['predicate'] for x in alt) or '(none)' for alt in sets]
                        md.append(f"- {goal['kind']} `{goal['obligation_id']}`: " +
                                  (' OR '.join('`'+a+'`' for a in alternatives) if alternatives else
                                   'no anchored positive proof path'))
    md += ['', 'Even if a hypothesis derives a goal, applicability remains uncertified.',
           'Do not turn hypothetical missing leaves into scenario facts or use this to score the 285-item corpus.', '']
    (output / 'semantic_sensitivity.md').write_text('\n'.join(md), encoding='utf-8')
    return results


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence', type=Path, required=True)
    p.add_argument('--reviewed', type=Path, required=True)
    p.add_argument('--step3n', type=Path, required=True)
    p.add_argument('--step3o', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    res = run(args.evidence, args.reviewed, args.step3n, args.step3o, args.output)
    print(f'Step 3P: {len(res)} evidence-bound reports; '
          f'{sum(len(r["hypotheses"]) for r in res)} hypothesis variants; '
          '0 source certifications, 0 releases')


if __name__ == '__main__':
    main()
