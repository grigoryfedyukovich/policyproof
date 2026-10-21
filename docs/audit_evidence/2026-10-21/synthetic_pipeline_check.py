"""Synthetic CLI mechanics check: no LLM and no real corpus accuracy claim."""
import json, subprocess, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(root),str(root/'backend')]
from bench.arc_bench import _split_phase_prompt_file
from app.policy_builder.relation_rules import default_condition_id,default_action_id
out=Path(tempfile.mkdtemp(prefix='policyproof-synthetic-rebuild-'))
base=out/'corpus';base.mkdir();run=out/'frozen-run'
cases=[('enter archive','registered','may','enables','I am registered.','yes'),('operate printer','suspended','must_not','prohibits','I am suspended.','no'),('release shipment','inspected','may','enables','I have a shipment.','yes')]
rows=[];docs=[]
for n,(action,cond,mod,rel,scenario,gold) in enumerate(cases):
 source=f'If {cond}, you '+('must not ' if mod=='must_not' else 'may ')+action+'.'
 rows.append({'id':f'dev-{n}','url':f'https://synthetic.invalid/{n}','scenario':scenario,'question':f'May I {action}?','answers':[[gold]],'not_answerable':False})
 docs.append({'url':f'https://synthetic.invalid/{n}','title':'Synthetic mechanism fixture','contents':[f'<p>{source}</p>']})
(base/'dev.json').write_text(json.dumps(rows));(base/'documents.json').write_text(json.dumps(docs));(base/'cohort_ids.txt').write_text('synthetic pipeline check only\n')
def call(*args):
 p=subprocess.run([sys.executable,*map(str,args)],cwd=root,capture_output=True,text=True)
 (out/f'command-{len(list(out.glob("command-*"))):02}.log').write_text(p.stdout+p.stderr)
 if p.returncode:raise RuntimeError((args,p.returncode,p.stdout[-2000:],p.stderr[-1000:]))
 return p
cli=root/'bench/b0plus_local_eval.py'
call(cli,'init','--base',base,'--root',run);call(cli,'emit','--root',run)
for n,(action,cond,mod,rel,scenario,gold) in enumerate(cases):
 b=run/f'packs/dev-{n}';source=docs[n]['contents'][0][3:-4]
 (b/'formalize_car.json').write_text(json.dumps({'atoms':[{'condition':{'label':cond},'action':{'label':action,'modality':mod},'relation':rel,'source_quote':source}]}))
call(cli,'advance','--root',run)
for n,(action,cond,mod,rel,scenario,gold) in enumerate(cases):
 b=run/f'packs/dev-{n}'
 for phase in ['scenario','question']:
  _,payload=_split_phase_prompt_file(b,phase)
  fill={k:payload[k] for k in ['translator_id','policy_model_id','policy_semantic_hash']};fill.update(schema_version='0.2',ambiguities=[],unsupported_fragments=[])
  if phase=='scenario':fill.update(premise={'op':'bool','bool_value':True} if n==2 else {'op':'ref','symbol_id':default_condition_id(cond)},group_instantiations=[])
  else:fill.update(question_kind='YES_NO',matched=True,conclusion={'op':'ref','symbol_id':default_action_id(action,'may')})
  (b/f'{phase}.json').write_text(json.dumps(fill))
call(cli,'freeze','--root',run);call(cli,'replay','--root',run,'--mode','both');call(cli,'report','--root',run)
call(root/'bench/run_ordinary_benchmark.py','--base',base,'--work',run/'packs','--output',out/'ordinary')
import csv
results={mode:list(csv.DictReader((run/f'runs/{mode}/summary.csv').open())) for mode in ['classical','normal-case']}
for mode,rs in results.items():
 observed=[(r['score'],r['finding']) for r in rs]
 assert observed==[('TP','VALID'),('TN','INVALID'),('ABSTAIN','SATISFIABLE_BUT_NOT_ENTAILED')],observed
completion=json.loads((out/'ordinary/completion.json').read_text());assert completion['completed']==3
summary={'kind':'synthetic tooling validation; no corpus performance claim','classical':[(r['score'],r['finding']) for r in results['classical']],'normal_case':[(r['score'],r['finding']) for r in results['normal-case']],'ordinary_completion':completion}
(out/'validation.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))
