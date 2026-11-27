"""Repair R20's known profile contradictions using its own saved observations."""
import argparse
import json
from pathlib import Path
from kairo_r11.benchmark import write
from .evidence import Ledger


def replay(root):
    data=root/'datasets/r21';macro=json.loads((data/'MACRO.json').read_text())['macro'];rows=[]
    for saved in json.loads((data/'R20_TRACE_REPLAY.json').read_text()):
        ledger=Ledger(macro)
        for trace in saved['query_trace']:ledger.observe(trace['word'],trace['outputs'],'query','source_task')
        word=[];outputs=[]
        for action in saved['actions']:
            word.append(action['action']);outputs.append(action['output']);ledger.observe(word,outputs,'execution_prefix','source_task')
        if saved['macro']:ledger.register(saved['macro']['hypothesis'],{'source':saved['source'],'source_sha256':saved['source_sha256']})
        rows.append({'source':saved['source'],'source_sha256':saved['source_sha256'],'ledger':ledger.to_dict()})
    return {'goal_achieved':False,'new_environment_queries':0,'source_query_count':sum(len(r['query_trace']) for r in json.loads((data/'R20_TRACE_REPLAY.json').read_text())),
        'cases':rows,'profiles':sum(len(r['ledger']['hypotheses']) for r in rows),
        'refuted_profiles':sum(h['status']=='refuted' for r in rows for h in r['ledger']['hypotheses']),
        'scope':'Observed finite raw-word projection; unknown gaps remain unknown.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=replay(Path.cwd());write(args.output,result);print(json.dumps({k:v for k,v in result.items() if k!='cases'}))
