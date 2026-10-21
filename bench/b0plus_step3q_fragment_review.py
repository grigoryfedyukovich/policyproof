#!/usr/bin/env python3
"""Step 3Q: scoped, evidence-bound review of NON-role source obligations.

The reviewer, not this script, judges whether a source passage could affect
an identified proof. Source quote and core quote inclusion check textual
provenance, never semantic accuracy or exhaustiveness. No releases.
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

SCHEMA = '1.0'
KINDS = {'core_source_scope_completeness', 'unsupported_fragment_relevance'}
FRAGMENT_CHOICES = {'irrelevant_with_explanation', 'potentially_material', 'unknown'}
CORE_CHOICES = {'no_missing_qualifier_identified', 'possible_missing_qualifier', 'unknown'}


def fail(message: str) -> None:
    raise EvidenceError(message)


def _unique_archive_json(location: Path, name: str) -> Any:
    if location.is_dir():
        matches = [location / name]
        if not matches[0].is_file():
            matches = list(location.rglob(name))
        if len(matches) != 1:
            fail(f'{name}: expected exactly one file')
        return json.loads(matches[0].read_text(encoding='utf-8'))
    with zipfile.ZipFile(location) as z:
        matches = [n for n in z.namelist() if not n.startswith('__MACOSX/') and
                   (n == name or n.endswith('/' + name))]
        if len(matches) != 1:
            fail(f'{name}: expected exactly one entry')
        return json.loads(z.read(matches[0]))


def _read_step3p(path: Path, rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    reports = _unique_archive_json(path, 'semantic_sensitivity.json')
    if not isinstance(reports, list):
        fail('Step 3P results must be a list')
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for report in reports:
        require_hash(report, 'Step 3P report')
        key = (report['item'], report['mode'])
        if key in index:
            fail('duplicate Step 3P report')
        if (report.get('release_certified') is not False or
            report.get('source_applicability_certified') is not False or
            report.get('semantic_decisions_verified') is not False):
            fail('Step 3P release/review flags changed')
        index[key] = report
    if set(index) != {(r['item'], r['mode']) for r in rows}:
        fail('Step 3P report cohort differs from Step 3J')
    for r in rows:
        if index[(r['item'], r['mode'])]['step3j_evidence_sha256'] != r['evidence_sha256']:
            fail('Step 3P hash does not bind Step 3J')
    return index


def _nonrole(row: dict[str, Any]) -> list[dict[str, Any]]:
    selected = [ob for ob in row['obligations'] if ob['kind'] in KINDS]
    if len({ob['obligation_id'] for ob in selected}) != len(selected):
        fail('duplicate non-role obligation')
    return selected


def _core_context(row: dict[str, Any]) -> list[dict[str, str]]:
    context = [{'rule_id': ob['source']['rule_id'], 'quote': ob['source']['quote']}
               for ob in row['obligations'] if ob['kind'] == 'core_source_scope_completeness']
    if len(context) != len(row['core_ids']) or {c['rule_id'] for c in context} != set(row['core_ids']):
        fail('source core quotes not bound to all replay-core IDs')
    return context


def create_template(row: dict[str, Any], step3p: dict[str, Any]) -> dict[str, Any]:
    cores = _core_context(row)
    entries = []
    for ob in _nonrole(row):
        entries.append({
            'obligation_id': ob['obligation_id'], 'kind': ob['kind'],
            'source_anchor_sha256': canonical_sha(ob['source']),
            'disposition': 'unreviewed',
            'source_excerpt': '', 'core_excerpt': '',
            'reason': '', 'required_repair': '',
        })
    return {
        'schema_version': SCHEMA, 'item': row['item'], 'mode': row['mode'],
        'step3j_evidence_sha256': row['evidence_sha256'],
        'step3p_evidence_sha256': step3p['evidence_sha256'],
        'review_status': 'unreviewed',
        'core_context': cores,
        'entries': entries,
        'limitations': 'Text anchors and reviewer judgments are not proof of full policy coverage.',
    }


def _source_quote(ob: dict[str, Any]) -> str:
    return ob['source']['quote']


def _validate_one(row: dict[str, Any], prior: dict[str, Any], doc: Any) -> dict[str, Any]:
    expected = create_template(row, prior)
    if not isinstance(doc, dict) or set(doc) != set(expected):
        fail('review schema has missing or extra fields')
    immutable = ('schema_version', 'item', 'mode', 'step3j_evidence_sha256',
                 'step3p_evidence_sha256', 'core_context')
    if any(doc[k] != expected[k] for k in immutable):
        fail('changed/stale evidence, source rule or core context')
    if doc['review_status'] not in ('unreviewed', 'analyst_reviewed'):
        fail('invalid review_status')
    if not isinstance(doc['limitations'], str):
        fail('limitations must be text')
    if not isinstance(doc['entries'], list) or len(doc['entries']) != len(expected['entries']):
        fail('incomplete or extra obligation reviews')
    core_quotes = [c['quote'] for c in expected['core_context']]
    accepted = []
    for ob, entry, blank in zip(_nonrole(row), doc['entries'], expected['entries']):
        if not isinstance(entry, dict) or set(entry) != set(blank) or any(
            entry[k] != blank[k] for k in ('obligation_id', 'kind', 'source_anchor_sha256')):
            fail('review entry reordered, mismatched, or invalid')
        disposition = entry['disposition']
        if ob['kind'] == 'unsupported_fragment_relevance':
            choices = FRAGMENT_CHOICES | {'unreviewed'}
        else:
            choices = CORE_CHOICES | {'unreviewed'}
        if disposition not in choices:
            fail('invalid disposition for obligation kind')
        if any(not isinstance(entry[k], str) for k in ('source_excerpt','core_excerpt','reason','required_repair')):
            fail('review evidence fields must be strings')
        if disposition == 'unreviewed':
            if any(entry[k] for k in ('source_excerpt','core_excerpt','reason','required_repair')):
                fail('unreviewed entry cannot carry a semantic verdict')
        else:
            if (not entry['source_excerpt'].strip() or
                entry['source_excerpt'] not in _source_quote(ob)):
                fail('review source excerpt is not verbatim from its bound source')
            if (not entry['core_excerpt'].strip() or
                not any(entry['core_excerpt'] in q for q in core_quotes)):
                fail('review core excerpt not verbatim from a replay-bound rule')
            if len(entry['reason'].strip()) < 24:
                fail('review reason requires an explicit explanation')
            if disposition in ('potentially_material', 'possible_missing_qualifier'):
                if len(entry['required_repair'].strip()) < 12:
                    fail('possibly material fragment requires a proposed repair or question')
            elif entry['required_repair']:
                fail('repair must be blank when no possible materiality is claimed')
        accepted.append(entry)
    if doc['review_status'] == 'unreviewed' and any(e['disposition'] != 'unreviewed' for e in accepted):
        fail('unreviewed pack contains decisions')
    if doc['review_status'] == 'analyst_reviewed' and any(e['disposition'] == 'unreviewed' for e in accepted):
        fail('reviewed pack contains unreviewed obligations; use unknown instead')
    result = {
        'schema_version': SCHEMA, 'item': row['item'], 'mode': row['mode'],
        'step3j_evidence_sha256': row['evidence_sha256'],
        'step3p_evidence_sha256': prior['evidence_sha256'],
        'review_sha256': canonical_sha(doc),
        'review_status': doc['review_status'],
        'nonrole_obligations': len(accepted),
        'reviewed_judgments': sum(e['disposition'] != 'unreviewed' for e in accepted),
        'judgments_claiming_irrelevance': sum(e['disposition'] == 'irrelevant_with_explanation' for e in accepted),
        'remaining_unresolved': sum(e['disposition'] in ('unknown','unreviewed','potentially_material','possible_missing_qualifier') for e in accepted),
        'source_completeness_certified': False,
        'source_applicability_certified': False, 'release_certified': False,
        'entries': accepted,
        'limitations': ('Verbatim excerpts prove only textual provenance. Human review is not '
                        'proof of semantic irrelevance or exhaustive governing-source coverage.'),
    }
    result['evidence_sha256'] = canonical_sha(result)
    return result


def _safe_name(row: dict[str, Any]) -> str:
    for k in ('item', 'mode'):
        v = row[k]
        if not isinstance(v, str) or not v or not all(c.isalnum() or c in '-_' for c in v):
            fail('unsafe item/mode filename')
    return f'{row["item"]}__{row["mode"]}.json'


def _load_reviews(folder: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not folder.is_dir():
        fail('review directory does not exist')
    actual = {p.name for p in folder.iterdir() if p.is_file() and p.suffix == '.json'}
    expected = {_safe_name(row) for row in rows}
    if actual != expected:
        fail('review files must cover exactly the Step 3J cohort')
    return {name: json.loads((folder / name).read_text(encoding='utf-8')) for name in expected}


def _cross_mode_consistency(rows: list[dict[str, Any]], reviews: dict[str, Any]) -> None:
    """Same anchored judgment must not vary solely with diagnostic mode."""
    observed: dict[tuple, tuple[str, str]] = {}
    for row in rows:
        doc = reviews[_safe_name(row)]
        if doc['review_status'] != 'analyst_reviewed':
            continue
        for ob, entry in zip(_nonrole(row), doc['entries']):
            key = (row['item'], row['original_source_sha256'], tuple(row['core_ids']),
                   ob['kind'], canonical_sha(ob['source']))
            val = (entry['disposition'], entry['source_excerpt'])
            if key in observed and observed[key] != val:
                fail('incompatible cross-mode source judgments')
            observed[key] = val


def _read_packs(rows: list[dict[str, Any]], prior: dict[tuple, dict], reviews: dict[str, Any]):
    results = []
    for row in rows:
        key = (row['item'], row['mode'])
        results.append(_validate_one(row, prior[key], reviews[_safe_name(row)]))
    _cross_mode_consistency(rows, reviews)
    return results


def run(evidence: Path, sensitivity: Path, output: Path, *, review_dir: Path | None = None) -> list[dict[str, Any]]:
    rows = load_step3j(evidence)
    p_index = _read_step3p(sensitivity, rows)
    dossiers = load_dossiers(evidence)
    if set(dossiers) != set(p_index):
        fail('missing/extra frozen replay dossiers')
    for row in rows:
        key = (row['item'], row['mode'])
        dossier = dossiers[key]
        if row['dossier_sha256'] != dossier['evidence_sha256']:
            fail('stale dossier hash')
        if row['original_source_sha256'] != dossier['source_sha256']:
            fail('stale original source hash')
        # Step 3J binds the Step 3I scenario hash to its verified dossier;
        # this downstream tool must not invent a different hashing scheme.
    for source in (evidence, sensitivity, review_dir):
        if source is not None and (output.resolve() == source.resolve() or
           (source.is_dir() and source.resolve() in output.resolve().parents)):
            fail('output overlaps an input')
    if output.exists() and any(output.iterdir()):
        fail('output directory must be empty')
    if review_dir is None:
        reviews = {_safe_name(r): create_template(r, p_index[(r['item'],r['mode'])]) for r in rows}
    else:
        reviews = _load_reviews(review_dir, rows)
    results = _read_packs(rows, p_index, reviews)
    output.mkdir(parents=True, exist_ok=True)
    review_out = output / 'review_templates'
    review_out.mkdir()
    for r in rows:
        name = _safe_name(r)
        if review_dir is None:
            (review_out / name).write_text(json.dumps(reviews[name], indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        dossier = dossiers[(r['item'],r['mode'])]
        prompts = ['# Step 3Q — Source relevance and core completeness review', '',
                   'These are independent human semantic decisions, not automated proof.',
                   'Do NOT use benchmark labels or presume unknown fragments irrelevant.',
                   'No answer may be released from a completed review.', '',
                   '## Frozen question', dossier.get('question_text') or '[not supplied]', '',
                   '## Frozen scenario', dossier.get('scenario_text') or '[not supplied]', '',
                   '## Replay-bound proof core']
        for core in _core_context(r):
            prompts += [f"### {core['rule_id']}", core['quote'], '']
        prompts += ['## Non-role obligations']
        for ob in _nonrole(r):
            prompts += [f"### {ob['obligation_id']} — {ob['kind']}", ob['question'],
                        ob['source']['quote'], '']
        prompts += ['## Output contract', 'Fill one JSON pack with source_excerpt and core_excerpt',
                    'copied verbatim from the respective anchored passages.',
                    'For each reviewed obligation set a disposition and a substantive reason.',
                    'Mark materiality concerns with a required_repair or explicit review question.',
                    'Set review_status=analyst_reviewed only when every non-role obligation has a',
                    'review judgment (unknown is an acceptable judgment).',
                    'Do not change source hashes, original annotations, frozen artifacts or release status.', '']
        (review_out / name.replace('.json','.prompt.txt')).write_text('\n'.join(prompts), encoding='utf-8')
    (output / 'fragment_review_results.json').write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    cols = ['item','mode','nonrole_obligations','reviewed_judgments','judgments_claiming_irrelevance',
            'remaining_unresolved','source_completeness_certified','release_certified']
    with (output / 'fragment_review_frontier.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for r in results:
            w.writerow({k: r[k] for k in cols})
    lines = ['# Step 3Q — Independent non-role source-fragment review', '',
             'Every report is bound to Step 3J and Step 3P; source fidelity and release remain **uncertified**.', '',
             '| Item | Mode | Non-role obligations | Judgments | Unresolved | Releases |',
             '|---|---|---:|---:|---:|---:|']
    for r in results:
        lines.append(f"| {r['item']} | {r['mode']} | {r['nonrole_obligations']} | "
                     f"{r['reviewed_judgments']} | {r['remaining_unresolved']} | 0 |")
    lines += ['', 'A judgment labelled irrelevant is **not** a formal irrelevance certificate;',
              'it must not clear a production policy_overlap gate. Typed role gaps remain unresolved.', '']
    (output / 'fragment_review_summary.md').write_text('\n'.join(lines), encoding='utf-8')
    return results


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence', required=True, type=Path)
    p.add_argument('--step3p', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--reviews', type=Path)
    args = p.parse_args()
    result = run(args.evidence, args.step3p, args.output, review_dir=args.reviews)
    print(f'Step 3Q: {len(result)} evidence-bound reports, '
          f'{sum(r["nonrole_obligations"] for r in result)} non-role obligations; 0 certifications, 0 releases')


if __name__ == '__main__':
    main()
