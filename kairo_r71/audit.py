import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; base=ROOT/'results'/'r71'/'graph_short_path'; rows=[]
for d in sorted(x for x in base.iterdir() if x.is_dir()):
 s=json.loads((d/'SUMMARY.json').read_text()); e=json.loads((d/'EVALUATION.json').read_text()); a=json.loads((d/'ARTIFACTS'/'state.json').read_text()); rows.append({'case':d.name,'queries':s['queries'],'acquisition_queries':s['acquisition_queries'],'challenge_queries':s['challenge_queries'],'mismatches':s['mismatches'],'artifact':a==json.loads((ROOT/'datasets'/'r71'/'private_cases.json').read_text())[int(d.name.split('_')[-1])-1]['final_expected'],'exact':bool(e.get('final_equivalence',{}).get('equivalent')),'evaluator_complete':e.get('complete',False)})
r={'experiment':'R71-exhaustive-short-path','tasks':rows,'task_count':len(rows),'artifacts':sum(x['artifact'] for x in rows),'exact':sum(x['exact'] for x in rows),'evaluator_complete':sum(x['evaluator_complete'] for x in rows),'goal_achieved':False}; (ROOT/'verification'/'R71_AUDIT.json').write_text(json.dumps(r,indent=2)+'\n'); print(json.dumps(r))
