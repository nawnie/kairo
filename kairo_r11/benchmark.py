"""Parent owns model data; isolated working copy learns through JSON-line queries."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

from .model import Model
from .reference import execute,equivalence

LEARNER_FILES=('__init__.py','model.py','learn.py','client.py')


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,sort_keys=True,indent=2)+'\n')


def learn_in_process(target,protocol,output):
    records=[];queries=symbols=0;result=None
    package=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='r11_learner_') as temp:
        working=Path(temp)
        (working/'kairo_r11').mkdir()
        for name in LEARNER_FILES: shutil.copyfile(package/name,working/'kairo_r11'/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
        env.pop('PYTHONPATH',None)
        with (output/'CHILD_STDERR.log').open('w') as errors:
            process=subprocess.Popen([sys.executable,'-m','kairo_r11.client'],cwd=working,env=env,
                                     stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,
                                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps({'alphabet':target['alphabet'],'protocol':protocol})+'\n');process.stdin.flush()
                for line in process.stdout:
                    request=json.loads(line)
                    if request.get('op')=='result':
                        result=request['result'];break
                    if request.get('op')!='query': raise ValueError('unsupported child operation')
                    word=request['word']
                    if not isinstance(word,list) or any(type(a) is not str or a not in target['alphabet'] for a in word):
                        raise ValueError('invalid symbolic query')
                    if queries>=protocol['query_budget'] or symbols+len(word)>protocol['symbol_budget']:
                        response={'error':'budget_exhausted'}
                    else:
                        response={'output':execute(target,word)}
                        queries+=1;symbols+=len(word)
                        records.append({'word':word,'output':response['output']})
                    process.stdin.write(json.dumps(response)+'\n');process.stdin.flush()
                process.stdin.close()
                exitcode=process.wait()
            finally:
                if process.poll() is None:
                    process.terminate();process.wait()
        if result is None or exitcode!=0: raise RuntimeError('learner failed; inspect CHILD_STDERR.log')
    assert queries==result['queries'] and symbols==result['input_symbols']
    with (output/'QUERY_LOG.jsonl').open('w') as file:
        for row in records: file.write(json.dumps(row,sort_keys=True,separators=(',',':'))+'\n')
    boundary={'learner_working_copy':copied,'bootstrap_fields':['alphabet','protocol'],
              'environment_files_in_learner_copy':[],'child_exitcode':exitcode,
              'teacher_equivalence_calls':0,'queries':queries,'input_symbols':symbols,
              'scope':'separate process and code/input interface, not OS-level filesystem confinement'}
    return result,records,boundary


def evaluate(target,learned,records,protocol):
    model=Model.from_dict(learned) if learned else None
    observed={tuple(r['word'][:i]) for r in records for i in range(len(r['word'])+1)}
    baseline={a:execute(target,(a,))[0] for a in target['alphabet']}
    rng=random.Random(protocol['heldout_seed']);seen=set();correct=baseline_correct=0;failures=[]
    words=[]
    while len(words)<protocol['heldout_words']:
        word=tuple(rng.choice(target['alphabet']) for _ in range(rng.randint(1,protocol['heldout_max_length'])))
        if word in observed or word in seen: continue
        seen.add(word);words.append(word)
        expected=execute(target,word)
        predicted=model.run(word) if model else None
        correct+=predicted==expected
        baseline_correct+=tuple(baseline[a] for a in word)==expected
        if predicted!=expected and len(failures)<10:
            failures.append({'word':word,'expected':expected,'predicted':predicted})
    exact=equivalence(target,learned) if learned else {'equivalent':False,'counterexample':None,'reason':'no learned model'}
    return {'heldout_words':len(words),'heldout_correct':correct,'memoryless_correct':baseline_correct,
            'heldout_failures_first10':failures,'heldout_training_prefix_overlap':0,
            'heldout_words_sha256':hashlib.sha256(json.dumps(words,separators=(',',':')).encode()).hexdigest(),
            'exact_equivalence':exact,'exact_result_fed_to_learner':False,
            'baseline_training_resets':len(target['alphabet'])}


def run(data,source,output):
    frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(hashlib.sha256((data/name).read_bytes()).hexdigest()==digest for name,digest in frozen['files'].items())
    assert all(hashlib.sha256((source/name).read_bytes()).hexdigest()==digest for name,digest in frozen['source_files'].items())
    cases=json.loads((data/'private_models.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text())
    summaries=[]
    for case in cases:
        out=output/case['id'];out.mkdir(parents=True,exist_ok=True)
        result,records,boundary=learn_in_process(case['model'],protocol,out)
        evaluation=evaluate(case['model'],result['model'],records,protocol)
        write(out/'LEARNING.json',result);write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
        row={'id':case['id'],'source':case['source_path'],'source_states':len(case['model']['transitions']),
             'inputs':len(case['model']['alphabet']),'learned_states':len(result['model']['transitions']) if result['model'] else 0,
             'learner_stop':result['status'],'queries':result['queries'],'input_symbols':result['input_symbols'],
             'refinement_rounds':len(result['rounds']),'observed_counterexamples':sum(e['type']=='observed_counterexample' for e in result['events']),
             'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
             'memoryless_correct':evaluation['memoryless_correct'],'exact_equivalence':evaluation['exact_equivalence']}
        summaries.append(row);print(json.dumps(row),flush=True)
    write(output/'SUMMARY.json',{'scope':'external offline symbolic models; full intelligence unproven','goal_achieved':False,
                                 'source_commit':frozen['source_commit'],'cases':summaries,
                                 'no_external_python_executed':True,'not_live_device_evidence':True})
    write(output/'FROZEN_INPUT_RECEIPT.json',frozen)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,required=True);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.data,a.source,a.output)
