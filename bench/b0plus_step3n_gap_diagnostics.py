#!/usr/bin/env python3
"""Step 3N: structural core-use and hypothetical missing-premise diagnostics.

Requires a Step 3J evidence archive and Step 3M assembled reviewed results.
No annotations are rewritten and no absent fact is silently asserted. The
suggested premise sets are counterfactual *requirements*, never evidence.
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
from bench.b0plus_step3k_domain_bridge import load_dossiers, load_step3j
from bench.b0plus_step3l_role_scope import audit_one

MAX_RULES = 128
MAX_ALTERNATIVES = 128
MAX_MISSING = 16


def fail(msg: str) -> None:
    raise EvidenceError(msg)


def load_reviewed(location: Path) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load only the already assembled Step 3M reviews, with unique paths."""
    if location.is_dir():
        folder = location / 'merged_reviews'
        review_files = sorted(folder.glob('*.json')) if folder.is_dir() else []
        checked_file = location / 'step3l_checked' / 'role_scope_results.json'
        if not checked_file.is_file():
            fail('missing Step 3L checked output in Step 3M results')
        checks = json.loads(checked_file.read_text(encoding='utf-8'))
        entries = [(f.name, json.loads(f.read_text(encoding='utf-8'))) for f in review_files]
    else:
        with zipfile.ZipFile(location) as z:
            files = [n for n in z.namelist() if not n.startswith('__MACOSX/')]
            merged = [n for n in files if '/merged_reviews/' in n and n.endswith('.json')]
            checked = [n for n in files if n.endswith('/step3l_checked/role_scope_results.json')]
            if len(checked) != 1:
                fail('expected one Step 3L result list in Step 3M ZIP')
            entries = [(n.rsplit('/', 1)[-1], json.loads(z.read(n))) for n in merged]
            checks = json.loads(z.read(checked[0]))
    if not entries or not isinstance(checks, list):
        fail('missing assembled Step 3M reviews')
    reviews = {}
    for fname, data in entries:
        if not isinstance(data, dict):
            fail('invalid merged review')
        key = f"{data.get('item')}__{data.get('mode')}.json"
        if key != fname or key in reviews:
            fail('malformed or duplicate Step 3M merged review')
        reviews[key] = data
    prior = {}
    for c in checks:
        if not isinstance(c, dict):
            fail('invalid checked result')
        require_hash(c, 'Step 3L checked result')
        key = f"{c.get('item')}__{c.get('mode')}.json"
        if key in prior:
            fail('duplicate Step 3L result')
        prior[key] = c
    if set(prior) != set(reviews):
        fail('Step 3M review and Step 3L result sets differ')
    return reviews, prior


def lit_key(lit: dict[str, Any]) -> tuple[str, tuple[str, ...], bool]:
    a = lit['atom']
    return (a['predicate'], tuple(a['args']), lit['positive'])


def key_json(k: tuple[str, tuple[str, ...], bool]) -> dict[str, Any]:
    return {'atom': {'predicate': k[0], 'args': list(k[1])}, 'positive': k[2]}


def _prune(sets: list[frozenset], limit: int = MAX_ALTERNATIVES) -> list[frozenset]:
    ordered = sorted(set(sets), key=lambda s: (len(s), sorted(s)))
    kept = []
    for s in ordered:
        if len(s) > MAX_MISSING or any(k <= s for k in kept):
            continue
        kept.append(s)
        if len(kept) == limit:
            break
    return kept


def missing_options(review: dict[str, Any], goal: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Bounded minimal hypothetical leaf facts to establish a *positive* goal.

    This assumes reviewed Horn rules are correct solely for sensitivity testing.
    It is not a proposed refinement and does not infer unsupported predicates.
    """
    known = {lit_key(f['literal']) for f in review['facts']}
    rules = [(lit_key(r['then']), [lit_key(p) for p in r['if_all']])
             for r in review['rules'][:MAX_RULES]]
    desired = (goal['predicate'], tuple(goal['args']), True)

    def recurse(target: tuple, trail: frozenset) -> list[frozenset]:
        if target in known:
            return [frozenset()]
        if (target[0], target[1], not target[2]) in known or target in trail:
            return []
        candidates = [body for head, body in rules if head == target]
        if not candidates:
            return [frozenset((target,))]
        results = []
        for body in candidates:
            combined = [frozenset()]
            for premise in body:
                opts = recurse(premise, trail | {target})
                combined = _prune([x | y for x in combined for y in opts])
                if not combined:
                    break
            results.extend(combined)
        return _prune(results)

    # A missing goal is not a license to hypothesize the goal itself.
    if desired not in known and not any(head == desired for head, _ in rules):
        return []
    return [[key_json(k) for k in sorted(v)] for v in _prune(recurse(desired, frozenset()))]


def analyze_one(row: dict[str, Any], review: dict[str, Any], scenario: str | None) -> dict[str, Any]:
    checked = audit_one(row, review, scenario)  # exact quotes, types, IDs, hashes
    by_obligation = {g['obligation_id']: g for g in review['goals']}
    info = []
    for kind, name in (('domain_membership_goals', 'domain'), ('participant_binding_goals', 'actor')):
        for g in checked[kind]:
            atom = by_obligation[g['obligation_id']]['atom']
            info.append({
                'obligation_id': g['obligation_id'], 'kind': name,
                'status': g['status'],
                'source_definition_anchored': g.get('source_definition_anchored'),
                'core_clause_anchored': g.get('core_clause_anchored'),
                'core_clause_structural_consumer': g.get('core_clause_structural_consumer'),
                'core_clause_consumes_binding': g.get('core_clause_consumes_binding'),
                'hypothetical_missing_sets': missing_options(review, atom) if atom else [],
            })
    # Does an exclusion-labelled predicate occur only as a different, positive
    # head, rather than as an explicit negative of the domain membership?
    # This is a syntactic review flag, NOT natural-language interpretation.
    domain_goals = [by_obligation[g['obligation_id']]['atom']
                    for g in checked['domain_membership_goals']]
    positive_exclusions = []
    for i, r in enumerate(review['rules']):
        head = r['then']
        if (head['positive'] is True and
            (head['atom']['predicate'].startswith('excluded_') or
             head['atom']['predicate'].startswith('excluded_from_')) and
            any(h is not None and h != head['atom'] for h in domain_goals)):
            positive_exclusions.append({'rule_index': i,
                                        'predicate': head['atom']['predicate'],
                                        'warning': 'positive exclusion predicate is not logical negation of domain membership'})
    # A joint counterfactual is the union of hypothetical leaf assumptions
    # needed for *all* goal atoms at once. No leaf is added to the scenario.
    options = [g['hypothetical_missing_sets'] for g in info]
    joint = [frozenset()]
    for variants in options:
        converted = [frozenset(lit_key(l) for l in v) for v in variants]
        joint = _prune([x | y for x in joint for y in converted]) if converted else []
        if not joint:
            break
    joint_options = [[key_json(k) for k in sorted(v)] for v in joint] if info else []

    result = {
        'schema_version': '1.0', 'item': row['item'], 'mode': row['mode'],
        'step3j_evidence_sha256': row['evidence_sha256'],
        'annotation_sha256': canonical_sha(review),
        'role_obligations': info, 'joint_hypothetical_missing_sets': joint_options,
        'positive_exclusion_review_flags': positive_exclusions,
        'all_role_goals_annotation_entailed': checked['all_role_goals_annotation_entailed'],
        'unresolved_source_obligations': checked['unresolved_source_obligations'],
        'source_applicability_certified': False, 'release_certified': False,
        'limitations': 'Counterfactual leaves are not scenario facts; source semantic fidelity and negative exceptions remain unproved.',
    }
    result['evidence_sha256'] = canonical_sha(result)
    return result


def run(evidence: Path, reviewed: Path, dest: Path) -> list[dict[str, Any]]:
    if dest.exists() and any(dest.iterdir()):
        fail('output directory is nonempty; refusing overwrite')
    for inp in (evidence, reviewed):
        if dest.resolve() == inp.resolve() or (inp.is_dir() and inp.resolve() in dest.resolve().parents):
            fail('output overlaps an input')
    rows = load_step3j(evidence)
    dossiers = load_dossiers(evidence)
    reviews, prior = load_reviewed(reviewed)
    expected = {f"{r['item']}__{r['mode']}.json" for r in rows}
    if set(reviews) != expected:
        fail('assembled review set does not exactly cover Step 3J evidence')
    reports = []
    for row in rows:
        key = f"{row['item']}__{row['mode']}.json"
        dossier = dossiers.get((row['item'], row['mode']))
        if dossier is not None and dossier['evidence_sha256'] != row.get('dossier_sha256'):
            fail('dossier mismatch')
        report = analyze_one(row, reviews[key], dossier.get('scenario_text') if dossier else None)
        if prior[key]['annotation_sha256'] != report['annotation_sha256']:
            fail('assembled review hash does not match Step 3L checked result')
        # Previous Step 3L results had stricter producer-only anchoring. The
        # new consumer-side check may differ; base proof statuses must agree.
        for k in ('domain_membership_goals', 'participant_binding_goals'):
            old = [(g['obligation_id'], g['status']) for g in prior[key][k]]
            now = [(g['obligation_id'], g['status']) for g in audit_one(row, reviews[key],
                      dossier.get('scenario_text') if dossier else None)[k]]
            if old != now:
                fail('Step 3M checked statuses disagree with recomputed inference')
        reports.append(report)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / 'gap_diagnostics.json').write_text(json.dumps(reports, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    fields = ['item','mode','domain_goals','actor_goals','missing_goals','hypothetical_sets','structural_core_consumers','connected_actor_goals','joint_sets','exclusion_flags','releases']
    with (dest / 'gap_frontier.csv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for r in reports:
            goals = r['role_obligations']
            writer.writerow({'item':r['item'],'mode':r['mode'],
               'domain_goals':sum(g['kind']=='domain' for g in goals),
               'actor_goals':sum(g['kind']=='actor' for g in goals),
               'missing_goals':sum(g['status']!='annotated_positive' for g in goals),
               'hypothetical_sets':sum(len(g['hypothetical_missing_sets']) for g in goals),
               'structural_core_consumers':sum(g['core_clause_structural_consumer'] is True for g in goals),
               'connected_actor_goals':sum(g['core_clause_consumes_binding'] is True for g in goals),
               'joint_sets':len(r['joint_hypothetical_missing_sets']),
               'exclusion_flags':len(r['positive_exclusion_review_flags']), 'releases':0})
    lines = ['# Step 3N — Source-role premise gaps and core-consumer connectivity', '',
             'Hypothetical missing facts are **not** established scenario evidence.',
             'Syntactic exclusion flags require semantic review; no answer is released.', '',
             '| Item | Mode | Missing goals | Structural core consumer | Proved actor consumer | Exclusion flags |',
             '|---|---|---:|---:|---:|---:|']
    for r in reports:
        gs = r['role_obligations']
        lines.append(f"| {r['item']} | {r['mode']} | {sum(g['status']!='annotated_positive' for g in gs)} | {sum(g['core_clause_structural_consumer'] is True for g in gs)} | {sum(g['core_clause_consumes_binding'] is True for g in gs)} | {len(r['positive_exclusion_review_flags'])} |")
    for r in reports:
        if not r['role_obligations']:
            continue
        lines += ['', f"## {r['item']} — {r['mode']}", '']
        for g in r['role_obligations']:
            lines.append(f"- {g['kind']} `{g['obligation_id']}`: **{g['status']}**; "+
                         f"{len(g['hypothetical_missing_sets'])} minimal annotated-theory missing-premise set(s)")
            for s in g['hypothetical_missing_sets']:
                rendered = ', '.join(('' if p['positive'] else 'NOT ') +
                                      p['atom']['predicate']+'('+','.join(p['atom']['args'])+')' for p in s)
                lines.append('  - Hypothetical: '+(rendered or '[already entailed]'))
        if r['joint_hypothetical_missing_sets']:
            lines.append('- Joint minimal hypothetical leaf sets for both goals (not scenario facts):')
            for s in r['joint_hypothetical_missing_sets']:
                rendered = ', '.join(('' if p['positive'] else 'NOT ') +
                    p['atom']['predicate']+'('+','.join(p['atom']['args'])+')' for p in s)
                lines.append('  - '+(rendered or '[already entailed]'))
        if r['positive_exclusion_review_flags']:
            lines.append('- Source annotation has a positive exclusion predicate, not an explicit negative domain literal; manual semantic review required.')
    lines += ['', 'All reports: source_applicability_certified=false; release_certified=false.', '']
    (dest / 'gap_summary.md').write_text('\n'.join(lines), encoding='utf-8')
    return reports


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence', required=True, type=Path)
    p.add_argument('--reviewed', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    result = run(args.evidence, args.reviewed, args.output)
    print(f'Step 3N: {len(result)} evidence-bound reports; no source certification or release')


if __name__ == '__main__':
    main()
