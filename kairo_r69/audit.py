import json
from pathlib import Path
from kairo_r69.experiment import cases,POLICIES,ROOT,RESULTS
rows=[]
for policy in POLICIES:
 for c in cases():
  d=RESULTS/policy/c['id']; s=json.loads((d/'SUMMARY.json').read_text()); e=json.loads((d/'EVALUATION.json').read_text()); a=json.loads((d/'ARTIFACTS'/'state.json').read_text()); rows.append({'policy':policy,'case':c['id'],'queries':s['queries'],'acquisition_queries':s['acquisition_queries'],'challenge_queries':s['challenge_queries'],'artifact':a==c['final_expected'],'exact':bool(e.get('final_equivalence',{}).get('equivalent')),'evaluator_complete':e.get('complete',False)})
report={'experiment':'R69-graph-aware-challenges','tasks':rows,'task_count':len(rows),'artifacts':sum(x['artifact'] for x in rows),'exact':sum(x['exact'] for x in rows),'evaluator_complete':sum(x['evaluator_complete'] for x in rows),'goal_achieved':False}; (ROOT/'verification'/'R69_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({k:report[k] for k in ('experiment','task_count','artifacts','exact','evaluator_complete','goal_achieved')}))
