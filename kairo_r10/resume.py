"""Fresh-process replay of saved temporal evidence, predicting before each read."""
import argparse
import hashlib
import json
from pathlib import Path

from kairo_r6a.programs import Experiment
from kairo_r7.freeze import write
from .temporal import TemporalSpace,canonical


def verify_all(results,output):
    rows=[]
    for path in sorted(results.glob('*.json')):
        if path.stem.endswith(('_TEMPORAL','_CONTINUATION')) or path.stem in ('SUMMARY','FROZEN_INPUT_RECEIPT'): continue
        expected=json.loads(path.read_text())
        if 'resume_prediction_sha256' not in expected: continue
        model=TemporalSpace.load(results/(path.stem+'_TEMPORAL.json'))
        records=json.loads((results/(path.stem+'_CONTINUATION.json')).read_text())
        forecasts=[]
        for record in records:
            exp=Experiment.from_dict(record['experiment'])
            forecasts.append(sorted(model.predictions(exp)))
            model.observe(exp,record['observation'])
        digest=hashlib.sha256(canonical(forecasts)).hexdigest()
        assert digest==expected['resume_prediction_sha256']
        assert model.export()['sha256']==expected['final_temporal_state_sha256']
        rows.append({'dataset_id':path.stem,'predictions':len(forecasts),'predictions_sha256':digest,'final_state_equal':True})
    assert len(rows)==21
    write(output,{'passed':True,'fresh_process_checkpoints':len(rows),'rows':rows,
                  'scope':'code-controlled prequential replay, not an OS sandbox'})
    print(json.dumps({'passed':True,'checkpoints':len(rows),'predictions':sum(r['predictions'] for r in rows)}))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--results',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    verify_all(a.results,a.output)
