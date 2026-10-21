"""Step 3P synthetic semantic-sensitivity and immutable frozen-evidence tests."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3l_role_scope import audit_one
from bench.b0plus_step3n_gap_diagnostics import analyze_one
from bench.b0plus_step3o_signed_exclusions import candidates
from bench.b0plus_step3p_semantic_sensitivity import enumerate_one, read_o, run
from tests.test_b0plus_step3o_signed_exclusions import example
from tests.test_b0plus_step3l_role_scope import lit


def fixture_chain():
    r, ann = example()
    diagnostic = analyze_one(r, ann, None)
    base = audit_one(r, ann)
    original = {g['obligation_id']: g['status'] for part in
                ('domain_membership_goals', 'participant_binding_goals') for g in base[part]}
    observed = {
        'item': r['item'], 'mode': r['mode'],
        'step3j_evidence_sha256': r['evidence_sha256'],
        'step3n_evidence_sha256': diagnostic['evidence_sha256'],
        'annotation_sha256': canonical_sha(ann),
        'baseline_goal_statuses': original,
        'diagnostic_goal_statuses': original,
        'changes_projected': 0,
        'candidates': [{**c, 'disposition': 'unreviewed'} for c in candidates(r, ann)],
        'source_applicability_certified': False, 'release_certified': False,
    }
    observed['evidence_sha256'] = canonical_sha(observed)
    return r, ann, diagnostic, observed


def _updated_chain(r, ann):
    d = analyze_one(r, ann, None)
    o = fixture_chain()[3]
    o['annotation_sha256'] = canonical_sha(ann)
    o['step3n_evidence_sha256'] = d['evidence_sha256']
    original = audit_one(r, ann)
    o['baseline_goal_statuses'] = {g['obligation_id']: g['status'] for part in
                                   ('domain_membership_goals', 'participant_binding_goals') for g in original[part]}
    o['diagnostic_goal_statuses'] = o['baseline_goal_statuses']
    o['candidates'] = [{**c, 'disposition':'unreviewed'} for c in candidates(r, ann)]
    o['evidence_sha256'] = canonical_sha({k:v for k,v in o.items() if k!='evidence_sha256'})
    return d, o


def _status(variant):
    return next(g['status'] for g in variant['goals'] if g['kind'] == 'domain')


def test_only_original_scenario_facts_are_used_and_no_release():
    r, ann, d, o = fixture_chain()
    before = copy.deepcopy(ann)
    result = enumerate_one(r, ann, d, o, None)
    assert len(result['hypotheses']) == 4
    assert all(v['valid'] for v in result['hypotheses'])
    assert all(_status(v) == 'missing_prerequisite' for v in result['hypotheses'])
    assert all(not v['release_certified'] for v in result['hypotheses'])
    assert not result['source_applicability_certified']
    assert ann == before


def test_guards_can_change_diagnostic_goals_without_any_new_facts():
    r, ann, _, _ = fixture_chain()
    ann['facts'].append({'literal': lit('has_contract', 'child'), 'scenario_quote': 'an agency'})
    d, o = _updated_chain(r, ann)
    result = enumerate_one(r, ann, d, o, None)
    assert _status(result['hypotheses'][0]) == 'missing_prerequisite'
    assert any(_status(v) == 'annotated_positive' for v in result['hypotheses'])
    assert all(v['release_certified'] is False for v in result['hypotheses'])


def test_signed_exclusion_can_produce_negative_or_conflict():
    r, ann, _, _ = fixture_chain()
    ann['facts'].extend([
        {'literal': lit('found_permanent_job', 'child'), 'scenario_quote': 'an agency'},
        {'literal': lit('has_contract', 'child'), 'scenario_quote': 'an agency'},
    ])
    d, o = _updated_chain(r, ann)
    result = enumerate_one(r, ann, d, o, None)
    statuses = {_status(v) for v in result['hypotheses']}
    assert statuses == {'missing_prerequisite', 'annotated_positive', 'annotated_negative', 'conflict'}
    assert result['semantic_decisions_verified'] is False


def test_rejects_stale_chain_and_edited_step3o_report():
    r, ann, d, o = fixture_chain()
    bad = copy.deepcopy(o)
    bad['annotation_sha256'] = '0' * 64
    with pytest.raises(EvidenceError, match='baseline diverges'):
        enumerate_one(r, ann, d, bad, None)
    bad = copy.deepcopy(o)
    bad['candidates'][0]['disposition'] = 'revise'
    with pytest.raises(EvidenceError, match='edited, stale'):
        enumerate_one(r, ann, d, bad, None)
    bad = copy.deepcopy(o)
    bad['baseline_goal_statuses'] = {}
    with pytest.raises(EvidenceError, match='baseline diverges'):
        enumerate_one(r, ann, d, bad, None)


def test_rejects_duplicate_report_and_certified_input(tmp_path: Path):
    _, _, _, o = fixture_chain()
    f = tmp_path / 'input.zip'
    with ZipFile(f,'w') as z:
        z.writestr('audit/signed_exclusion_results.json', json.dumps([o, o]))
    with pytest.raises(EvidenceError, match='duplicated'):
        read_o(f)
    o['release_certified'] = True
    o['evidence_sha256'] = canonical_sha({k:v for k,v in o.items() if k!='evidence_sha256'})
    with ZipFile(f,'w') as z:
        z.writestr('audit/signed_exclusion_results.json', json.dumps([o]))
    with pytest.raises(EvidenceError, match='certified'):
        read_o(f)


def test_read_o_rejects_hash_mismatch(tmp_path: Path):
    _, _, _, o = fixture_chain()
    o['item'] = 'tampered'
    f = tmp_path/'o.zip'
    with ZipFile(f, 'w') as z:
        z.writestr('dir/signed_exclusion_results.json', json.dumps([o]))
    with pytest.raises(EvidenceError):
        read_o(f)


def test_full_six_report_chain_when_archives_available(tmp_path: Path):
    base=Path('/mnt/data')
    paths = [base / name for name in ('step3j-results.zip', 'step3m-reviewed-results.zip',
                                      'step3n-gap-diagnostics.zip', 'step3o-signed-exclusions.zip')]
    if not all(p.is_file() for p in paths):
        pytest.skip('real cohort archives not installed')
    reports = run(*paths, tmp_path / 'out')
    assert len(reports) == 6
    assert sum(len(r['hypotheses']) for r in reports) == 20
    assert all(not v['all_role_goals_annotation_entailed']
               for r in reports for v in r['hypotheses'])
    assert all(not r['release_certified'] for r in reports)
    assert (tmp_path/'out'/'semantic_sensitivity.md').is_file()
    with pytest.raises(EvidenceError,match='empty'):
        run(*paths, tmp_path / 'out')
