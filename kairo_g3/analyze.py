import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/g3'; RUN=ROOT/'results/g3b'
def expected(kind,row):
    if kind=='unknown_output_transformation': return row['output_transform_seen'] and not row['observation_alias_seen']
    if kind=='persistence_update_suppressed': return not row['persistence_committed']
    if kind=='observation_alias': return row['observation_alias_seen'] and not row['output_transform_seen']
    return not row['output_transform_seen'] and not row['observation_alias_seen']
def main():
    key={x['id']:x for x in json.loads((DATA/'CAUSE_KEY.private.json').read_text())}; source=json.loads((RUN/'SUMMARY.json').read_text()); rows=[]
    for row in source['rows']:
        kind=key[row['case']]['perturbation']['kind']; applicable=row['control']=='competent_replay_reacquisition'; rows.append({**row,'calibration_applicable':applicable,'calibration_match':expected(kind,row) if applicable else None})
    scored=[x for x in rows if x['calibration_applicable']]; out={'schema':'kairo.g3c.metrics.v1','rows':rows,'cells':len(rows),'calibration_cells':len(scored),'calibration_matches':sum(x['calibration_match'] for x in scored),'diagnosis_scored':False,'learner_diagnosis':None,'goal_achieved':False}; (RUN/'METRICS.json').write_text(json.dumps(out,indent=2)+'\n'); print(json.dumps({'cells':len(rows),'calibration_cells':len(scored),'calibration_matches':out['calibration_matches'],'diagnosis_scored':False},sort_keys=True))
if __name__=='__main__':main()
