import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import evaluate,write
from kairo_r11.reference import execute
from .benchmark import sha
from .transfer import select_seeds


def learn_in_process(target,protocol,seeds,output):
    records=[];queries=symbols=0;result=None;root=Path(__file__).resolve().parents[1]
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
           'kairo_r12':('__init__.py','transfer.py','compact.py','compact_client.py')}
    with tempfile.TemporaryDirectory(prefix='r12_learner_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (output/'CHILD_STDERR.log').open('w') as errors:
            process=subprocess.Popen([sys.executable,'-m','kairo_r12.compact_client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps({'alphabet':target['alphabet'],'protocol':protocol,'seeds':seeds})+'\n');process.stdin.flush()
                for line in process.stdout:
                    request=json.loads(line)
                    if request.get('op')=='result':result=request['result'];break
                    if request.get('op')!='query':raise ValueError('unsupported operation')
                    word=request['word']
                    if not isinstance(word,list) or any(type(a) is not str or a not in target['alphabet'] for a in word):raise ValueError('invalid query')
                    if queries>=protocol['query_budget'] or symbols+len(word)>protocol['symbol_budget']:
                        response={'error':'budget_exhausted'}
                    else:
                        response={'output':execute(target,word)};queries+=1;symbols+=len(word)
                        records.append({'word':word,'output':response['output']})
                    process.stdin.write(json.dumps(response)+'\n');process.stdin.flush()
                process.stdin.close();exitcode=process.wait()
            finally:
                if process.poll() is None:process.terminate();process.wait()
                process.stdout.close()
                if not process.stdin.closed:process.stdin.close()
        if result is None or exitcode!=0:raise RuntimeError('learner failed; inspect stderr')
    assert queries==result['queries'] and symbols==result['input_symbols']
    with (output/'QUERY_LOG.jsonl').open('w') as file:
        for row in records:file.write(json.dumps(row,sort_keys=True,separators=(',',':'))+'\n')
    return result,records,{'learner_working_copy':copied,'bootstrap_fields':['alphabet','protocol','seeds'],
        'environment_files_in_learner_copy':[],'teacher_equivalence_calls':0,'prior_response_labels_reused':0,
        'child_exitcode':exitcode,'queries':queries,'input_symbols':symbols,
        'scope':'process/code/input boundary, not OS filesystem confinement'}


def run(root,output):
    primary=root/'results/r12'
    before={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    data=root/'datasets/r12';frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    library=json.loads((primary/'LIBRARY.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text())
    cases=json.loads((data/'private_models.json').read_text());rows=[]
    for case in cases[1:]:
        for policy in ('cold','learned_table','random_table'):
            out=output/case['id']/policy;out.mkdir(parents=True,exist_ok=True)
            seeds=select_seeds(library,case['model']['alphabet'],policy,protocol['control_seed'])
            result,records,boundary=learn_in_process(case['model'],protocol,seeds,out)
            evaluation=evaluate(case['model'],result['model'],records,protocol)
            write(out/'SEEDS.json',seeds);write(out/'LEARNING.json',result)
            write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
            row={'case':case['id'],'policy':policy,'queries':result['queries'],'input_symbols':result['input_symbols'],
                'states':len(result['model']['transitions']) if result['model'] else 0,
                'learner_stop':result['status'],'exact_equivalent':evaluation['exact_equivalence']['equivalent'],
                'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
                'observed_counterexamples':sum(e['type']=='observed_counterexample' for e in result['events'])}
            rows.append(row);print(json.dumps(row),flush=True)
    assert before=={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    write(output/'SUMMARY.json',{'goal_achieved':False,'cases':rows,'primary_outputs_unchanged':True,
        'primary_library_sha256':sha(primary/'LIBRARY.json'),
        'scope':'post-result compact probing; no guarantee against unknown target states'})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output)
