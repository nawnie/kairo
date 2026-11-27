import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases,POLICIES,ROOT,RESULTS
from kairo_r68.backend import GraphWorkflow
def replay(case,events):
 with tempfile.TemporaryDirectory(prefix='r68-replay-') as d:
  b=GraphWorkflow(Path(d)/'replay',case)
  try:
   for e in events:
    q=e.get('request',{})
    if q.get('op')=='step' and b.step(q['action'])!=e['response']['output']: return False
   return True
  finally: b.close()
rows=[]
for policy in POLICIES:
 for c in cases():
  d=RESULTS/policy/c['id']; s=json.loads((d/'SUMMARY.json').read_text()); ev=json.loads((d/'EVENTS.json').read_text()); evl=json.loads((d/'EVALUATION.json').read_text()); art=json.loads((d/'ARTIFACTS'/'state.json').read_text()); rows.append({'policy':policy,'case':c['id'],'queries':s['queries'],'acquisition_queries':s['acquisition_queries'],'challenge_queries':s['challenge_queries'],'artifact':art==c['final_expected'],'exact':bool(evl.get('final_equivalence',{}).get('equivalent')),'replay':replay(c,ev),'evaluator_complete':evl.get('complete',False),'counterexample':evl.get('final_equivalence',{}).get('counterexample')})
report={'experiment':'R68-branching-path','tasks':rows,'task_count':len(rows),'artifacts':sum(r['artifact'] for r in rows),'exact':sum(r['exact'] for r in rows),'replays':sum(r['replay'] for r in rows),'evaluator_complete':sum(r['evaluator_complete'] for r in rows),'goal_achieved':False}
(ROOT/'verification'/'R68_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({k:report[k] for k in ('experiment','task_count','artifacts','exact','replays','evaluator_complete','goal_achieved')}))
