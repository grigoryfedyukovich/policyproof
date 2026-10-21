#!/usr/bin/env python3
"""Step 3O: reviewed signed exclusions and non-converse guard sensitivity.

A source statement `if excluded, not a member` does NOT establish its
converse `if member, not excluded`. This tool reports possibly reversed guards
and lets an independent reviewer supply exact source excerpts before testing
an alternative *diagnostic* signed-Horn interpretation. It never edits the
assembled Step 3M review or production CAR and never releases any answer.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import zipfile
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError, require_hash
from bench.b0plus_step3k_domain_bridge import load_dossiers, load_step3j
from bench.b0plus_step3l_role_scope import audit_one
from bench.b0plus_step3n_gap_diagnostics import load_reviewed

SCHEMA = "1.0"
RELEASE_DISABLED = False


def fail(message: str) -> None:
    raise EvidenceError(message)


def _read_results(location: Path, basename: str) -> list[dict[str, Any]]:
    if location.is_dir():
        files = list(location.rglob(basename))
        if len(files) != 1:
            fail(f"expected one {basename} under Step 3N directory")
        data = json.loads(files[0].read_text(encoding="utf-8"))
    else:
        with zipfile.ZipFile(location) as z:
            files = [f for f in z.namelist() if not f.startswith('__MACOSX/')
                     and (f == basename or f.endswith('/' + basename))]
            if len(files) != 1:
                fail(f"expected one {basename} in Step 3N archive")
            data = json.loads(z.read(files[0]).decode('utf-8'))
    if not isinstance(data, list):
        fail('Step 3N data must be an array')
    for row in data:
        require_hash(row, 'Step 3N result')
        if row.get('source_applicability_certified') is not False or row.get('release_certified') is not False:
            fail('Step 3N archive unexpectedly certified an answer')
    return data


def load_inputs(evidence: Path, reviewed: Path, step3n: Path):
    rows = load_step3j(evidence)
    dossiers = load_dossiers(evidence)
    annotations, checked = load_reviewed(reviewed)
    diagnostics = _read_results(step3n, 'gap_diagnostics.json')
    keys = {f"{r['item']}__{r['mode']}.json" for r in rows}
    if keys != set(annotations) or keys != set(checked):
        fail('Step 3M assembled reviews do not exactly match Step 3J')
    indexed = {}
    for d in diagnostics:
        key = f"{d['item']}__{d['mode']}.json"
        if key in indexed:
            fail('duplicate Step 3N result')
        indexed[key] = d
    if keys != set(indexed):
        fail('Step 3N result set does not match the original six bound reports')
    for r in rows:
        key = f"{r['item']}__{r['mode']}.json"
        d = indexed[key]
        a = annotations[key]
        if (d.get('step3j_evidence_sha256') != r['evidence_sha256'] or
                d.get('annotation_sha256') != canonical_sha(a) or
                checked[key]['annotation_sha256'] != canonical_sha(a)):
            fail('Step 3N/Step 3M/Step 3J evidence chain mismatch')
        dossier = dossiers.get((r['item'], r['mode']))
        if dossier and dossier['evidence_sha256'] != r.get('dossier_sha256'):
            fail('dossier hash mismatch')
        # Re-check the original reviewed annotation before testing anything.
        base = audit_one(r, a, dossier.get('scenario_text') if dossier else None)
        if [(g['obligation_id'], g['status']) for k in ('domain_membership_goals', 'participant_binding_goals')
            for g in base[k]] != [(g['obligation_id'], g['status']) for k in ('domain_membership_goals', 'participant_binding_goals')
                                for g in checked[key][k]]:
            fail('original Step 3L status diverged from reviewed evidence')
    return rows, dossiers, annotations, indexed


def candidates(row: dict[str, Any], annotation: dict[str, Any]) -> list[dict[str, Any]]:
    domain = [g['atom'] for g in annotation['goals'] if g.get('atom') and
              any(o['obligation_id'] == g['obligation_id'] and
                  o['kind'] == 'source_defined_domain_membership' for o in row['obligations'])]
    out = []
    rules = annotation['rules']
    for i, rule in enumerate(rules):
        head = rule['then']
        if head['positive'] is not True:
            continue
        pred = head['atom']['predicate']
        if pred.startswith('excluded_') or pred.startswith('excluded_from_'):
            for goal in domain:
                if goal['args'] != head['atom']['args']:
                    continue
                out.append({
                    'kind': 'signed_exclusion', 'rule_index': i,
                    'target_atom': goal,
                    'source_quote': rule['source_quote'],
                    'source_anchor': {k: rule[k] for k in ('source_fragment_id','source_rule_id') if k in rule},
                    'original_head': head,
                    'antecedents': rule['if_all'],
                    'risk': 'positive exclusion label does not derive the negative domain literal',
                })
    # A positive membership rule with a separate NOT/non condition may be a
    # strengthened converse of an exclusion rule. This is a *name heuristic*
    # used only for review discovery, never as semantic evidence.
    if any(c['kind'] == 'signed_exclusion' for c in out):
        for i, rule in enumerate(rules):
            if rule['then']['positive'] is not True or rule['then']['atom'] not in domain:
                continue
            for j, premise in enumerate(rule['if_all']):
                pred = premise['atom']['predicate']
                if (premise['positive'] is True and
                    ('_not_' in pred or pred.startswith('not_') or pred.startswith('non_'))):
                    out.append({
                        'kind': 'possibly_overstrong_guard', 'rule_index': i, 'premise_index': j,
                        'target_atom': rule['then']['atom'], 'premise': premise,
                        'source_quote': rule['source_quote'],
                        'source_anchor': {k: rule[k] for k in ('source_fragment_id','source_rule_id') if k in rule},
                        'risk': 'absence of an exclusion is not automatically a necessary condition for positive membership',
                    })
    for entry in out:
        # IDs do not include mode, allowing cross-mode review agreement.
        entry['candidate_id'] = 'sem-' + canonical_sha({'item': row['item'], **entry})[:24]
    if len({c['candidate_id'] for c in out}) != len(out):
        fail('duplicate signed semantics review candidate')
    return out


def template(row: dict[str, Any], anno: dict[str, Any], step3n: dict[str, Any], cs: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        'schema_version': SCHEMA, 'item': row['item'], 'mode': row['mode'],
        'step3j_evidence_sha256': row['evidence_sha256'],
        'step3n_evidence_sha256': step3n['evidence_sha256'],
        'annotation_sha256': canonical_sha(anno),
        'decisions': [{'candidate_id': c['candidate_id'], 'disposition': 'unreviewed',
                       'source_excerpt': '', 'rationale': ''} for c in cs],
    }


def check_review(doc: Any, expected: dict[str, Any], cs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not isinstance(doc, dict) or set(doc) != set(expected) or any(
            doc.get(k) != v for k, v in expected.items() if k != 'decisions'):
        fail('wrong review schema or stale hash binding')
    if not isinstance(doc['decisions'], list) or len(doc['decisions']) != len(cs):
        fail('review must cover every candidate exactly once')
    by_id = {c['candidate_id']: c for c in cs}
    result = {}
    for d in doc['decisions']:
        if not isinstance(d, dict) or set(d) != {'candidate_id', 'disposition', 'source_excerpt', 'rationale'}:
            fail('malformed semantic review decision')
        cid = d['candidate_id']
        if cid not in by_id or cid in result:
            fail('unknown or repeated candidate')
        if d['disposition'] not in ('unreviewed','retain','revise'):
            fail('invalid disposition')
        if d['disposition'] == 'unreviewed':
            if d['source_excerpt'] or d['rationale']:
                fail('unreviewed decision contains semantic claims')
        else:
            if (not isinstance(d['source_excerpt'], str) or
                not d['source_excerpt'].strip() or
                d['source_excerpt'] not in by_id[cid]['source_quote'] or
                not isinstance(d['rationale'], str) or len(d['rationale'].strip()) < 12):
                fail('review needs exact bounded source excerpt and substantive rationale')
        result[cid] = d
    return result


def diagnostic_projection(annotation: dict[str, Any], cs: list[dict[str, Any]], decisions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    copy_ = copy.deepcopy(annotation)
    for c in cs:
        if decisions[c['candidate_id']]['disposition'] != 'revise':
            continue
        rule = copy_['rules'][c['rule_index']]
        if c['kind'] == 'signed_exclusion':
            rule['then'] = {'atom': copy.deepcopy(c['target_atom']), 'positive': False}
        else:
            idx = c['premise_index']
            if rule['if_all'][idx] != c['premise']:
                fail('stale guard projection')
            rule['if_all'].pop(idx)
            # Refuse projected unconditional membership rule: the existing
            # source-checker requires explicit antecedents, not assertions.
            if not rule['if_all']:
                fail('removal would create unconditional role inference')
    return copy_


def _safe_path(dest: Path, inputs: list[Path]) -> None:
    if dest.exists() and any(dest.iterdir()):
        fail('refusing to overwrite a nonempty output directory')
    dest_resolved = dest.resolve()
    for inp in inputs:
        r = inp.resolve()
        if r == dest_resolved or (inp.is_dir() and r in dest_resolved.parents):
            fail('output path overlaps evidence or reviews')


def run(evidence: Path, reviewed: Path, step3n: Path, dest: Path, decision_dir: Path | None = None) -> list[dict[str, Any]]:
    inp = [evidence, reviewed, step3n] + ([decision_dir] if decision_dir else [])
    _safe_path(dest, inp)
    rows, dossiers, annotations, diagnostics = load_inputs(evidence, reviewed, step3n)
    by_key = {}
    decisions_by_key = {}
    for row in rows:
        key = f"{row['item']}__{row['mode']}.json"
        cs = candidates(row, annotations[key])
        expected = template(row, annotations[key], diagnostics[key], cs)
        if decision_dir is None:
            doc = expected
        else:
            path = decision_dir / key
            if not path.is_file():
                fail(f'missing decision file {key}')
            doc = json.loads(path.read_text(encoding='utf-8'))
        decisions_by_key[key] = check_review(doc, expected, cs)
        by_key[key] = (row, cs, doc)
    if decision_dir is not None:
        actual = {p.name for p in decision_dir.iterdir() if p.is_file() and p.suffix == '.json'}
        if actual != set(by_key):
            fail('review decision files must exactly cover every item/mode')
    # Identical source interpretations must agree between modes. No silent
    # classical/normal-case split can turn an exclusion into membership.
    by_canonical: dict[tuple[str, str], str] = {}
    for row, cs, doc in by_key.values():
        for c in cs:
            d = decisions_by_key[f"{row['item']}__{row['mode']}.json"][c['candidate_id']]
            key = (row['item'], c['candidate_id'])
            if key in by_canonical and by_canonical[key] != d['disposition']:
                fail('cross-mode source semantic decisions disagree')
            by_canonical[key] = d['disposition']
    dest.mkdir(parents=True, exist_ok=True)
    tdir = dest / 'review_templates'
    tdir.mkdir()
    reports = []
    for key, (row, cs, doc) in by_key.items():
        (tdir / key).write_text(json.dumps(template(row, annotations[key], diagnostics[key], cs),
                                            indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        dossier = dossiers.get((row['item'], row['mode']))
        scenario = dossier.get('scenario_text') if dossier else None
        baseline = audit_one(row, annotations[key], scenario)
        projection = diagnostic_projection(annotations[key], cs, decisions_by_key[key])
        outcome = audit_one(row, projection, scenario)
        def flat(a):
            return {g['obligation_id']: g['status'] for k in ('domain_membership_goals','participant_binding_goals') for g in a[k]}
        report = {
            'schema_version': SCHEMA, 'item': row['item'], 'mode': row['mode'],
            'step3j_evidence_sha256': row['evidence_sha256'],
            'step3n_evidence_sha256': diagnostics[key]['evidence_sha256'],
            'annotation_sha256': canonical_sha(annotations[key]),
            'decision_sha256': canonical_sha(doc),
            'candidates': [{**c, 'disposition': decisions_by_key[key][c['candidate_id']]['disposition']} for c in cs],
            'baseline_goal_statuses': flat(baseline),
            'diagnostic_goal_statuses': flat(outcome),
            'changes_projected': sum(decisions_by_key[key][c['candidate_id']]['disposition'] == 'revise' for c in cs),
            'source_applicability_certified': False, 'release_certified': False,
            'limitations': 'Reviewed, text-anchored diagnostic alternative only. Quotes do not validate interpretation. No semantic change to Step 3M, source completeness, CAR or production outcomes.',
        }
        report['evidence_sha256'] = canonical_sha(report)
        reports.append(report)
    (dest / 'signed_exclusion_results.json').write_text(json.dumps(reports, indent=2, ensure_ascii=False)+'\n',encoding='utf-8')
    with (dest / 'signed_exclusion_frontier.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['item','mode','signed_exclusion_candidates','guard_converse_candidates','reviewed_revisions','goal_changes','source_certifications','releases'])
        w.writeheader()
        for r in reports:
            w.writerow({'item':r['item'],'mode':r['mode'],
                'signed_exclusion_candidates':sum(c['kind']=='signed_exclusion' for c in r['candidates']),
                'guard_converse_candidates':sum(c['kind']=='possibly_overstrong_guard' for c in r['candidates']),
                'reviewed_revisions':r['changes_projected'],
                'goal_changes':sum(r['baseline_goal_statuses'].get(k)!=v for k,v in r['diagnostic_goal_statuses'].items()),
                'source_certifications':0,'releases':0})
    lines=['# Step 3O — Signed exclusion semantics and converse-guard review','',
           'The analysis discovers *candidates*, not verified policy interpretations.','',
           '| Item | Mode | Exclusion candidates | Guard candidates | Reviewed diagnostic edits | Certified |',
           '|---|---|---:|---:|---:|---|']
    for r in reports:
        lines.append(f"| {r['item']} | {r['mode']} | {sum(c['kind']=='signed_exclusion' for c in r['candidates'])} | {sum(c['kind']=='possibly_overstrong_guard' for c in r['candidates'])} | {r['changes_projected']} | No |")
        if r['candidates']:
            lines += ['',f"## {r['item']} — {r['mode']}",'']
            for c in r['candidates']:
                lines.append(f"- `{c['candidate_id']}`: **{c['kind']}**; `{c['disposition']}` — {c['risk']}")
    lines += ['', 'No source/applicability certificates or answer releases. All projected changes are research-only.','',
              'Classical contraposition allows exclusion ⇒ ¬membership and membership ⇒ ¬exclusion,',
              'but neither creates positive evidence of ¬exclusion from missing scenario facts.',
              'Nor does the exclusion alone justify silently strengthening the antecedents of a separate positive membership rule.',
              'A positive exclusion flag is not a logically signed negative membership literal.','']
    (dest/'signed_exclusion_summary.md').write_text('\n'.join(lines),encoding='utf-8')
    return reports


def main() -> None:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence',type=Path,required=True)
    p.add_argument('--reviewed',type=Path,required=True)
    p.add_argument('--step3n',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--decisions',type=Path,default=None)
    args=p.parse_args()
    result=run(args.evidence,args.reviewed,args.step3n,args.output,args.decisions)
    print(f"Step 3O: {len(result)} evidence-bound reports; "
          f"{sum(len(r['candidates']) for r in result)} semantic review candidates; "
          "no source certifications or releases")

if __name__=='__main__':
    main()
