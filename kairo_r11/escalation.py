"""Explicitly supplemental depth control, preserving original results."""
import argparse
import hashlib
import json
from pathlib import Path

from .benchmark import learn_in_process,evaluate,write


def run(data,primary,output):
    frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(hashlib.sha256((data/name).read_bytes()).hexdigest()==digest for name,digest in frozen['files'].items())
    before={p.relative_to(primary).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in primary.rglob('*') if p.is_file()}
    cases=json.loads((data/'private_models.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text());protocol['max_middle_depth']=3
    rows=[]
    for case in cases:
        out=output/case['id'];out.mkdir(parents=True,exist_ok=True)
        result,records,boundary=learn_in_process(case['model'],protocol,out)
        evaluation=evaluate(case['model'],result['model'],records,protocol)
        write(out/'LEARNING.json',result);write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
        row={'id':case['id'],'learned_states':len(result['model']['transitions']) if result['model'] else 0,
             'learner_stop':result['status'],'queries':result['queries'],'input_symbols':result['input_symbols'],
             'observed_counterexamples':sum(e['type']=='observed_counterexample' for e in result['events']),
             'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
             'exact_equivalence':evaluation['exact_equivalence']}
        rows.append(row);print(json.dumps(row),flush=True)
    assert before=={p.relative_to(primary).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in primary.rglob('*') if p.is_file()}
    write(output/'SUMMARY.json',{'scope':'post-result generic depth escalation; no teacher equivalence feedback',
                                 'primary_outputs_unchanged':True,'protocol':protocol,'cases':rows,'goal_achieved':False})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--primary',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.data,a.primary,a.output)
