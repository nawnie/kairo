import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import learn_in_process as donor_learn,evaluate,write
from kairo_r11.reference import execute
from .transfer import POLICIES,select_seeds


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def learn_in_process(target,protocol,seeds,output):
    records=[];queries=symbols=0;result=None;root=Path(__file__).resolve().parents[1]
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
           'kairo_r12':('__init__.py','transfer.py','client.py')}
    with tempfile.TemporaryDirectory(prefix='r12_learner_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (output/'CHILD_STDERR.log').open('w') as errors:
            process=subprocess.Popen([sys.executable,'-m','kairo_r12.client'],cwd=working,env=env,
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


def export_donor(path):
    value=json.loads(path.read_text())
    if not value['model']:return None
    return {'learning_sha256':sha(path),'alphabet':value['model']['alphabet'],
        'access_words':value['access_words'],'distinguishing_suffixes':value['distinguishing_suffixes'],
        'queries':value['queries'],'input_symbols':value['input_symbols'],'learner_stop':value['status']}


def run(root,output):
    data=root/'datasets/r12';freeze=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in freeze['files'].items())
    assert sha(root/'R12_PROTOCOL.md')==freeze['protocol_markdown_sha256']
    assert all(sha(root/name)==digest for name,digest in freeze['r11_donor_hashes'].items())
    source=root/'sources/r12/aalpy';assert sha(source/'SOURCE_RECEIPT.json')==freeze['source_receipt_sha256']
    source_receipt=json.loads((source/'SOURCE_RECEIPT.json').read_text())
    assert all(sha(source/f['path'])==f['sha256'] for f in source_receipt['files'])
    cases=json.loads((data/'private_models.json').read_text());protocol=json.loads((data/'PROTOCOL.json').read_text())
    donor_out=output/'donor';donor_out.mkdir(parents=True,exist_ok=True)
    learned,records,boundary=donor_learn(cases[0]['model'],protocol,donor_out)
    evaluation=evaluate(cases[0]['model'],learned['model'],records,protocol)
    write(donor_out/'LEARNING.json',learned);write(donor_out/'BOUNDARY.json',boundary);write(donor_out/'EVALUATION.json',evaluation)
    print(json.dumps({'phase':'donor','queries':learned['queries'],'states':len(learned['model']['transitions']) if learned['model'] else 0,
        'stop':learned['status'],'exact':evaluation['exact_equivalence']}),flush=True)
    donors=[export_donor(root/name) for name in sorted(freeze['r11_donor_hashes'])]+[export_donor(donor_out/'LEARNING.json')]
    library={'schema':'kairo.experiment-library.v1','donors':[d for d in donors if d],
             'selection_uses_evaluator_results':False,'response_labels_in_artifact':False}
    write(output/'LIBRARY.json',library);library_hash=sha(output/'LIBRARY.json')
    rows=[]
    for case in cases[1:]:
        for policy in POLICIES:
            out=output/case['id']/policy;out.mkdir(parents=True,exist_ok=True)
            seeds=select_seeds(library,case['model']['alphabet'],policy,protocol['control_seed'])
            result,records,boundary=learn_in_process(case['model'],protocol,seeds,out)
            evaluation=evaluate(case['model'],result['model'],records,protocol)
            write(out/'SEEDS.json',seeds);write(out/'LEARNING.json',result)
            write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
            row={'case':case['id'],'source':case['source_path'],'policy':policy,'queries':result['queries'],
                'input_symbols':result['input_symbols'],'states':len(result['model']['transitions']) if result['model'] else 0,
                'learner_stop':result['status'],'exact_equivalent':evaluation['exact_equivalence']['equivalent'],
                'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
                'observed_counterexamples':sum(e['type']=='observed_counterexample' for e in result['events'])}
            rows.append(row);print(json.dumps(row),flush=True)
    assert sha(output/'LIBRARY.json')==library_hash
    assert all(sha(root/name)==digest for name,digest in freeze['r11_donor_hashes'].items())
    write(output/'RETENTION.json',{'prior_donor_files_unchanged':freeze['r11_donor_hashes'],
        'library_sha256':library_hash,'library_unchanged_during_targets':True,
        'scope':'immutable separate artifacts; not shared-parameter continual learning'})
    write(output/'SUMMARY.json',{'goal_achieved':False,'cases':rows,
        'donor':{'queries':learned['queries'],'input_symbols':learned['input_symbols'],'stop':learned['status'],
                 'exact_equivalence':json.loads((donor_out/'EVALUATION.json').read_text())['exact_equivalence']},
        'historical_r11_cost':{'queries':sum(d['queries'] for d in donors[:-1] if d),
                              'input_symbols':sum(d['input_symbols'] for d in donors[:-1] if d)},
        'scope':'frozen experiment transfer on five externally defined offline target models'})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output)
