from __future__ import annotations
import json,statistics
from pathlib import Path
from kairo_r43.audit import exact_model,product,replay
from kairo_r43.backend import inspect_artifact
from kairo_r76.experiment import ROOT,DATA,RESULTS,WEIGHTS,POLICY
def main():
 rows=[]
 for weight in WEIGHTS:
  name=str(weight).replace('.','p'); s=json.loads((RESULTS/name/'SUMMARY.json').read_text()); cases=json.loads((DATA/name/'private_cases.json').read_text())
  for c in cases:
   d=RESULTS/name/c['id']; t=next(x for x in s['tasks'] if x['case']==c['id']); result=json.loads((d/'RESULT.json').read_text()); e=json.loads((d/'EVALUATION.json').read_text()); retained=json.loads((d/'RETAINED.json').read_text()); ev=json.loads((d/'EVENTS.json').read_text()); art=inspect_artifact(d/'ARTIFACTS'/'state.json',c); target,_=product(c); rows.append({'weight':weight,'case':c['id'],'challenge_rank':len(result.get('challenges',[])),'queries':t['queries'],'mismatches':t['mismatches'],'artifact':art['matches'],'exact':exact_model(retained.get('model'),target),'replay':replay(c,ev),'evaluator_complete':e.get('complete',False)})
 stats={}
 for w in WEIGHTS:
  x=[r for r in rows if r['weight']==w]; stats[str(w)]={'trials':len(x),'mean_challenge_rank':statistics.mean(r['challenge_rank'] for r in x),'artifacts':sum(r['artifact'] for r in x),'exact':sum(r['exact'] for r in x),'replays':sum(r['replay'] for r in x),'mismatches':sum(r['mismatches'] for r in x)}
 best=min(stats,key=lambda w:stats[w]['mean_challenge_rank']); gate={'threshold':'select only a weight that beats weight 0 and preserves all integrity gates','best_weight':float(best),'passed':stats[best]['mean_challenge_rank']<stats['0.0']['mean_challenge_rank'] and stats[best]['artifacts']==stats[best]['exact']==stats[best]['replays']==stats[best]['trials']}
 report={'experiment':'R76-N2-empirical-weight-ablation','rows':rows,'by_weight':stats,'promotion_gate':gate,'goal_achieved':False}; out=ROOT/'verification'/'R76_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'by_weight':stats,'promotion_gate':gate},indent=2))
if __name__=='__main__': main()
