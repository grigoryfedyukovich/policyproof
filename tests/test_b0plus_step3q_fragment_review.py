from __future__ import annotations

import copy

import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3q_fragment_review import (
    create_template, _validate_one, _cross_mode_consistency, _read_packs,
)


CORE = 'You cannot pay by personal credit card.'
FRAG = 'A corporate card has a separate handling fee and is not a personal card.'


def row(mode='classical'):
    obligations = [
        {'obligation_id': 'scope-core', 'kind': 'core_source_scope_completeness',
         'question': 'Does the source core omit any material scope?',
         'source': {'rule_id': 'r-1', 'quote': CORE}},
        {'obligation_id': 'scope-frag', 'kind': 'unsupported_fragment_relevance',
         'question': 'Can this fragment affect this decision?',
         'source': {'fragment_id': 'overlap-1', 'quote': FRAG}},
        {'obligation_id': 'scope-domain', 'kind': 'source_defined_domain_membership',
         'source': {'fragment_id': 'overlap-1', 'definition': FRAG}},
    ]
    obj = {'schema_version': '1.0', 'item': 'synthetic-7', 'mode': mode,
           'core_ids': ['r-1'], 'obligations': obligations,
           'original_source_sha256': '9'*64, 'release_certified': False,
           'source_applicability_certified': False}
    obj['evidence_sha256'] = canonical_sha(obj)
    return obj


def prior(r):
    p = {'item': r['item'], 'mode': r['mode'],
         'step3j_evidence_sha256': r['evidence_sha256'],
         'release_certified': False, 'source_applicability_certified': False,
         'semantic_decisions_verified': False}
    p['evidence_sha256'] = canonical_sha(p)
    return p


def reviewed(r, p):
    doc = create_template(r, p)
    doc['review_status'] = 'analyst_reviewed'
    core, frag = doc['entries']
    core.update(disposition='no_missing_qualifier_identified', source_excerpt=CORE,
                core_excerpt=CORE, reason='No additional qualifier identified in the examined quotation.')
    frag.update(disposition='irrelevant_with_explanation', source_excerpt='A corporate card',
                core_excerpt='personal credit card',
                reason='This clause describes corporate-card charges, rather than payment using a personal credit card.')
    return doc


def test_defaults_unreviewed():
    r = row(); p = prior(r)
    out = _validate_one(r, p, create_template(r, p))
    assert out['nonrole_obligations'] == 2
    assert out['reviewed_judgments'] == 0
    assert out['remaining_unresolved'] == 2
    assert out['release_certified'] is False


def test_reviewed_irrelevance_is_not_certification():
    r = row(); p = prior(r)
    out = _validate_one(r, p, reviewed(r,p))
    assert out['reviewed_judgments'] == 2
    assert out['judgments_claiming_irrelevance'] == 1
    assert out['remaining_unresolved'] == 0
    assert out['source_completeness_certified'] is False
    assert out['release_certified'] is False


@pytest.mark.parametrize('mutation', ['wrong_digest','fabricated_quote','fabricated_core',
                                      'short_reason','incomplete','unknown_status',
                                      'reordered','actor_extra'])
def test_fail_closed(mutation):
    r=row();p=prior(r);d=reviewed(r,p)
    if mutation == 'wrong_digest': d['step3j_evidence_sha256']='a'*64
    if mutation == 'fabricated_quote': d['entries'][1]['source_excerpt']='made-up text'
    if mutation == 'fabricated_core': d['entries'][1]['core_excerpt']='other action'
    if mutation == 'short_reason': d['entries'][1]['reason']='because'
    if mutation == 'incomplete': d['entries'].pop()
    if mutation == 'unknown_status': d['entries'][0]['disposition']='complete'
    if mutation == 'reordered': d['entries'].reverse()
    if mutation == 'actor_extra': d['entries'].append({'obligation_id':'scope-domain'})
    with pytest.raises(EvidenceError): _validate_one(r,p,d)


def test_material_requires_repair():
    r=row();p=prior(r);d=reviewed(r,p)
    d['entries'][1].update(disposition='potentially_material', required_repair='')
    with pytest.raises(EvidenceError): _validate_one(r,p,d)
    d['entries'][1]['required_repair']='Check if source exception governs card types.'
    out=_validate_one(r,p,d)
    assert out['remaining_unresolved']==1


def test_unreviewed_pack_cannot_claim_reviewed_entry():
    r=row();p=prior(r);d=reviewed(r,p)
    d['review_status']='unreviewed'
    with pytest.raises(EvidenceError): _validate_one(r,p,d)


def test_cross_mode_conflict_rejected():
    a,b=row('classical'),row('normal-case')
    pa,pb=prior(a),prior(b)
    da,db=reviewed(a,pa),reviewed(b,pb)
    db['entries'][1].update(disposition='unknown')
    reviews={'synthetic-7__classical.json':da,'synthetic-7__normal-case.json':db}
    with pytest.raises(EvidenceError): _read_packs([a,b],{('synthetic-7','classical'):pa,('synthetic-7','normal-case'):pb},reviews)


def test_different_modes_consistent_pass():
    a,b=row('classical'),row('normal-case')
    pa,pb=prior(a),prior(b)
    reviews={'synthetic-7__classical.json':reviewed(a,pa),
             'synthetic-7__normal-case.json':reviewed(b,pb)}
    result=_read_packs([a,b],{('synthetic-7','classical'):pa,('synthetic-7','normal-case'):pb},reviews)
    assert len(result)==2


def test_core_cannot_be_deemed_irrelevant():
    r=row();p=prior(r);d=reviewed(r,p)
    d['entries'][0]['disposition']='irrelevant_with_explanation'
    with pytest.raises(EvidenceError): _validate_one(r,p,d)


def _create_input_pair(tmp_path):
    import json
    from bench.b0plus_step3q_fragment_review import run
    base = tmp_path / 'step3j'; base.mkdir()
    sens = tmp_path / 'step3p'; sens.mkdir()
    r = row()
    dossier = {'item': r['item'], 'mode': r['mode'], 'scenario_text': 'Someone tried a personal card.',
               'question_text': 'May the person use a personal card?', 'source_sha256':'9'*64}
    dossier['evidence_sha256'] = canonical_sha(dossier)
    r['dossier_sha256'] = dossier['evidence_sha256']
    r['evidence_sha256'] = canonical_sha({k:v for k,v in r.items() if k!='evidence_sha256'})
    pp=prior(r)
    (base/'scope_obligations.json').write_text(json.dumps([r]))
    (base/'core_dossiers.json').write_text(json.dumps([dossier]))
    (sens/'semantic_sensitivity.json').write_text(json.dumps([pp]))
    return base, sens


def test_end_to_end_synthetic_pack_and_results(tmp_path):
    import json
    from bench.b0plus_step3q_fragment_review import run
    base, sens = _create_input_pair(tmp_path)
    result=run(base,sens,tmp_path/'out')
    assert len(result)==1 and result[0]['nonrole_obligations']==2
    files=list((tmp_path/'out'/'review_templates').iterdir())
    assert len(files)==2
    assert (tmp_path/'out'/'fragment_review_frontier.csv').is_file()
    assert (tmp_path/'out'/'fragment_review_summary.md').is_file()
    with pytest.raises(EvidenceError): run(base,sens,tmp_path/'out')


def test_end_to_end_rejects_tampered_step3p(tmp_path):
    import json
    from bench.b0plus_step3q_fragment_review import run
    base, sens = _create_input_pair(tmp_path)
    file=sens/'semantic_sensitivity.json'
    reports=json.loads(file.read_text())
    reports[0]['step3j_evidence_sha256']='f'*64
    file.write_text(json.dumps(reports))
    with pytest.raises(EvidenceError): run(base,sens,tmp_path/'out')


def test_end_to_end_rejects_wrong_dossier_binding(tmp_path):
    import json
    from bench.b0plus_step3q_fragment_review import run
    base, sens = _create_input_pair(tmp_path)
    file=base/'scope_obligations.json'
    reports=json.loads(file.read_text())
    reports[0]['dossier_sha256']='f'*64
    reports[0]['evidence_sha256']=canonical_sha({k:v for k,v in reports[0].items() if k!='evidence_sha256'})
    file.write_text(json.dumps(reports))
    # Step 3P's older digest now mismatches, as it must.
    with pytest.raises(EvidenceError): run(base,sens,tmp_path/'out')
