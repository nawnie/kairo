from __future__ import annotations
import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases,POLICIES
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parents[1]; RESULTS=ROOT/'results'/'r72'
def replay(case,events):
    with tempfile.TemporaryDirectory(prefix='r72-replay-') as d:
        b=GraphWorkflow(Path(d)/'replay',case)
        try:
            for e in events:
                q=e.get('request',{})
                if q.get('op')=='step' and b.step(q['action'])!=e['response']['output']: return False
            return True
        finally: b.close()
def main():
    rows=[]
    for policy in POLICIES:
        summary=json.loads((RESULTS/policy/'SUMMARY.json').read_text())
        for case in cases():
            d=RESULTS/policy/case['id']; s=next(x for x in summary['tasks'] if x['case']==case['id']); ev=json.loads((d/'EVENTS.json').read_text()); e=json.loads((d/'EVALUATION.json').read_text()); art=json.loads((d/'ARTIFACTS'/'state.json').read_text()); result=json.loads((d/'RESULT.json').read_text()); rows.append({'policy':policy,'case':case['id'],'queries':s['queries'],'challenge_rank':len(result.get('challenges',[])),'mismatches':s['mismatches'],'artifact':art==case['final_expected'],'exact':bool(e.get('final_equivalence',{}).get('equivalent')),'replay':replay(case,ev),'evaluator_complete':e.get('complete',False)})
    report={'experiment':'R72-valid-branching-domain','rows':rows,'task_count':len(rows),'artifacts':sum(r['artifact'] for r in rows),'exact':sum(r['exact'] for r in rows),'replays':sum(r['replay'] for r in rows),'evaluator_complete':sum(r['evaluator_complete'] for r in rows),'goal_achieved':False}; out=ROOT/'verification'/'R72_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({k:report[k] for k in ('experiment','task_count','artifacts','exact','replays','evaluator_complete','goal_achieved')}))
if __name__=='__main__': main()
