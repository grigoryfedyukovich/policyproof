"""Step 3O signed exclusion and non-converse regression tests."""
from __future__ import annotations

import copy
import json
import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3l_role_scope import audit_one
from bench.b0plus_step3o_signed_exclusions import (
    candidates, template, check_review, diagnostic_projection, run,
)
from tests.test_b0plus_step3l_role_scope import row, review, a, lit


def example():
    r=row()
    # Simulate a genuine source clause embedded in the source fragment.
    r['obligations'][2]['source']['quote'] += ' You are not a worker if employed permanently.'
    r['evidence_sha256']=canonical_sha({k:v for k,v in r.items() if k!='evidence_sha256'})
    ann=review(r)
    ann['predicates'] += [
        {'name':'placement_not_permanent','arg_kinds':['person']},
        {'name':'found_permanent_job','arg_kinds':['person']},
        {'name':'excluded_from_worker','arg_kinds':['person']},
    ]
    ann['rules'][0]['if_all'].append(lit('placement_not_permanent','child'))
    ann['rules'].append({
        'source_fragment_id':'frag',
        'source_quote':'You are not a worker if employed permanently.',
        'if_all':[lit('found_permanent_job','child')],
        'then':lit('excluded_from_worker','child'),
    })
    return r, ann


def test_no_automatic_source_semantics_or_inference():
    r, ann=example()
    snapshot=copy.deepcopy(ann)
    cs=candidates(r,ann)
    assert len(cs)==2
    assert {c['kind'] for c in cs}=={'signed_exclusion','possibly_overstrong_guard'}
    blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    decisions=check_review(blank,blank,cs)
    projected=diagnostic_projection(ann,cs,decisions)
    assert projected==ann==snapshot
    assert audit_one(r,projected)['domain_membership_goals'][0]['status']=='missing_prerequisite'


def test_reviewed_sign_flip_is_explicit_negative_not_positive_flag():
    r, ann=example()
    # A separately grounded hypothetical input tests the signed semantics.
    ann['facts'].append({'literal':lit('found_permanent_job','child'),
                         'scenario_quote':'signed up with an agency'})
    cs=candidates(r,ann)
    blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    choices=copy.deepcopy(blank)
    flip=next(c for c in cs if c['kind']=='signed_exclusion')
    for d in choices['decisions']:
        if d['candidate_id']==flip['candidate_id']:
            d.update(disposition='revise',source_excerpt='You are not a worker if employed permanently.',
                     rationale='The conditional clause explicitly denies worker membership.')
    decision=check_review(choices,blank,cs)
    out=diagnostic_projection(ann,cs,decision)
    assert out['rules'][-1]['then']=={'atom':a('is_worker','child'),'positive':False}
    assert audit_one(r,ann)['domain_membership_goals'][0]['status']=='missing_prerequisite'
    assert audit_one(r,out)['domain_membership_goals'][0]['status']=='annotated_negative'
    assert ann['rules'][-1]['then']['positive'] is True  # original remains untouched


def test_positive_and_signed_negative_produce_conflict_not_release():
    r,ann=example()
    ann['facts'] += [
        {'literal':lit('found_permanent_job','child'),'scenario_quote':'an agency'},
        {'literal':lit('has_contract','child'),'scenario_quote':'an agency'},
        {'literal':lit('placement_not_permanent','child'),'scenario_quote':'an agency'},
    ]
    cs=candidates(r,ann); blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    edited=copy.deepcopy(blank)
    for d in edited['decisions']:
        if next(c for c in cs if c['candidate_id']==d['candidate_id'])['kind']=='signed_exclusion':
            d.update(disposition='revise',source_excerpt='You are not a worker if employed permanently.',
                     rationale='Independent semantic interpretation adds explicit signed denial.')
    out=diagnostic_projection(ann,cs,check_review(edited,blank,cs))
    res=audit_one(r,out)
    assert res['domain_membership_goals'][0]['status']=='conflict'
    assert res['release_certified'] is False


def test_guard_removal_does_not_require_negated_exclusion_or_new_fact():
    r,ann=example()
    cs=candidates(r,ann); blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    edited=copy.deepcopy(blank)
    guard=next(c for c in cs if c['kind']=='possibly_overstrong_guard')
    for d in edited['decisions']:
        if d['candidate_id']==guard['candidate_id']:
            d.update(disposition='revise',source_excerpt='agency worker may be someone with a contract',
                     rationale='The source does not state non-permanence as a necessary antecedent.')
    out=diagnostic_projection(ann,cs,check_review(edited,blank,cs))
    assert [p['atom']['predicate'] for p in out['rules'][0]['if_all']]==['has_contract']
    assert len(ann['rules'][0]['if_all'])==2
    assert audit_one(r,out)['domain_membership_goals'][0]['status']=='missing_prerequisite'


def test_invalid_quote_and_stale_hash_rejected():
    r,ann=example(); cs=candidates(r,ann)
    blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    corrupt=copy.deepcopy(blank); corrupt['annotation_sha256']='0'*64
    with pytest.raises(EvidenceError,match='stale hash'):
        check_review(corrupt,blank,cs)
    corrupt=copy.deepcopy(blank)
    corrupt['decisions'][0].update(disposition='revise',source_excerpt='made up source',
                                   rationale='This rationale is long enough')
    with pytest.raises(EvidenceError,match='exact bounded'):
        check_review(corrupt,blank,cs)


def test_no_unconditional_role_from_guard_removal():
    r,ann=example()
    ann['rules'][0]['if_all']=[lit('placement_not_permanent','child')]
    cs=candidates(r,ann); blank=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    edited=copy.deepcopy(blank)
    for d in edited['decisions']:
        if next(c for c in cs if c['candidate_id']==d['candidate_id'])['kind']=='possibly_overstrong_guard':
            d.update(disposition='revise',source_excerpt='agency worker may be someone with a contract',
                     rationale='This is a suspicious reversal of source exception.')
    with pytest.raises(EvidenceError,match='unconditional'):
        diagnostic_projection(ann,cs,check_review(edited,blank,cs))


def test_review_cannot_omit_or_duplicate_candidates():
    r,ann=example(); cs=candidates(r,ann); t=template(r,ann,{'evidence_sha256':'snapshot'},cs)
    bad=copy.deepcopy(t);bad['decisions']=bad['decisions'][:1]
    with pytest.raises(EvidenceError,match='every candidate'):
        check_review(bad,t,cs)
    bad=copy.deepcopy(t);bad['decisions'][1]['candidate_id']=bad['decisions'][0]['candidate_id']
    with pytest.raises(EvidenceError,match='repeated'):
        check_review(bad,t,cs)


def test_no_named_exclusion_means_no_heuristic_necessity_removal():
    r,ann=example()
    ann['rules'].pop()
    assert candidates(r,ann)==[]



def test_complete_synthetic_evidence_chain_and_cross_mode_rejection(tmp_path):
    from bench.b0plus_step3n_gap_diagnostics import analyze_one
    pairs=[]
    for mode in ('classical','normal-case'):
        r, ann=example()
        r['mode']=mode
        r['evidence_sha256']=canonical_sha({k:v for k,v in r.items() if k!='evidence_sha256'})
        ann['mode']=mode
        ann['step3j_evidence_sha256']=r['evidence_sha256']
        pairs.append((r,ann))
    evidence=tmp_path/'evidence';evidence.mkdir()
    (evidence/'scope_obligations.json').write_text(json.dumps([r for r,_ in pairs]))
    reviewed=tmp_path/'reviewed';(reviewed/'merged_reviews').mkdir(parents=True)
    (reviewed/'step3l_checked').mkdir()
    step3n=tmp_path/'step3n';step3n.mkdir()
    checked=[]; diagnostics=[]
    for r,ann in pairs:
        key=f"{r['item']}__{r['mode']}.json"
        (reviewed/'merged_reviews'/key).write_text(json.dumps(ann))
        checked.append(audit_one(r,ann))
        diagnostics.append(analyze_one(r,ann,None))
    (reviewed/'step3l_checked/role_scope_results.json').write_text(json.dumps(checked))
    (step3n/'gap_diagnostics.json').write_text(json.dumps(diagnostics))
    out=tmp_path/'run'
    records=run(evidence,reviewed,step3n,out)
    assert len(records)==2
    assert (out/'review_templates/synthetic__classical.json').exists()
    assert all(not x['release_certified'] for x in records)
    original=(reviewed/'merged_reviews/synthetic__classical.json').read_text()

    decision_dir=tmp_path/'decisions';decision_dir.mkdir()
    for mode in ('classical','normal-case'):
        key=f'synthetic__{mode}.json'
        doc=json.loads((out/'review_templates'/key).read_text())
        decision_dir.joinpath(key).write_text(json.dumps(doc))
    revised=json.loads((decision_dir/'synthetic__classical.json').read_text())
    revised['decisions'][0].update(disposition='retain',
        source_excerpt='You are not a worker if employed permanently.',
        rationale='The text is not being revised in this independent pass.')
    (decision_dir/'synthetic__classical.json').write_text(json.dumps(revised))
    with pytest.raises(EvidenceError,match='cross-mode'):
        run(evidence,reviewed,step3n,tmp_path/'rejected',decision_dir)
    assert (reviewed/'merged_reviews/synthetic__classical.json').read_text()==original
