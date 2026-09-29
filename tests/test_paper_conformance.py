import sys, json, itertools, random
from pathlib import Path
repo = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(repo/'backend'), str(repo/'bench')]
from app.dsl.ast import BOOL, Expr, Rule, SymbolDecl, PolicyModule, Claim
from app.dsl.hashes import module_semantic_hash
from app.dsl.deontic import build_deontic_axiom_rules, deontic_split
from app.compiler.z3_compiler import compile_policy
from app.compiler.evaluator import get_assignment_failures
from app.verifier.verification import verify_claim
from app.verifier.models import Finding
from app.policy_builder import relation_rules as rr
from app.llm.services import coerce_atom_list_envelope, atom_to_answer_dict
from app.llm.schemas import AtomListEnvelope
import arc_bench as ab

def R(x): return Expr.ref(x)
def N(x): return Expr(op='not',arg=x)
def I(a,b): return Expr(op='implies',antecedent=a,consequent=b)
def A(*xs): return Expr(op='and',args=xs)
def O(*xs): return Expr(op='or',args=xs)
def B(x): return Expr.boolean(x)
def rule(rid,e): return Rule(rule_id=rid,name=rid,assertion=e)
def mod(ids,rules): return PolicyModule(module_id='audit',declarations=tuple(SymbolDecl(symbol_id=s,name=s,sort=BOOL,description=s) for s in ids),rules=tuple(rules))
def claim(p,q): return Claim(claim_id='q',premise=p,conclusion=q,source_text='audit')
def verify(m,p,q,**kw): return verify_claim(m,claim(p,q),**kw)
def compose(atoms): return rr.compose_envelope_from_atoms(atoms,proposal_id='audit',document_id='doc',span_id='span')
def envmod(e): return PolicyModule(module_id='audit',declarations=e['declarations'],rules=e['rules'])
def atom(cond,act='vote',modality='may',relation='enables',**kw):
    return dict(condition={'label':cond,'polarity':'positive'}, action={'label':act,'modality':modality},relation=relation,**kw)

import pytest

def test_paper_examples_and_independent_oracle():
    # Paper Section 5 encoded directly as the backend Boolean AST.
    ids=['a','m','do_buy','d','r','may_buy','must_buy','must_not_buy','must_show_id']
    a,money,b,d,r,p,u,n,o=map(R,ids)
    beer=mod(ids,[rule('suff',I(A(a,money),p)),rule('nec',I(N(a),N(p))),Rule(rule_id='id',name='id',exceptions=(d,),assertion=I(b,o)),rule('ban',I(N(a),n)),rule('order',I(r,u))])
    checks=[
     ('permission',A(a,money),p,Finding.VALID),
     ('ID',A(b,N(d)),o,Finding.VALID),
     ('delivery exception',A(b,d),o,Finding.SATISFIABLE_BUT_NOT_ENTAILED),
     ('prohibition',N(a),n,Finding.VALID),
     ('buy obligation',r,u,Finding.VALID),
     ('prohibited action can occur',A(N(a),n,b),b,Finding.VALID),
     ('underage accepted order inconsistent',A(r,N(a)),u,Finding.IMPOSSIBLE_PREMISES),
     ('ban excludes permission',A(n,p),p,Finding.IMPOSSIBLE_PREMISES),
     ('ban excludes obligation',A(n,u),u,Finding.IMPOSSIBLE_PREMISES),
     ('obligation need not imply permission',A(u,N(p)),u,Finding.VALID),
     ('funds not necessary',A(p,a,N(money)),p,Finding.VALID),
     ('funds alone insufficient',money,p,Finding.SATISFIABLE_BUT_NOT_ENTAILED),
    ]
    for label,premise,query,want in checks:
        got=verify(beer,premise,query).finding
        assert got==want,(label,want,got)
    
    
    # Ordinary Boolean kernel sanity: independently enumerate valuations.
    def ev(e,a):
        op=e.op.value
        if op=='ref': return a[e.symbol_id]
        if op=='bool': return e.bool_value
        if op=='not': return not ev(e.arg,a)
        if op=='and': return all(ev(x,a) for x in e.args)
        if op=='or': return any(ev(x,a) for x in e.args)
        if op=='implies': return not ev(e.antecedent,a) or ev(e.consequent,a)
        raise AssertionError(op)
    def oracle(m,c):
        ids=[d.symbol_id for d in m.declarations]
        vals=[]
        for bs in itertools.product([False,True],repeat=len(ids)):
            a=dict(zip(ids,bs))
            coherent=not (a.get('must_not_vote',False) and (a.get('may_vote',False) or a.get('must_vote',False)))
            rules=all(not ev(r.guard,a) or any(ev(x,a) for x in r.exceptions) or ev(r.assertion,a) for r in m.rules)
            if coherent and rules and ev(c.premise,a): vals.append(ev(c.conclusion,a))
        if not vals: return Finding.IMPOSSIBLE_PREMISES
        if all(vals): return Finding.VALID
        if not any(vals): return Finding.INVALID
        return Finding.SATISFIABLE_BUT_NOT_ENTAILED
    rng=random.Random(82477)
    ids=['a','b','may_vote','must_vote','must_not_vote','do_vote']
    def expr(depth):
        if depth==0 or rng.random()<.35: return R(rng.choice(ids)) if rng.random()<.85 else B(rng.choice([True,False]))
        op=rng.choice(['not','and','or','implies'])
        if op=='not': return N(expr(depth-1))
        if op=='implies': return I(expr(depth-1),expr(depth-1))
        return (A if op=='and' else O)(*(expr(depth-1) for _ in range(rng.randrange(1,4))))
    counts={}
    for k in range(250):
        rules=[Rule(rule_id=f'r{i}',name=f'r{i}',guard=expr(1),exceptions=tuple(expr(1) for _ in range(rng.randrange(3))),assertion=expr(2)) for i in range(rng.randrange(5))]
        m=mod(ids,rules); c=claim(expr(2),expr(2)); expected=oracle(m,c); actual=verify_claim(m,c).finding
        assert actual==expected,(k,expected,actual)
        counts[actual.value]=counts.get(actual.value,0)+1
    

@pytest.mark.parametrize('sid', ['activate__r1', '["activation","r1"]'])
def test_solver_internal_names_cannot_assert_policy_atoms(sid):
    m=mod([sid],[rule('r1',B(True))])
    assert verify(m,B(True),R(sid)).finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    assert verify(m,N(R(sid)),B(True)).finding == Finding.VALID

def test_renaming_rule_cannot_disable_coherence_in_cached_or_fresh_compiler():
    m=mod(['may_vote','must_not_vote'],[rule('r1',A(R('may_vote'),R('must_not_vote')))])
    renamed=m.model_copy(update={'rules':(rule('deontic_axiom_placeholder',m.rules[0].assertion),)})
    assert module_semantic_hash(m)==module_semantic_hash(renamed)
    for cache in [None,compile_policy(m)]:
        assert verify(renamed,B(True),R('may_vote'),compiled=cache).finding==Finding.IMPOSSIBLE_PREMISES

def test_long_actions_keep_identity_and_coherence():
    label='submit the annual compliance declaration to the regional environmental licensing authority'
    e=compose([atom('member',label,'may'),atom('member',label,'must_not')])
    m=envmod(e)
    sid=next(d.symbol_id for d in m.declarations if d.symbol_id.startswith('may_'))
    assert verify(m,R('has_member'),R(sid)).finding==Finding.IMPOSSIBLE_PREMISES
    e=compose([atom('member',label+' water'),atom('member',label+' air')])
    assert len([d for d in e['declarations'] if d['symbol_id'].startswith('may_')])==2

@pytest.mark.parametrize('broken', [atom('a',relation=None),atom('a',modality='unknown'),
    {'condition':{'label':'a','polarity':'invalid'}},42,{}])
def test_invalid_car_is_retained_as_diagnostic(broken):
    fixed=AtomListEnvelope.model_validate(coerce_atom_list_envelope({'atoms':[broken]}))
    assert len(fixed.atoms)==1 and fixed.atoms[0].unsupported
    e=compose([atom_to_answer_dict(x) for x in fixed.atoms])
    assert not e['rules'] and e['unsupported_fragments']

def test_unsupported_car_never_compiles():
    e=compose([atom('a',unsupported={'text':'ambiguous','reason':'unknown direction'})])
    assert not e['rules'] and not e['declarations']

def test_structured_conditions_guards_and_exceptions():
    unit=atom('unused')
    unit['condition']={'expression':{'op':'and','args':[{'op':'fact','label':'adult'},{'op':'fact','label':'funded'}]}}
    unit['exceptions']=[{'label':'suspended'}]
    m=envmod(compose([unit]))
    assert verify(m,A(R('has_adult'),R('has_funded'),N(R('has_suspended'))),R('may_vote')).finding==Finding.VALID
    assert verify(m,A(R('has_adult'),R('has_suspended')),R('may_vote')).finding==Finding.SATISFIABLE_BUT_NOT_ENTAILED

def test_explicit_unconditional_norm_and_empty_boolean_operators():
    unit=atom('unused');unit['condition']={'expression':{'op':'bool','bool_value':True}}
    m=envmod(compose([unit]))
    assert verify(m,A(),R('may_vote')).finding==Finding.VALID
    assert verify(m,O(),R('may_vote')).finding==Finding.IMPOSSIBLE_PREMISES

def test_witness_checker_includes_coherence():
    m=mod(['may_vote','can_vote','must_not_vote'],[])
    for sid in ['may_vote','can_vote']:
        assignment={d.symbol_id:False for d in m.declarations};assignment.update({sid:True,'must_not_vote':True})
        assert get_assignment_failures(m,assignment)

def test_query_vocabulary_is_not_graph_sink_dependent():
    m=mod(['g','may_vote'],[rule('need',I(R('may_vote'),R('g')))])
    assert set(ab.infer_outcome_symbols(m))=={'g','may_vote'}

def test_explicit_modality_is_not_rewritten_from_label_words():
    e=compose([atom('member','not vote','may')])
    assert any(d['symbol_id']=='may_not_vote' for d in e['declarations'])
    assert not any(d['symbol_id']=='must_not_vote' for d in e['declarations'])

def test_necessity_metadata_supports_compound_direct_form():
    guard=A(R('a'),R('b')); outcome=R('may_vote')
    r=Rule(rule_id='arbitrary',name='need',source_relation='necessary',
           source_condition=guard,source_outcome=outcome,assertion=I(outcome,guard))
    assert ab._necessity_components_for_rule(r)==(guard,outcome)
    sufficient=r.model_copy(update={'source_relation':'enables'})
    assert ab._necessity_components_for_rule(sufficient) is None


def test_refusal_guard_applies_to_freeform_ast_and_implication_polarity():
    m=mod(['must_claim','a'],[])
    for q in [N(R('must_claim')), I(R('must_claim'),R('a'))]:
        assert not ab._deterministic_semantic_audit('May they refuse the claim?',q,[],m)[0]
    assert ab._deterministic_semantic_audit('Is the claim not required?',N(R('must_claim')),[],m)[0]

def test_live_question_audit_failure_is_incomplete(monkeypatch):
    m=mod(['a'],[])
    payload=dict(schema_version='0.2',translator_id='t',policy_model_id=m.module_id,
                 policy_semantic_hash=module_semantic_hash(m),conclusion=R('a').model_dump(),matched=True)
    def raw(*args,**kwargs):
        if kwargs['trace_label']=='question': return json.dumps(payload)
        raise TimeoutError('audit unavailable')
    monkeypatch.setattr(ab,'_raw_call',raw)
    result=ab._raw_encode_question(raw_client=object(),model='fake',timeout=1,
        question_text='Does a hold?',module=m,outcome_candidates=['a'],translator_id='t',
        run_dir=None,call_counter=[0],replay_dir=None)
    assert not result.matched and result.unsupported_fragments

def test_explicit_action_metadata_controls_coherence():
    declarations=tuple(SymbolDecl(symbol_id=s,name=s,description=s,sort=BOOL,
                       action_id='vote',modality=modal) for s,modal in [('p','may'),('n','must_not')])
    m=PolicyModule(module_id='m',declarations=declarations,rules=())
    assert verify(m,A(R('p'),R('n')),B(True)).finding==Finding.IMPOSSIBLE_PREMISES

def test_necessity_metadata_survives_equivalent_assertion_rewrite():
    unit=atom('adult',relation='necessary');unit['condition']['polarity']='negative'
    m=envmod(compose([unit]));r=m.rules[0]
    rewritten=r.model_copy(update={'assertion':I(r.source_outcome,r.source_condition),'rule_id':'renamed'})
    assert ab._necessity_components_for_rule(r)==ab._necessity_components_for_rule(rewritten)

def test_unconditional_rule_is_not_removed_when_conditional_sibling_exists():
    unit=atom('unused');unit['condition']={'expression':{'op':'bool','bool_value':True}}
    m=envmod(compose([unit,atom('adult')]))
    assert len(m.rules)==2
    assert verify(m,N(R('has_adult')),R('may_vote')).finding==Finding.VALID

def test_assurance_scope_distinguishes_core_replay_from_ast_evaluation():
    m=mod(['a'],[])
    assert verify(m,R('a'),R('a')).validation_scope=='same_compiler_same_solver_core_replay'
    assert verify(m,B(True),R('a')).validation_scope=='independent_ast_witness_evaluation'


# ---- permission is its own atom: modal closure + no ban-literal stand-in ------
def test_permission_is_askable_when_the_source_only_bans():
    m=envmod(compose([atom('after dark','camp','must_not')]))
    assert {'may_camp','must_camp','must_not_camp'}<={d.symbol_id for d in m.declarations}
    # a fired ban answers NO through the exclusion axiom ...
    assert verify(m,R('has_after_dark'),R('may_camp')).finding==Finding.INVALID
    # ... and a silent policy abstains instead of manufacturing a yes.
    assert verify(m,N(R('has_after_dark')),R('may_camp')).finding==Finding.SATISFIABLE_BUT_NOT_ENTAILED

def test_absence_of_a_ban_is_not_permission():
    m=envmod(compose([atom('duty applies','camp','must')]))
    assert verify(m,R('has_duty_applies'),R('may_camp')).finding==Finding.SATISFIABLE_BUT_NOT_ENTAILED
    # not(must_not_camp) IS entailed here (must_camp excludes must_not_camp): it is a different
    # proposition from may_camp, which is why it must never stand in for "can I camp?".
    assert verify(m,R('has_duty_applies'),N(R('must_not_camp'))).finding==Finding.VALID

def test_modal_closure_is_a_conservative_extension():
    e=compose([atom('after dark','camp','must_not'),atom('adult','vote','may')])
    siblings={'may_camp','must_camp','must_vote','must_not_vote'}   # declared by closure, in no rule
    assert siblings<={d['symbol_id'] for d in e['declarations'] if 'symbol_id' in d}
    closed=envmod(e)
    opened=PolicyModule(module_id='audit',rules=e['rules'],
        declarations=tuple(d for d in e['declarations'] if d.get('symbol_id') not in siblings))
    for prem,concl in [(R('has_after_dark'),R('must_not_camp')),(N(R('has_after_dark')),R('must_not_camp')),
                       (R('has_adult'),R('may_vote')),(B(True),R('may_vote')),
                       (A(R('has_adult'),R('has_after_dark')),R('may_vote'))]:
        assert verify(closed,prem,concl).finding==verify(opened,prem,concl).finding,(prem,concl)
