from __future__ import annotations
import json,tempfile,statistics
from pathlib import Path
from kairo_r43.audit import exact_model,product,replay
from kairo_r43.backend import inspect_artifact
from kairo_r75.experiment import fresh_cases,POLICIES,RESULTS
ROOT=Path(__file__).resolve().parents[1]
def main():
 rows=[]
 for policy in POLICIES:
  summary=json.loads((RESULTS/policy/'SUMMARY.json').read_text())
  for c in fresh_cases():
   d=RESULTS/policy/c['id']; s=next(x for x in summary['tasks'] if x['case']==c['id']); ev=json.loads((d/'EVENTS.json').read_text()); result=json.loads((d/'RESULT.json').read_text()); e=json.loads((d/'EVALUATION.json').read_text()); retained=json.loads((d/'RETAINED.json').read_text()); art=inspect_artifact(d/'ARTIFACTS'/'state.json',c); target,states=product(c); rows.append({'policy':policy,'case':c['id'],'challenge_rank':len(result.get('challenges',[])),'queries':s['queries'],'mismatches':s['mismatches'],'artifact':art['matches'],'exact':exact_model(retained.get('model'),target),'replay':replay(c,ev),'states':states,'evaluator_complete':e.get('complete',False)})
 stats={}
 for p in POLICIES:
  x=[r for r in rows if r['policy']==p]; stats[p]={'trials':len(x),'mean_challenge_rank':statistics.mean(r['challenge_rank'] for r in x),'artifacts':sum(r['artifact'] for r in x),'exact':sum(r['exact'] for r in x),'replays':sum(r['replay'] for r in x),'mismatches':sum(r['mismatches'] for r in x)}
 n=stats['n2_yield_pool']; strongest=min(stats[p]['mean_challenge_rank'] for p in POLICIES if p!='n2_yield_pool'); gate={'threshold':'N2 must beat strongest non-neural/control mean rank with full integrity','strongest_non_neural_mean_rank':strongest,'passed':n['mean_challenge_rank']<strongest and n['artifacts']==n['exact']==n['replays']==n['trials']}
 report={'experiment':'R75-live-N2-yield-integration','rows':rows,'by_policy':stats,'promotion_gate':gate,'learner_truth_exposure':False,'goal_achieved':False}; out=ROOT/'verification'/'R75_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'by_policy':stats,'promotion_gate':gate},indent=2))
if __name__=='__main__': main()
