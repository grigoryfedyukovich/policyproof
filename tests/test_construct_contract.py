"""Source coverage, factual lowering and end-to-end contract controls."""
import json

import pytest
from app.dsl.ast import Expr
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import construct_service, route_service
from app.translation.construct_compiler import lower_constructs, semantic_hash, source_units
from app.translation.decision import Citation, Observation, refs

from bench import route_measurement as measurement
from bench.construct_controls import fixture, offline_example, run_controls
from bench.source_decision import consume_route_phases


def valid(raw, public=None, goal=None):
    if public is None:
        public, goal, _, _ = fixture()
    return construct_service.validate_response("policy", public, raw, goal)


def test_source_units_preserve_raw_offsets_blank_lines_and_parent_headings():
    text = "# Outer\n\n<h2>Inner</h2>\n<p>A &amp; B.</p>\n"
    units = source_units(text)
    assert len(units) == 3
    assert [u['citation']['quote'] for u in units] == ["# Outer", "<h2>Inner</h2>", "<p>A &amp; B.</p>"]
    assert len(units[-1]['headings']) == 2
    for unit in units:
        Citation.model_validate(unit['citation']).check(text)


@pytest.mark.parametrize("defect", ["missing", "duplicate", "invented", "wrong_relation", "wrong_owner", "wrong_guard", "irrelevant_with_binding", "missing_binding", "wrong_unsupported"])
def test_inventory_rejects_missing_and_inconsistent_construct_coverage(defect):
    _, _, policy, _ = fixture()
    raw = policy.model_dump(mode="json")
    if defect == "missing":
        raw['units'].pop()
    elif defect == "duplicate":
        raw['units'].append(raw['units'][0])
    elif defect == "invented":
        raw['units'][0]['unit_ids'] = ['u9999']
    elif defect == "wrong_relation":
        raw['units'][3]['bindings'][0]['kind'] = 'sufficient'
    elif defect == "wrong_owner":
        raw['units'][3]['bindings'][0]['owner_id'] = 'route:qualified_route'
    elif defect == "wrong_guard":
        raw['units'][2]['bindings'][1]['condition_id'] = 'guard_active'
    elif defect == "irrelevant_with_binding":
        raw['units'][2]['disposition'] = 'irrelevant'
    elif defect == "missing_binding":
        raw['units'][2]['bindings'].pop()
    elif defect == "wrong_unsupported":
        raw['units'][2]['disposition'] = 'unsupported'
    with pytest.raises(ValueError):
        valid(raw)


def test_fact_definitions_expand_to_observable_numeric_and_boolean_conditions():
    public, goal, policy, scenario = fixture({'registered': True, 'age': 18, 'local': True, 'suspended': False})
    lowered = lower_constructs(public, goal, policy)
    assert {s['symbol_id'] for s in lowered.primitive_facts} == {'registered', 'age', 'local', 'active', 'suspended'}
    assert 'qualified' not in {s.symbol_id for s in lowered.theory.symbols}
    guard = lowered.theory.routes[0].prerequisites[0]
    assert refs(guard.assertion) == {'registered', 'age'}
    assert policy.definitions[0].evidence[0] in guard.evidence
    response = construct_service.request_for('scenario', public, goal, policy)
    assert set(response['payload']) == {'scenario', 'facts'}
    assert all(s['kind'] == 'fact' and s['symbol_id'] != 'allowed' for s in response['payload']['facts'])
    result = construct_service.decide_routes(public, goal, policy, scenario)
    assert result['answer'] == 'conditional'
    assert {tuple(b['required_facts']) for b in result['conditional_branches']} == {('active',)}
    assert not result['conditional_search_truncated']


def test_whole_construct_condition_hints_preserve_executable_meaning():
    public, goal, policy, scenario = fixture({'registered': True, 'age': 18, 'local': True, 'suspended': False})
    raw = policy.model_dump(mode='json')
    binding = raw['units'][3]['bindings'][0]
    raw['units'][3]['bindings'] += [
        {**binding, 'condition_id': 'guard_active'},
        {**binding, 'condition_id': 'unused_component_hint'},
    ]
    accepted = valid(raw, public, goal)
    assert lower_constructs(public, goal, accepted).theory == lower_constructs(public, goal, policy).theory
    assert construct_service.decide_routes(public, goal, accepted, scenario)['answer'] == construct_service.decide_routes(public, goal, policy, scenario)['answer']
    assert accepted.model_dump(mode='json') == raw


def test_identical_source_binding_duplicates_still_fail():
    _, _, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    raw['units'][3]['bindings'].append(dict(raw['units'][3]['bindings'][0]))
    with pytest.raises(ValueError, match='duplicate source unit binding'):
        valid(raw)


@pytest.mark.parametrize('defect', ['owner', 'relation', 'evidence_unit'])
def test_condition_hints_cannot_repair_wrong_construct_identity_or_evidence(defect):
    _, _, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    binding = raw['units'][3]['bindings'][0]
    binding['condition_id'] = 'guard_active'
    if defect == 'owner':
        binding['owner_id'] = 'requirement:unknown'
    elif defect == 'relation':
        binding['kind'] = 'sufficient'
    else:
        raw['units'][0].update(disposition='structured', bindings=[dict(binding)])
    with pytest.raises(ValueError):
        valid(raw)


def test_grouped_irrelevant_units_retain_exact_once_coverage():
    public, goal, policy, _ = fixture()
    public = public.model_copy(update={'policy_text': public.policy_text + '\nContact information.\nPublication date.'})
    raw = policy.model_dump(mode='json')
    raw['units'][0]['unit_ids'] += ['u0006', 'u0007']
    accepted = valid(raw, public, goal)
    assert lower_constructs(public, goal, accepted).coverage['dispositions']['irrelevant'] == 3
    raw['units'][1]['unit_ids'].append('u0007')
    with pytest.raises(ValueError, match='duplicate source unit'):
        valid(raw, public, goal)


def test_semantic_fingerprint_preserves_grounding_card_meanings():
    public, goal, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    raw['facts'][0]['observation_question'] = 'Has registration expired?'
    changed = valid(raw, public, goal)
    assert semantic_hash(public, goal, changed) != semantic_hash(public, goal, policy)


@pytest.mark.parametrize('defect', ['cycle', 'decision_dependency', 'one_way', 'missing_definition', 'missing_card', 'bad_sort', 'bad_units'])
def test_invalid_fact_definitions_never_become_observations(defect):
    _, _, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    if defect == 'cycle':
        raw['definitions'][0]['expression'] = Expr.ref('qualified').model_dump(mode='json')
    elif defect == 'decision_dependency':
        raw['definitions'][0]['expression'] = Expr.ref('allowed').model_dump(mode='json')
    elif defect == 'one_way':
        raw['definitions'][0]['relation'] = 'sufficient'
    elif defect == 'missing_definition':
        raw['definitions'] = []
    elif defect == 'missing_card':
        raw['facts'].pop()
    elif defect == 'bad_sort':
        raw['definitions'][0]['expression'] = Expr.ref('age').model_dump(mode='json')
    elif defect == 'bad_units':
        raw['definitions'][0]['expression'] = Expr(op='ge', left=Expr.ref('age'), right=Expr.ref('distance')).model_dump(mode='json')
        raw['symbols'].append({**raw['symbols'][-1], 'symbol_id': 'distance', 'unit': 'metres'})
        raw['facts'].append({**raw['facts'][1], 'symbol_id': 'distance'})
        raw['units'][1]['bindings'].append({'kind': 'fact', 'owner_id': 'fact:distance', 'condition_id': None})
    with pytest.raises(ValueError):
        valid(raw)


def test_shared_definition_dag_and_expansion_budget():
    public, goal, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    raw['definitions'][0]['expression'] = Expr(op='and', args=(Expr.ref('registered'), Expr.ref('registered'))).model_dump(mode='json')
    for i in range(13):
        previous = 'qualified' if i == 0 else 'd' + str(i - 1)
        sid = 'd' + str(i)
        raw['symbols'].append({**raw['symbols'][0], 'symbol_id': sid})
        raw['facts'].append({**raw['facts'][2], 'symbol_id': sid})
        definition = {**raw['definitions'][0], 'definition_id': sid + '_definition', 'symbol_id': sid,
                      'expression': Expr(op='and', args=(Expr.ref(previous), Expr.ref(previous))).model_dump(mode='json')}
        raw['definitions'].append(definition)
        raw['units'][1]['bindings'].extend([{'kind': 'fact', 'owner_id': 'fact:' + sid, 'condition_id': None},
            {'kind': 'definition', 'owner_id': 'definition:' + sid + '_definition', 'condition_id': None}])
    with pytest.raises(ValueError, match='4096'):
        valid(raw, public, goal)


def test_multilevel_definition_dag_preserves_transitive_provenance():
    public, goal, policy, scenario = fixture({'registered': True, 'age': 18, 'local': True, 'active': True, 'suspended': False})
    text = 'Ready means qualified and local.'
    public = public.model_copy(update={'policy_text': public.policy_text + '\n' + text})
    citation = Citation(start=public.policy_text.index(text), end=len(public.policy_text), quote=text)
    raw = policy.model_dump(mode='json')
    raw['symbols'].append({**raw['symbols'][0], 'symbol_id': 'ready'})
    raw['facts'].append({'symbol_id': 'ready', 'role': 'derived', 'observation_question': None, 'evidence': [citation.model_dump(mode='json')]})
    raw['definitions'].insert(0, {'definition_id': 'ready_definition', 'symbol_id': 'ready', 'relation': 'equivalent',
        'expression': Expr(op='and', args=(Expr.ref('qualified'), Expr.ref('local'))).model_dump(mode='json'),
        'evidence': [citation.model_dump(mode='json')], 'heading_scope': raw['definitions'][0]['heading_scope'], 'interpretation': 'Second factual definition.'})
    raw['units'].append({'unit_ids': ['u0006'], 'disposition': 'structured', 'reason': 'Global definition.',
        'bindings': [{'kind': 'fact', 'owner_id': 'fact:ready'}, {'kind': 'definition', 'owner_id': 'definition:ready_definition'}]})
    raw['routes'][0]['prerequisites'][0]['assertion'] = Expr.ref('ready').model_dump(mode='json')
    accepted = valid(raw, public, goal)
    lower = lower_constructs(public, goal, accepted)
    assert refs(lower.theory.routes[0].prerequisites[0].assertion) == {'registered', 'age', 'local'}
    assert citation in lower.theory.routes[0].prerequisites[0].evidence
    assert construct_service.decide_routes(public, goal, accepted, scenario)['answer'] == 'yes'


@pytest.mark.parametrize('sid', ['qualified', 'allowed', 'undeclared'])
def test_scenario_cannot_assert_derived_normative_or_hidden_symbols(sid):
    public, goal, policy, _ = fixture()
    observation = Observation(assertion=Expr.ref(sid), evidence=(Citation(start=0, end=len(public.scenario), quote=public.scenario),), interpretation='Invalid shortcut.')
    scenario = construct_service.SCHEMAS['scenario'](observations=(observation,))
    with pytest.raises(ValueError, match='primitive facts only'):
        construct_service.validate_response('scenario', public, scenario.model_dump(mode='json'), goal, policy)


def test_policy_boundary_excludes_scenario_and_goal_bindings():
    public, goal, _, _ = fixture()
    request = construct_service.request_for('policy', public, goal)
    assert set(request['payload']) == {'policy_text', 'source_outline', 'source_units', 'goal'}
    assert not {'bindings', 'diagnostics', 'issues'} & request['payload']['goal'].keys()
    assert request['protocol'] == construct_service.PROTOCOL
    assert construct_service.request_for('goal', public) == route_service.request_for('goal', public)


def test_old_policy_shapes_are_not_silently_promoted_to_construct_contracts():
    public, goal, policy, _ = fixture()
    raw = policy.model_dump(mode='json')
    for key in ('units', 'facts', 'definitions'):
        del raw[key]
    with pytest.raises(ValueError):
        valid(raw, public, goal)


def test_pure_unconditional_grant_does_not_require_invented_conditions():
    public, goal, policy, _ = fixture()
    public = public.model_copy(update={'policy_text': 'All participants may enter.'})
    citation = Citation(start=0, end=len(public.policy_text), quote=public.policy_text)
    route = policy.routes[0].model_copy(update={'prerequisites': (), 'scope': (), 'exceptions': (), 'heading_scope': (), 'evidence': (citation,)})
    raw = {'routes': [route.model_dump(mode='json')], 'facts': [], 'definitions': [],
           'units': [{'unit_ids': ['u0001'], 'disposition': 'structured', 'bindings': [{'kind': 'sufficient', 'owner_id': 'route:qualified_route'}], 'reason': 'Unconditional grant.'}]}
    accepted = valid(raw, public, goal)
    assert construct_service.decide_routes(public, goal, accepted, construct_service.SCHEMAS['scenario']())['answer'] == 'yes'


def test_source_defined_factual_query_is_computed_not_sent_for_grounding():
    public, goal, policy, _ = fixture()
    text = 'An adult is exactly a person aged at least 18.'
    public = public.model_copy(update={'policy_text': text, 'scenario': 'I am 18 years old.'})
    citation = Citation(start=0, end=len(text), quote=text)
    target = policy.routes[0].target.model_copy(update={'level': 'fact'})
    goal = goal.model_copy(update={'symbols': (goal.symbols[0].model_copy(update={'kind': 'fact'}),),
        'contract': goal.contract.model_copy(update={'targets': (goal.contract.targets[0].model_copy(update={'level': 'fact'}),)})})
    guard = policy.routes[0].prerequisites[0].model_copy(update={'assertion': Expr(op='ge', left=Expr.ref('age'), right=Expr.integer(18)), 'evidence': (citation,)})
    route = policy.routes[0].model_copy(update={'target': target, 'prerequisites': (guard,), 'scope': (), 'exceptions': (), 'evidence': (citation,), 'heading_scope': ()})
    coverage = policy.exhaustive[0].model_copy(update={'target': target, 'evidence': (citation,), 'heading_scope': ()})
    raw = {'symbols': [policy.symbols[-1].model_dump(mode='json')], 'routes': [route.model_dump(mode='json')],
        'exhaustive': [coverage.model_dump(mode='json')], 'definitions': [],
        'facts': [{'symbol_id': 'age', 'role': 'primitive', 'observation_question': 'How old is the person in years?', 'evidence': [citation.model_dump(mode='json')]}],
        'units': [{'unit_ids': ['u0001'], 'disposition': 'structured', 'reason': 'Factual classification.', 'bindings': [
            {'kind': 'sufficient', 'owner_id': 'route:qualified_route'},
            {'kind': 'prerequisite', 'owner_id': 'route:qualified_route', 'condition_id': 'guard_qualified'},
            {'kind': 'exhaustive', 'owner_id': 'coverage:only_route'}, {'kind': 'fact', 'owner_id': 'fact:age'}]}]}
    accepted = valid(raw, public, goal)
    request = construct_service.request_for('scenario', public, goal, accepted)
    assert [f['symbol_id'] for f in request['payload']['facts']] == ['age']
    scenario = construct_service.SCHEMAS['scenario'](observations=(Observation(
        assertion=Expr(op='eq', left=Expr.ref('age'), right=Expr.integer(18)),
        evidence=(Citation(start=0, end=len(public.scenario), quote=public.scenario),), interpretation='Stated age.'),))
    assert construct_service.decide_routes(public, goal, accepted, scenario)['answer'] == 'yes'


def test_no_exhaustivity_is_inferred_from_one_known_route():
    public, goal, policy, scenario = fixture({'registered': False, 'age': 18, 'local': True, 'active': True, 'suspended': False})
    raw = policy.model_dump(mode='json')
    raw['exhaustive'] = []
    raw['units'][-1].update(disposition='irrelevant', bindings=[], reason='Deliberately open-route control.')
    accepted = valid(raw, public, goal)
    assert construct_service.decide_routes(public, goal, accepted, scenario)['answer'] == 'abstain'


def test_end_to_end_live_and_offline_paths_and_stale_grounding(tmp_path):
    public, goal, policy, scenario = fixture({'registered': True, 'age': 18, 'local': True, 'active': True, 'suspended': False})
    result = construct_service.run_live(public, FixtureStructuredOutputProvider([goal, policy, scenario]), max_support_reviews=0)
    assert result['answer'] == 'yes' and result['protocol'] == construct_service.PROTOCOL
    out = tmp_path / 'offline'
    assert offline_example(out)['required_facts'] == ['active']
    receipt = json.loads((out / 'policy.response.json').read_text())
    receipt['response']['facts'][0]['observation_question'] += ' Changed meaning.'
    (out / 'policy.response.json').write_text(json.dumps(receipt))
    public, _, _, _ = fixture({'registered': True, 'local': True, 'age': 18, 'suspended': False})
    with pytest.raises(ValueError, match='stale scenario request'):
        consume_route_phases(public, out, prepare=False, service=construct_service)


def test_construct_first_pass_measurement_integration(tmp_path):
    public, goal, policy, scenario = fixture({'registered': True, 'age': 18, 'local': True, 'active': True, 'suspended': False})
    base = tmp_path / 'corpus'
    measurement.write(base / 'dev.json', [{'id': 'synthetic', 'url': 'source', 'question': public.question,
        'scenario': public.scenario, 'not_answerable': False, 'answers': [['yes', []]], 'evidences': []}])
    measurement.write(base / 'documents.json', [{'url': 'source', 'contents': public.policy_text.split('\n')}])
    run = tmp_path / 'run'
    measurement.prepare(base, run, source_protocol=construct_service.PROTOCOL)
    provider = FixtureStructuredOutputProvider([goal, policy, scenario])
    rows = measurement.advance(run, provider, {'model': 'fixture'})
    assert rows[0]['answer'] == 'yes'
    scores = measurement.score(run)
    assert scores['tracks']['unconditional_binary']['binary']['TP'] == 1
    assert scores['frozen_decisions']['decisions_frozen_before_scoring']


def test_independent_partial_observation_truth_table():
    report = run_controls(('enter',))
    assert report['partial_observation_cases'] == 243
