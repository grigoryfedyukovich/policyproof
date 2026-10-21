"""Research-only source-role gap analysis; no corpus labels or inference shortcuts."""
from __future__ import annotations

import copy
import json
import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3l_role_scope import audit_one
from bench.b0plus_step3n_gap_diagnostics import analyze_one, load_reviewed, missing_options, run
from tests.test_b0plus_step3l_role_scope import a, lit, row, review


def test_direct_missing_is_hypothetical_not_new_fact():
    r = row(); x = review(r)
    old = copy.deepcopy(x)
    results = missing_options(x, a('is_worker', 'child'))
    assert results == [[lit('has_contract', 'child')]]
    assert x == old


def test_existing_contract_removes_gap():
    r = row(); x = review(r)
    x['facts'].append({'literal': lit('has_contract','child'),
                      'scenario_quote': 'signed up with an agency'})
    assert missing_options(x, a('is_worker','child')) == [[]]


def test_explicit_negative_blocks_hypothetical_positive():
    x = review(row())
    x['facts'].append({'literal': {'atom':a('has_contract','child'), 'positive':False},
                       'scenario_quote':'signed up with an agency'})
    assert missing_options(x, a('is_worker','child')) == []


def test_missing_goal_without_any_support_rule_not_invented():
    x = review(row())
    assert missing_options(x, a('has_contract','child')) == []  # not a licensed top-level goal
    x['rules'].clear()
    assert missing_options(x, a('is_worker','child')) == []


def test_nested_goal_minimal_leaf_sets_and_pruning():
    x = review(row())
    x['rules'].append({'source_fragment_id':'frag','source_quote':'agency worker may be someone with a contract',
                        'if_all':[lit('signed_up_with','child','agency')],
                        'then':lit('has_contract','child')})
    assert missing_options(x, a('is_worker','child')) == [[]]


def test_cyclic_rules_do_not_hypothesize_goal():
    x = review(row())
    x['rules'].append({'source_fragment_id':'frag','source_quote':'agency worker may be someone with a contract',
                        'if_all':[lit('is_worker','child')],
                        'then':lit('has_contract','child')})
    assert missing_options(x, a('is_worker','child')) == []


def test_positive_domain_and_core_consumer_is_evidence_anchored():
    r = row(); x = review(r)
    # Make participant relation a source-derived subgoal, used by a core rule.
    x['predicates'].append({'name':'core_payment','arg_kinds':['organization','person']})
    x['rules'][1] = {
      'source_fragment_id':'frag', 'source_quote':'agency worker may be someone with a contract',
      'if_all':[lit('signed_up_with','child','agency')],
      'then':lit('bound_payee','agency','child'),
    }
    x['rules'].append({'source_rule_id':'r-001','source_quote':'agency must pay its worker',
                       'if_all':[lit('is_worker','child'), lit('bound_payee','agency','child')],
                       'then':lit('core_payment','agency','child')})
    x['facts'].append({'literal':lit('has_contract','child'),
                       'scenario_quote':'signed up with an agency'})
    result = audit_one(r,x)
    actor=result['participant_binding_goals'][0]
    assert actor['status'] == 'annotated_positive'
    assert actor['core_clause_consumes_binding']
    assert actor['core_clause_anchored']
    assert result['all_role_goals_annotation_entailed']
    assert not result['release_certified']


def test_scenario_only_relation_not_anchored_by_core_consumer():
    r=row(); x=review(r)
    x['rules'][1]['if_all']=[lit('bound_payee','agency','child')]
    x['rules'][1]['then']=lit('signed_up_with','child','agency')
    x['facts'].append({'literal':lit('bound_payee','agency','child'),
                       'scenario_quote':'worked two jobs for them'})
    x['facts'].append({'literal':lit('has_contract','child'),
                       'scenario_quote':'signed up with an agency'})
    result=audit_one(r,x)
    assert result['participant_binding_goals'][0]['status']=='annotated_positive'
    assert not result['participant_binding_goals'][0]['core_clause_anchored']
    assert not result['all_role_goals_annotation_entailed']


def test_positive_exclusion_head_is_review_flag_not_negative_goal():
    r=row(); x=review(r)
    x['predicates'].append({'name':'excluded_from_worker','arg_kinds':['person']})
    x['rules'].append({'source_fragment_id':'frag',
                       'source_quote':'agency worker may be someone with a contract',
                       'if_all':[lit('signed_up_with','child','agency')],
                       'then':lit('excluded_from_worker','child')})
    report=analyze_one(r,x,None)
    assert len(report['positive_exclusion_review_flags'])==1
    assert report['source_applicability_certified'] is False
    assert report['release_certified'] is False


def test_output_fail_closed_on_bad_hash(tmp_path):
    r=row(); x=review(r)
    root=tmp_path/'e';root.mkdir()
    (root/'scope_obligations.json').write_text(json.dumps([r]))
    output=tmp_path/'compiled'; (output/'merged_reviews').mkdir(parents=True)
    x['step3j_evidence_sha256']='0'*64
    (output/'merged_reviews/synthetic__classical.json').write_text(json.dumps(x))
    (output/'step3l_checked').mkdir()
    (output/'step3l_checked/role_scope_results.json').write_text('[]')
    with pytest.raises(EvidenceError):
        run(root,output,tmp_path/'dest')


def test_structural_consumption_remains_unproved_without_facts():
    r=row(); x=review(r)
    x['predicates'].append({'name':'core_payment','arg_kinds':['organization','person']})
    x['rules'][1]={'source_fragment_id':'frag',
                   'source_quote':'agency worker may be someone with a contract',
                   'if_all':[lit('has_contract','child')],
                   'then':lit('bound_payee','agency','child')}
    x['rules'].append({'source_rule_id':'r-001','source_quote':'agency must pay its worker',
                       'if_all':[lit('is_worker','child'),lit('bound_payee','agency','child')],
                       'then':lit('core_payment','agency','child')})
    res=analyze_one(r,x,None)
    actor=[g for g in res['role_obligations'] if g['kind']=='actor'][0]
    assert actor['core_clause_structural_consumer'] is True
    assert actor['core_clause_consumes_binding'] is False
    assert actor['status']=='missing_prerequisite'
    assert res['joint_hypothetical_missing_sets'] == [[lit('has_contract','child')]]
    assert res['release_certified'] is False


def test_core_not_consumer_when_domain_not_required():
    r=row(); x=review(r)
    x['predicates'].append({'name':'core_payment','arg_kinds':['organization','person']})
    x['rules'][1]={'source_fragment_id':'frag',
                   'source_quote':'agency worker may be someone with a contract',
                   'if_all':[lit('signed_up_with','child','agency')],
                   'then':lit('bound_payee','agency','child')}
    x['rules'].append({'source_rule_id':'r-001','source_quote':'agency must pay its worker',
                       'if_all':[lit('bound_payee','agency','child')],
                       'then':lit('core_payment','agency','child')})
    res=analyze_one(r,x,None)
    actor=[g for g in res['role_obligations'] if g['kind']=='actor'][0]
    assert actor['core_clause_structural_consumer'] is False
