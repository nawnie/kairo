import json
from pathlib import Path
from kairo_r43.audit import product,replay,exact_model
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r64'; RESULTS=ROOT/'results'/'r64'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def main():
 cases=json.loads((DATA/'private_cases.json').read_text()); rows=[]
 for policy in POLICIES:
  s=json.loads((RESULTS/policy/'SUMMARY.json').read_text())
  for c in cases:
   d=RESULTS/policy/c['id']; target,states=product(c); ret=json.loads((d/'RETAINED.json').read_text()); art=json.loads((d/'ARTIFACTS'/'state.json').read_text()); ev=json.loads((d/'EVENTS.json').read_text()); t=next(x for x in s['tasks'] if x['case']==c['id']); rows.append({'policy':policy,'case':c['id'],'queries':t['queries'],'challenge_queries':t['challenge_queries'],'mismatches':t['mismatches'],'artifact':art==c['final_expected'],'exact':exact_model(ret.get('model'),target),'replay':replay(c,ev),'target_states':states})
 report={'experiment':'R64-live-exhaustive-R0-N','tasks':rows,'task_count':len(rows),'artifacts':sum(x['artifact'] for x in rows),'exact':sum(x['exact'] for x in rows),'replays':sum(x['replay'] for x in rows),'goal_achieved':False}; out=ROOT/'verification'/'R64_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'tasks':len(rows),'artifacts':report['artifacts'],'exact':report['exact'],'replays':report['replays']}))
if __name__=='__main__': main()
