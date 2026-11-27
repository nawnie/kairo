import json
from pathlib import Path
from kairo_r66.audit import exact_model
from kairo_r67.backend import PipelineWorkflow
import tempfile
def replay(case,events):
 with tempfile.TemporaryDirectory(prefix='r67-replay-') as d:
  b=PipelineWorkflow(Path(d)/'replay',case)
  try:
   for e in events:
    req=e.get('request',{})
    if req.get('op')=='step' and b.step(req['action'])!=e['response']['output']: return False
   return True
  finally: b.close()
from kairo_r67.experiment import cases,POLICIES,ROOT,RESULTS
rows=[]
for policy in POLICIES:
 for c in cases():
  d=RESULTS/policy/c['id']; s=json.loads((d/'SUMMARY.json').read_text()); ret=json.loads((d/'RETAINED.json').read_text()); art=json.loads((d/'ARTIFACTS'/'state.json').read_text()); ev=json.loads((d/'EVENTS.json').read_text()); target=json.loads((d/'EVALUATION.json').read_text())['model']; rows.append({'policy':policy,'case':c['id'],'queries':s['queries'],'challenge_queries':s['challenge_queries'],'mismatches':s['mismatches'],'artifact':art==c['final_expected'],'exact':exact_model(ret.get('model'),target),'replay':replay(c,ev)})
report={'experiment':'R67-independent-pipeline-domain','tasks':rows,'task_count':len(rows),'artifacts':sum(x['artifact'] for x in rows),'exact':sum(x['exact'] for x in rows),'replays':sum(x['replay'] for x in rows),'goal_achieved':False}
(ROOT/'verification'/'R67_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({k:report[k] for k in ('experiment','task_count','artifacts','exact','replays','goal_achieved')}))
