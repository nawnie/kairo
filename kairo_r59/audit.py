import json
from pathlib import Path
from kairo_r43.audit import product,replay,exact_model
ROOT=Path(__file__).resolve().parents[1]; RESULTS=ROOT/'results'/'r59'; DATA=ROOT/'datasets'/'r59'; POLICIES=('frontierpool_random','frontierpool_backprop','frontierpool_structured')
def main():
    cases=json.loads((DATA/'private_cases.json').read_text()); rows=[]
    for policy in POLICIES:
        summary=json.loads((RESULTS/policy/'SUMMARY.json').read_text())
        for case in cases:
            d=RESULTS/policy/case['id']; target,states=product(case); retained=json.loads((d/'RETAINED.json').read_text()); artifact=json.loads((d/'ARTIFACTS'/'state.json').read_text()); events=json.loads((d/'EVENTS.json').read_text()); task=next(x for x in summary['tasks'] if x['case']==case['id']); rows.append({'policy':policy,'case':case['id'],'queries':task['queries'],'challenge_queries':task['challenge_queries'],'mismatches':task['mismatches'],'artifact':artifact==case['final_expected'],'exact':exact_model(retained.get('model'),target),'replay':replay(case,events),'target_states':states})
    report={'experiment':'R59','tasks':rows,'task_count':len(rows),'artifacts':sum(x['artifact'] for x in rows),'exact':sum(x['exact'] for x in rows),'replays':sum(x['replay'] for x in rows),'goal_achieved':False}; out=ROOT/'verification'/'R59_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'tasks':len(rows),'artifacts':report['artifacts'],'exact':report['exact'],'replays':report['replays']}))
if __name__=='__main__': main()
